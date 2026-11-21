"""Roll a synthetic portfolio to a second report date and compare PV by deal."""
import csv
from dataclasses import dataclass, replace
from datetime import date, datetime
from decimal import Decimal, ROUND_HALF_UP
import io

from ..cashflows.dates import year_fraction
from ..cashflows.models import ScheduleResult
from ..valuation import DiscountCurve, present_value
from .client import request_cashflows, schedules_from_response
from .synthetic import INPUT_DATE_FORMAT, write_portfolio


@dataclass(frozen=True)
class Snapshot:
    report_date: date
    portfolio_csv: str
    response: dict
    schedules: dict[str, ScheduleResult]


def compare_portfolio(
    *, before_date: date, after_date: date, count: int, seed: int,
    discount_rate: Decimal, calculator_url: str,
) -> tuple[Snapshot, Snapshot, dict]:
    if after_date <= before_date:
        raise ValueError("The second report date must be after the first")
    curve = DiscountCurve.flat("comparison", "Flat comparison curve", discount_rate)
    output = io.StringIO(newline="")
    write_portfolio(output, count=count, seed=seed, report_date=before_date)
    before = _calculate_snapshot(output.getvalue(), before_date, calculator_url)
    after_csv = _roll_forward(before, after_date)
    after = _calculate_snapshot(after_csv, after_date, calculator_url)
    return before, after, _compare_values(before, after, curve, discount_rate)


def _calculate_snapshot(portfolio_csv: str, report_date: date, calculator_url: str) -> Snapshot:
    if len(portfolio_csv.splitlines()) == 1:
        # Every deal has matured or paid off. The service requires a nonempty batch.
        return Snapshot(report_date, portfolio_csv, {
            "status": "empty_portfolio", "deals_loaded": 0, "cashflows_generated": 0,
            "errors": 0, "row_errors": 0, "cashflows": [],
        }, {})
    response = request_cashflows(portfolio_csv, calculator_url)
    schedules = {
        schedule.deal_id: schedule
        for _, schedule in schedules_from_response(portfolio_csv, response)
    }
    return Snapshot(report_date, portfolio_csv, response, schedules)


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


def _compare_values(before: Snapshot, after: Snapshot, curve: DiscountCurve,
                    discount_rate: Decimal) -> dict:
    deal_values = []
    portfolio_values = dict.fromkeys(
        ("pv_before", "pv_remaining_before", "pv_remaining_after", "pv_after", "settled_cash"), Decimal(0),
    )
    for deal_id, initial in before.schedules.items():
        rolled = after.schedules.get(deal_id)
        future = replace(initial, rows=tuple(row for row in initial.rows if row.date > after.report_date))
        values = {
            "pv_before": present_value(initial, before.report_date, curve).total,
            "pv_remaining_before": present_value(future, before.report_date, curve).total,
            "pv_remaining_after": present_value(future, after.report_date, curve).total,
            "pv_after": present_value(rolled, after.report_date, curve).total if rolled else Decimal(0),
            "settled_cash": sum((row.cashflow for row in initial.rows if row.date <= after.report_date),
                                Decimal(0)),
        }
        for key, value in values.items():
            portfolio_values[key] += value
        deal_values.append({
            "deal_id": deal_id,
            "principal_before": _money(initial.opening_principal),
            "principal_after": _money(rolled.opening_principal if rolled else Decimal(0)),
            **_format_change(values),
        })

    return {
        "report_date_before": before.report_date.isoformat(),
        "report_date_after": after.report_date.isoformat(),
        "currency": "RUB",
        "annual_discount_rate": str(discount_rate),
        "matched_deals": len(after.schedules),
        "closed_deals": len(before.schedules) - len(after.schedules),
        "cashflow_rows_before": before.response["cashflows_generated"],
        "cashflow_rows_after": after.response["cashflows_generated"],
        "portfolio": _format_change(portfolio_values),
        "deals": deal_values,
    }


def _format_change(values: dict[str, Decimal]) -> dict[str, str]:
    # Differences between the displayed PV levels balance to the cent.
    before, remaining_before, remaining_after, after = (
        Decimal(_money(values[key]))
        for key in ("pv_before", "pv_remaining_before", "pv_remaining_after", "pv_after")
    )
    return {
        "pv_before": str(before),
        "pv_after": str(after),
        "delta_pv": str(after - before),
        "settled_cash": _money(values["settled_cash"]),
        "settled_payments_effect": str(remaining_before - before),
        "time_effect": str(remaining_after - remaining_before),
        "recalculation_effect": str(after - remaining_after),
    }


def _money(value: Decimal) -> str:
    return str(value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
