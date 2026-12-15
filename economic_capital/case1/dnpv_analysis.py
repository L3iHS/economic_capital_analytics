"""Factor attribution of dNPV changes from two or more portfolio snapshots."""
from collections import defaultdict
from datetime import date
from decimal import Decimal, localcontext
from functools import lru_cache

from .comparison import Snapshot, _discount, _payments_by_date, compare_batches
from .dnpv_demo import DemoMonth, expected_rows, months, product, schedule_from_row
from .factor_attribution import _round_money


def amount(value) -> str:
    return _round_money(Decimal(str(value)))


def period(before: date, after: date, first: str, second: str, contributions: dict,
           interactions: list, rounding: str = "0.00", residual: str = "0.00") -> dict:
    delta = Decimal(second) - Decimal(first)
    ranked = sorted(contributions.items(), key=lambda item: -abs(Decimal(item[1])))
    return {
        "before": before.isoformat(), "after": after.isoformat(),
        "dnpv_before": first, "dnpv_after": second, "delta": amount(delta),
        "contributions": dict(ranked),
        "interactions": sorted(interactions, key=lambda item: -abs(Decimal(item["contribution"]))),
        "rounding": rounding, "residual": residual,
    }


def deal_detail(items, *, all_details=False) -> dict:
    totals = defaultdict(lambda: defaultdict(Decimal))
    deals = []
    for deal_id, kind, delta, contributions in items:
        if kind:
            for name, value in contributions.items():
                totals[kind][name] += Decimal(value)
        deals.append({"deal_id": deal_id, "product": kind, "delta": delta, "contributions": contributions})
    return {
        "deals": deals if all_details else sorted(deals, key=lambda item: -abs(Decimal(item["delta"])))[:15],
        "segments": [
            {"product": kind, "contributions": {name: amount(value) for name, value in values.items()}}
            for kind, values in sorted(totals.items())
        ],
    }


def direct_pair(before: date, after: date, scenario: str, curves: dict, batches, *,
                count: int, batch_size: int, details: bool, products: dict | None = None, all_details=False) -> dict:
    deal_items = []

    def save(_offset: int, _before: Snapshot, _after: Snapshot, deals: list[dict]) -> None:
        if details:
            for deal in deals:
                deal_id = deal["deal_id"]
                result = deal["dnpv"][scenario]
                deal_items.append((deal_id, (products or {}).get(deal_id), result["delta"], result["shapley"]))

    summary = compare_batches(
        before_date=before, after_date=after, count=count, seed=0, discount_rate=Decimal(0),
        calculator_url="", batch_size=batch_size, save_batch=save, curves=curves,
        saved_batches=batches, explain_deals=details,
    )
    result = summary["dnpv"][scenario]
    return {
        **period(before, after, result["before"], result["after"], result["shapley"],
                 result["interactions"], result["shapley_rounding_adjustment"]),
        **(deal_detail(deal_items, all_details=all_details) if details else {}),
    }


def curve_pairs(before: dict, after: dict, scenario: str) -> dict:
    base = next(iter(before))
    if base != next(iter(after)) or scenario == base or scenario not in before or scenario not in after:
        raise ValueError("Для выбранных дат нужен один и тот же стресс-сценарий.")
    return {key: (before[key], after[key]) for key in (base, scenario)}


def saved_direct(store, series: dict, first: int, second: int, scenario: str, *,
                 details: bool = False, all_details=False) -> dict:
    old, new = series["points"][first], series["points"][second]
    before, after = store.get(old["run"]), store.get(new["run"])
    count = store.snapshot_deal_count(old["run"], old["period"], new["run"], new["period"])
    if count > 10_000:
        raise ValueError("В двух срезах допускается до 10 000 уникальных сделок.")
    curves = curve_pairs(store.snapshot_curves(old["run"], old["period"]),
                         store.snapshot_curves(new["run"], new["period"]), scenario)
    return direct_pair(
        date.fromisoformat(old["report_date"]), date.fromisoformat(new["report_date"]),
        scenario, curves, store.snapshot_batches(before, old["period"], after, new["period"], 500),
        count=count, batch_size=500, details=details, all_details=all_details,
    )


@lru_cache(maxsize=48)
def demo_direct(first: int, second: int, scenario: str, *, details: bool = False, all_details=False) -> dict:
    before, after = months()[first], months()[second]
    ids = before.rows.keys() | after.rows.keys()
    products = {key: product(after.rows.get(key) or before.rows[key]) for key in ids} if details else None
    result = direct_pair(
        before.snapshot.report_date, after.snapshot.report_date, scenario,
        curve_pairs(before.curves, after.curves, scenario), ((0, before.snapshot, after.snapshot),),
        count=len(ids), batch_size=max(len(ids), 1), details=details, products=products, all_details=all_details,
    )
    if details:
        result["schedule_drivers"] = schedule_drivers(before, after, scenario, result["contributions"]["cashflows"])
    return result


def schedule_drivers(before: DemoMonth, after: DemoMonth, scenario: str, cashflows: str) -> dict:
    """Split the cash-flow Shapley term using the same date/curve contexts."""
    first, second = before.snapshot, after.snapshot
    expected = expected_rows(before, second.report_date)
    factors = {}
    with localcontext() as context:
        context.prec = 50
        balance = rate = joint = recalculation = Decimal(0)
        contexts = (
            (first.report_date, before.curves, 2),
            (second.report_date, before.curves, 1),
            (first.report_date, after.curves, 1),
            (second.report_date, after.curves, 2),
        )
        for deal_id in expected.keys() & after.rows.keys():
            rolled, actual = expected[deal_id], after.rows[deal_id]
            future = {day: value for day, value in _payments_by_date(first.schedules[deal_id]).items()
                      if day > second.report_date}
            schedules = [future]
            by_terms = {}
            for keys in ((), ("current_principal_amt",), ("interest_rate",),
                         ("current_principal_amt", "interest_rate")):
                row = {**rolled, **{key: actual[key] for key in keys}}
                terms = row["current_principal_amt"], row["interest_rate"]
                # The actual schedule may also contain changes to accrued interest or payment rules.
                if terms not in by_terms:
                    schedule = second.schedules[deal_id] if row == actual else schedule_from_row(row)
                    by_terms[terms] = _payments_by_date(schedule)
                schedules.append(by_terms[terms])
            values = [Decimal(0)] * len(schedules)
            for report, curves, weight in contexts:
                for index, payments in enumerate(schedules):
                    stress = _discount(payments, report, curves[scenario], factors)
                    base = _discount(payments, report, curves["base"], factors)
                    values[index] += (stress - base) * weight / 6
            future_pv, expected_pv, balance_pv, rate_pv, both_pv = values
            interaction = both_pv - balance_pv - rate_pv + expected_pv
            balance += balance_pv - expected_pv + interaction / 2
            rate += rate_pv - expected_pv + interaction / 2
            joint += interaction
            recalculation += expected_pv - future_pv
        values = {"balance": amount(balance), "contract_rate": amount(rate), "scheduled_recalculation": amount(recalculation)}
        remainder = Decimal(cashflows) - sum(map(Decimal, values.values()))
        return {"contributions": values, "other": amount(remainder), "interaction": amount(joint)}


def monthly_steps(dates: list[date]) -> tuple[list[tuple[int, int]], list[dict]]:
    latest = {day.year * 12 + day.month: index for index, day in enumerate(dates)}
    pairs, gaps = [], []
    for first, second in zip(latest, list(latest)[1:]):
        i, j = latest[first], latest[second]
        if second == first + 1:
            pairs.append((i, j))
        else:
            gaps.append({"before": dates[i].isoformat(), "after": dates[j].isoformat()})
    return pairs, gaps
