"""Roll a synthetic portfolio to a second report date and compare PV by deal."""
import csv
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, ROUND_HALF_UP, localcontext
import io
from itertools import islice
from typing import Callable, Iterable, Iterator

from ..cashflows.dates import year_fraction
from ..cashflows.models import ScheduleResult
from ..valuation import DiscountCurve
from .client import request_cashflows, schedules_from_response
from .factor_attribution import ScenarioAttribution, dnpv_change
from .synthetic import INPUT_DATE_FORMAT, PortfolioOptions, write_portfolio

VALUE_FIELDS = ("pv_before", "pv_remaining_before", "pv_remaining_after",
                "pv_recalculated", "pv_after", "settled_cash")
CurvePairs = dict[str, tuple[DiscountCurve, DiscountCurve]]


@dataclass(frozen=True)
class Snapshot:
    report_date: date
    portfolio_csv: str
    response: dict
    schedules: dict[str, ScheduleResult]
    npv: dict[str, dict[str, str]] | None = None


def compare_portfolio(
    *, before_date: date, after_date: date, count: int, seed: int,
    discount_rate: Decimal, calculator_url: str,
) -> tuple[Snapshot, Snapshot, dict]:
    if after_date <= before_date:
        raise ValueError("The second report date must be after the first")
    curve = DiscountCurve.flat("comparison", "Flat comparison curve", discount_rate)
    output = io.StringIO(newline="")
    write_portfolio(output, count=count, seed=seed, report_date=before_date)
    before, after = _compare_snapshots(output.getvalue(), before_date, after_date, calculator_url)
    totals = {curve.id: dict.fromkeys(VALUE_FIELDS, Decimal(0))}
    deals = _deal_values(before, after, {curve.id: (curve, curve)}, totals, {})
    report = _report(before_date, after_date, discount_rate, totals, len(after.schedules),
                     len(before.schedules), before.response["cashflows_generated"],
                     after.response["cashflows_generated"])
    return before, after, {**report, "deals": deals}


def compare_batches(
    *, before_date: date, after_date: date, count: int, seed: int, discount_rate: Decimal,
    calculator_url: str, batch_size: int,
    save_batch: Callable[[int, Snapshot, Snapshot, list[dict]], None],
    options: PortfolioOptions | None = None, curves: CurvePairs | None = None,
    portfolios: tuple[str, str] | None = None,
    saved_batches: Iterable[tuple[int, Snapshot, Snapshot]] | None = None,
    explain_deals: bool = False,
    market_version: str | None = None, revision=None,
) -> dict:
    """Compare batches using baseline-first curve pairs and the snapshot's source of NPV."""
    if after_date <= before_date or batch_size < 1:
        raise ValueError("Expected increasing report dates and a positive batch size")
    market = curves is not None
    if curves is None:
        curve = DiscountCurve.flat("comparison", "Flat comparison curve", discount_rate)
        curves = {curve.id: (curve, curve)}
    if saved_batches is not None:
        batches = saved_batches
    else:
        inputs = (_uploaded_batches(portfolios, batch_size) if portfolios is not None else
                  _synthetic_batches(count, seed, before_date, options, batch_size))
        batches = _calculate_batches(inputs, before_date, after_date, calculator_url, count, batch_size, market_version, revision)
    totals = {key: dict.fromkeys(VALUE_FIELDS, Decimal(0)) for key in curves}
    attribution = {key: ScenarioAttribution() for key in curves} if len(curves) > 1 else None
    factors = {}
    matched = entered = exited = before_rows = after_rows = 0
    for offset, before, after in batches:
        try:
            deals = _deal_values(before, after, curves, totals, factors, attribution, explain_deals)
        except (OSError, ValueError, KeyError, TypeError, ArithmeticError) as error:
            end = min(offset + batch_size, count)
            raise ValueError(f"Сделки {offset + 1}–{end}: {error}") from error
        save_batch(offset, before, after, deals)
        shared = len(before.schedules.keys() & after.schedules.keys())
        matched += shared
        entered += len(after.schedules) - shared
        exited += len(before.schedules) - shared
        before_rows += before.response["cashflows_generated"]
        after_rows += after.response["cashflows_generated"]
    result = _report(before_date, after_date, None if market else discount_rate,
                     totals, matched, matched + exited, before_rows, after_rows, attribution)
    if portfolios is not None or saved_batches is not None:
        result.update(entered_deals=entered, exited_deals=exited)
    if options:
        result["composition"] = options.composition(count)
    return result


def _calculate_batches(inputs, before_date, after_date, calculator_url, count, batch_size, market_version, revision):
    for offset, before_csv, after_csv in inputs:
        try:
            before = _calculate_snapshot(before_csv, before_date, calculator_url, market_version, revision)
            if after_csv is None:
                after_csv = _roll_forward(before, after_date)
            after = _calculate_snapshot(after_csv, after_date, calculator_url, market_version, revision)
        except (OSError, ValueError, KeyError, TypeError, ArithmeticError) as error:
            end = min(offset + batch_size, count)
            raise ValueError(f"Сделки {offset + 1}–{end}: {error}") from error
        yield offset, before, after


def _synthetic_batches(count: int, seed: int, before_date: date, options: PortfolioOptions | None,
                       batch_size: int) -> Iterator[tuple[int, str, None]]:
    output = io.StringIO(newline="")
    write_portfolio(output, count=count, seed=seed, report_date=before_date, options=options)
    output.seek(0)
    header = next(output)
    for offset in range(0, count, batch_size):
        yield offset, header + "".join(islice(output, batch_size)), None


def _uploaded_batches(portfolios: tuple[str, str], batch_size: int) -> Iterator[tuple[int, str, str]]:
    fields, snapshots = [], []
    for portfolio in portfolios:
        reader = csv.DictReader(io.StringIO(portfolio, newline=""), delimiter=";")
        fields.append(reader.fieldnames)
        snapshots.append({row["deal_id"]: row for row in reader})
    ids = sorted(snapshots[0].keys() | snapshots[1].keys(), key=int)
    for offset in range(0, len(ids), batch_size):
        batch = ids[offset:offset + batch_size]
        files = []
        for columns, deals in zip(fields, snapshots):
            stream = io.StringIO(newline="")
            writer = csv.DictWriter(stream, columns, delimiter=";", lineterminator="\n")
            writer.writeheader()
            writer.writerows(deals[deal_id] for deal_id in batch if deal_id in deals)
            files.append(stream.getvalue())
        yield offset, files[0], files[1]


def _compare_snapshots(portfolio_csv: str, before_date: date, after_date: date,
                       calculator_url: str) -> tuple[Snapshot, Snapshot]:
    before = _calculate_snapshot(portfolio_csv, before_date, calculator_url)
    after_csv = _roll_forward(before, after_date)
    after = _calculate_snapshot(after_csv, after_date, calculator_url)
    return before, after


def _calculate_snapshot(portfolio_csv: str, report_date: date, calculator_url: str,
                        market_version: str | None = None, revision=None) -> Snapshot:
    if not portfolio_csv.partition("\n")[2]:
        # Every deal has matured or paid off. The service requires a nonempty batch.
        return Snapshot(report_date, portfolio_csv, {
            "status": "empty_portfolio", "deals_loaded": 0, "cashflows_generated": 0,
            "errors": 0, "row_errors": 0, "cashflows": [],
        }, {}, {} if market_version is not None else None)
    options = {"market": (report_date, market_version)} if market_version is not None else {}
    if revision is not None:
        options["revision"] = revision
    response = request_cashflows(portfolio_csv, calculator_url, **options)
    schedules = {}
    for actual_date, schedule in schedules_from_response(portfolio_csv, response):
        if actual_date != report_date:
            raise ValueError(f"Сделка {schedule.deal_id}: дата среза должна быть {report_date}.")
        schedules[schedule.deal_id] = schedule
    return Snapshot(report_date, portfolio_csv, response, schedules, response["npv"] if market_version is not None else None)


def _roll_forward(before: Snapshot, report_date: date) -> str:
    reader = csv.DictReader(io.StringIO(before.portfolio_csv, newline=""), delimiter=";")
    output = io.StringIO(newline="")
    writer = csv.DictWriter(output, reader.fieldnames, delimiter=";", lineterminator="\n")
    writer.writeheader()
    for deal in reader:
        if datetime.strptime(deal["maturity_dttm"], INPUT_DATE_FORMAT).date() <= report_date:
            continue
        schedule = before.schedules[deal["deal_id"]]
        settled = [payment for payment in schedule.rows if payment.date <= report_date]
        remaining = schedule.opening_principal - sum(payment.principal for payment in settled)
        if not remaining:
            continue

        # Generated ANN/RGM share one coupon and principal calendar. SIMPLE
        # pays only coupons until maturity. Use the last settled date as the
        # accrual anchor so the service skips payments on the new report date.
        last_coupon = settled[-1].date if settled else before.report_date
        anchor = last_coupon.strftime(INPUT_DATE_FORMAT)
        rate = Decimal(deal["interest_rate"])
        accrued = remaining * rate * year_fraction(last_coupon, report_date, "ACT/365")
        deal.update(
            report_dttm=report_date.strftime(INPUT_DATE_FORMAT),
            current_principal_amt=str(remaining),
            accrued_interest=_money(accrued),
            interest_payment_rule_start_dttm=anchor,
        )
        if deal["regular_payment_rule_period_cd"]:
            deal["regular_payment_rule_start_dttm"] = anchor
        writer.writerow(deal)
    return output.getvalue()


def _payments_by_date(schedule: ScheduleResult | None) -> dict[date, Decimal]:
    amounts = {}
    if schedule:
        for row in schedule.rows:
            amounts[row.date] = amounts.get(row.date, Decimal(0)) + row.cashflow
    return amounts


def _discount(amounts: dict[date, Decimal], report: date, curve: DiscountCurve, factors: dict) -> Decimal:
    value = Decimal(0)
    for payment_date, amount in amounts.items():
        key = (id(curve), report, payment_date)
        if key not in factors:
            factors[key] = curve.factor(report, payment_date)
        value += amount * factors[key]
    return value


def _deal_values(before: Snapshot, after: Snapshot, curves: CurvePairs,
                 totals: dict[str, dict[str, Decimal]], factors: dict,
                 attribution: dict[str, ScenarioAttribution] | None = None,
                 explain_deals: bool = False) -> list[dict]:
    deal_values = []
    base = next(iter(curves))
    if (before.npv is None) != (after.npv is None):
        raise ValueError("Нельзя сравнивать срезы с разными источниками NPV.")
    for deal_id in dict.fromkeys((*before.schedules, *after.schedules)):
        initial = before.schedules.get(deal_id)
        rolled = after.schedules.get(deal_id)
        initial_amounts = _payments_by_date(initial)
        rolled_amounts = _payments_by_date(rolled)
        initial_npv = before.npv[deal_id] if before.npv is not None and initial else None
        rolled_npv = after.npv[deal_id] if after.npv is not None and rolled else None
        future = {day: amount for day, amount in initial_amounts.items() if day > after.report_date}
        settled = sum((amount for day, amount in initial_amounts.items() if day <= after.report_date), Decimal(0))
        changes = {}
        deal_attribution = {}
        deal_pv = {}
        with localcontext() as context:
            context.prec = 50
            for scenario, (old, new) in curves.items():
                # Restored custom curves are equivalent even when deserialized separately.
                if old.method == "custom_buckets_v1" and old == new:
                    new = old
                pv_before = (Decimal(initial_npv[scenario]) if initial_npv is not None else
                             _discount(initial_amounts, before.report_date, old, factors))
                pv_after = Decimal(rolled_npv[scenario]) if rolled_npv is not None else None
                recalculated = (pv_after if old is new and pv_after is not None else
                                _discount(rolled_amounts, after.report_date, old, factors))
                if pv_after is None:
                    pv_after = recalculated if old is new else _discount(rolled_amounts, after.report_date, new, factors)
                values = {
                    "pv_before": pv_before,
                    "pv_remaining_before": _discount(future, before.report_date, old, factors),
                    "pv_remaining_after": _discount(future, after.report_date, old, factors),
                    "pv_recalculated": recalculated,
                    "pv_after": pv_after,
                    "settled_cash": settled,
                }
                for key, value in values.items():
                    totals[scenario][key] += value
                changes[scenario] = _format_change(values)
                if attribution is not None:
                    own = ScenarioAttribution() if explain_deals else attribution[scenario]
                    _add_attribution(
                        own, values, future, rolled_amounts, factors,
                        before.report_date, after.report_date, old, new,
                        initial is not None, rolled is not None,
                    )
                    if explain_deals:
                        attribution[scenario].add(own)
                        deal_attribution[scenario] = own
                        deal_pv[scenario] = values
        item = {
            "deal_id": deal_id,
            "principal_before": _money(initial.opening_principal if initial else Decimal(0)),
            "principal_after": _money(rolled.opening_principal if rolled else Decimal(0)),
            **changes[base],
        }
        if len(curves) > 1:
            item["scenarios"] = changes
            item["dnpv"] = {
                key: dnpv_change(changes[base], change) for key, change in changes.items() if key != base
            }
            for key, change in item["dnpv"].items():
                if explain_deals and deal_attribution:
                    item["dnpv"][key] = deal_attribution[key].against(
                        deal_attribution[base], change, stress_pv=deal_pv[key], base_pv=deal_pv[base],
                    )
        deal_values.append(item)

    return deal_values


def _add_attribution(totals, values, future, rolled, factors,
                     before_date, after_date, old_curve, new_curve, in_before, in_after):
    if not in_before:
        totals.entries += values["pv_after"]
        return
    if not in_after:
        totals.exits -= values["pv_before"]
        return

    recalculated_before = _discount(rolled, before_date, old_curve, factors)
    states = (
        values["pv_remaining_before"],
        values["pv_remaining_after"],
        recalculated_before,
        values["pv_recalculated"],
    )
    # State bits are time (1), cash flows (2) and curves (4).
    if old_curve is new_curve:
        states += states
    else:
        states += (
            _discount(future, before_date, new_curve, factors),
            _discount(future, after_date, new_curve, factors),
            _discount(rolled, before_date, new_curve, factors),
            values["pv_after"],
        )
    for index, value in enumerate(states):
        totals.states[index] += value
    totals.settled_payments += values["pv_remaining_before"] - values["pv_before"]


def _report(before_date: date, after_date: date, discount_rate: Decimal | None,
            totals: dict[str, dict[str, Decimal]],
            matched: int, count: int, before_rows: int, after_rows: int,
            attribution: dict[str, ScenarioAttribution] | None = None) -> dict:
    changes = {key: _format_change(values) for key, values in totals.items()}
    base = next(iter(changes))
    baseline = changes[base]
    if len(changes) > 1:
        for change in changes.values():
            for moment in ("before", "after"):
                key = f"pv_{moment}"
                change[f"stress_delta_{moment}"] = str(Decimal(change[key]) - Decimal(baseline[key]))
    result = {
        "report_date_before": before_date.isoformat(),
        "report_date_after": after_date.isoformat(),
        "currency": "RUB",
        "annual_discount_rate": str(discount_rate) if discount_rate is not None else None,
        "matched_deals": matched,
        "closed_deals": count - matched,
        "cashflow_rows_before": before_rows,
        "cashflow_rows_after": after_rows,
        "portfolio": baseline,
    }
    if len(changes) > 1:
        result["scenarios"] = changes
    if attribution is not None:
        result["dnpv"] = {
            key: scenario.against(
                attribution[base], dnpv_change(baseline, changes[key]),
                stress_pv=totals[key], base_pv=totals[base],
            )
            for key, scenario in attribution.items() if key != base
        }
    return result


def _format_change(values: dict[str, Decimal]) -> dict[str, str]:
    # Differences between the displayed PV levels balance to the cent.
    before, remaining_before, remaining_after, recalculated, after = (
        Decimal(_money(values[key]))
        for key in ("pv_before", "pv_remaining_before", "pv_remaining_after", "pv_recalculated", "pv_after")
    )
    return {
        "pv_before": str(before),
        "pv_after": str(after),
        "delta_pv": str(after - before),
        "settled_cash": _money(values["settled_cash"]),
        "settled_payments_effect": str(remaining_before - before),
        "time_effect": str(remaining_after - remaining_before),
        "recalculation_effect": str(recalculated - remaining_after),
        "curve_effect": str(after - recalculated),
    }


def _money(value: Decimal) -> str:
    return str(value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
