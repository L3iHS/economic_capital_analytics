"""CatBoost and TreeSHAP for the local synthetic dNPV history."""
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, localcontext
from functools import lru_cache
from math import fsum
from threading import Lock

from .comparison import _discount, _payments_by_date
from .dnpv_analysis import amount, deal_detail, period
from .dnpv_demo import SEED, months, product
from .synthetic import INPUT_DATE_FORMAT

FEATURES = ("balance", "contract_rate", "remaining_days", "accrued_interest",
            "payment_period", "product", "market_rate", "stress_shift")
CATEGORIES = ["payment_period", "product"]
TRAIN_MONTHS = 8
THREADS = 2
_train_lock = Lock()


@dataclass
class ModelPoint:
    dnpv: dict
    total: Decimal
    ids: list
    inputs: list
    positions: dict
    predictions: object = None
    shap: object = None


def model_points(scenario: str) -> list[ModelPoint]:
    points = []
    for month in months():
        snapshot = month.snapshot
        factors = {}
        actual = {}
        inputs = []
        with localcontext() as context:
            context.prec = 50
            base = stress = Decimal(0)
            for deal_id, row in month.rows.items():
                schedule = snapshot.schedules[deal_id]
                payments = _payments_by_date(schedule)
                base_pv = _discount(payments, snapshot.report_date, month.curves["base"], factors)
                stress_pv = _discount(payments, snapshot.report_date, month.curves[scenario], factors)
                base += base_pv
                stress += stress_pv
                actual[deal_id] = stress_pv - base_pv
                maturity = datetime.strptime(row["maturity_dttm"], INPUT_DATE_FORMAT).date()
                inputs.append([
                    float(schedule.opening_principal), float(row["interest_rate"]),
                    (maturity - snapshot.report_date).days, float(row["accrued_interest"]),
                    row["interest_payment_rule_period_cd"], product(row),
                    float(month.market_rate), float(month.shifts[scenario]),
                ])
        ids = list(actual)
        points.append(ModelPoint(actual, Decimal(amount(stress)) - Decimal(amount(base)),
                                 ids, inputs, {deal_id: index for index, deal_id in enumerate(ids)}))
    return points


def _pool(inputs, targets=None):
    from catboost import Pool
    return Pool(inputs, label=targets, feature_names=list(FEATURES), cat_features=CATEGORIES)


@lru_cache(maxsize=2)
def _train(scenario: str):
    from catboost import CatBoostRegressor
    import numpy as np

    points = model_points(scenario)
    train = points[:TRAIN_MONTHS]
    inputs = [row for point in train for row in point.inputs]
    targets = [float(value) for point in train for value in point.dnpv.values()]
    model = CatBoostRegressor(iterations=650, depth=6, learning_rate=0.09, random_seed=SEED,
                              allow_writing_files=False, verbose=False, thread_count=THREADS)
    model.fit(_pool(inputs, targets))
    for point in points:
        pool = _pool(point.inputs)
        point.predictions = model.predict(pool, thread_count=THREADS)
        point.shap = model.get_feature_importance(pool, type="ShapValues", thread_count=THREADS)
        if not np.allclose(point.shap.sum(axis=1), point.predictions, rtol=0, atol=0.00001):
            raise ArithmeticError("Вклады TreeSHAP расходятся с прогнозом.")
    if any(not np.allclose(point.shap[:, -1], points[0].shap[0, -1], rtol=0, atol=0.00001)
           for point in points):
        raise ArithmeticError("Оценки TreeSHAP используют разные базовые значения.")
    return model, points, _quality(points)


def trained_model(scenario: str):
    with _train_lock:
        return _train(scenario)


def _positions(before: ModelPoint, after: ModelPoint):
    return [(key, before.positions[key], after.positions[key]) for key in before.ids if key in after.positions]


def _composition(before: ModelPoint, after: ModelPoint) -> dict:
    return {
        "entries": sum((value for key, value in after.dnpv.items() if key not in before.dnpv), Decimal(0)),
        "exits": -sum((value for key, value in before.dnpv.items() if key not in after.dnpv), Decimal(0)),
    }


def _predicted_delta(before: ModelPoint, after: ModelPoint, common, composition: dict) -> Decimal:
    change = fsum(float(after.predictions[j] - before.predictions[i]) for _, i, j in common)
    return Decimal(str(change)) + sum(composition.values())


def _quality(points: list[ModelPoint]) -> dict:
    holdout = points[TRAIN_MONTHS:]
    errors = [abs(actual - float(predicted)) for point in holdout
              for actual, predicted in zip(map(float, point.dnpv.values()), point.predictions)]
    actual_deltas = [after.total - before.total for before, after in zip(holdout, holdout[1:])]
    model_deltas = [_predicted_delta(before, after, _positions(before, after), _composition(before, after))
                    for before, after in zip(holdout, holdout[1:])]
    delta_errors = [abs(actual - predicted) for actual, predicted in zip(actual_deltas, model_deltas)]
    dates = [month.snapshot.report_date.isoformat() for month in months()]
    return {
        "train_from": dates[0], "train_through": dates[TRAIN_MONTHS - 1],
        "test_from": dates[TRAIN_MONTHS], "test_through": dates[-1],
        "train_rows": sum(len(point.ids) for point in points[:TRAIN_MONTHS]), "test_rows": len(errors),
        "test_transitions": len(delta_errors), "deal_mae": amount(fsum(errors) / len(errors)),
        "delta_mae": amount(sum(delta_errors) / len(delta_errors)),
        "no_change_mae": amount(sum(map(abs, actual_deltas)) / len(actual_deltas)),
    }


@lru_cache(maxsize=24)
def _interactions(scenario: str, index: int):
    model, points, _ = trained_model(scenario)
    return model.get_feature_importance(_pool(points[index].inputs), type="ShapInteractionValues", thread_count=THREADS)


def model_pair(first: int, second: int, scenario: str, *, details: bool = False, unabridged=None) -> dict:
    _, points, quality = trained_model(scenario)
    before, after = points[first], points[second]
    common = _positions(before, after)
    composition = _composition(before, after)
    predicted = Decimal(amount(_predicted_delta(before, after, common, composition)))
    contributions = {
        feature: amount(fsum(float(after.shap[j, column] - before.shap[i, column]) for _, i, j in common))
        for column, feature in enumerate(FEATURES)
    }
    contributions.update({key: amount(value) for key, value in composition.items()})
    residual = amount(after.total - before.total - predicted)
    rounding = amount(predicted - sum(map(Decimal, contributions.values())))
    first_month, second_month = months()[first], months()[second]
    result = period(first_month.snapshot.report_date, second_month.snapshot.report_date,
                    amount(before.total), amount(after.total), contributions, [], rounding, residual)
    result.update(predicted_delta=amount(predicted), holdout=first >= TRAIN_MONTHS, quality=quality if details else None)
    if not details and not unabridged:
        return result
    if common and unabridged != "deals":
        left, right = _interactions(scenario, first), _interactions(scenario, second)
        interactions = [
            {"factors": [name, FEATURES[k]], "contribution": amount(fsum(
                2 * float(right[j, column, k] - left[i, column, k]) for _, i, j in common
            ))}
            for column, name in enumerate(FEATURES) for k in range(column + 1, len(FEATURES))
        ]
        ranked = sorted(
            (item for item in interactions if Decimal(item["contribution"])),
            key=lambda item: -abs(Decimal(item["contribution"])),
        )
        result["interactions"] = ranked if unabridged else ranked[:6]
    if unabridged == "interactions":
        return result
    deal_items = []
    for key, i, j in common:
        values = {feature: amount(after.shap[j, column] - before.shap[i, column])
                  for column, feature in enumerate(FEATURES)}
        deal_items.append((key, product(second_month.rows[key]), amount(after.dnpv[key] - before.dnpv[key]), values))
    for key in after.dnpv.keys() - before.dnpv.keys():
        value = amount(after.dnpv[key])
        deal_items.append((key, product(second_month.rows[key]), value, {"entries": value}))
    for key in before.dnpv.keys() - after.dnpv.keys():
        value = amount(-before.dnpv[key])
        deal_items.append((key, product(first_month.rows[key]), value, {"exits": value}))
    return {**result, **deal_detail(deal_items, all_details=unabridged == "deals")}
