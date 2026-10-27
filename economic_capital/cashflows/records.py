"""Translate named spreadsheet/JSON fields into contractual calculation inputs."""
from datetime import date, datetime
from decimal import localcontext
from collections.abc import Mapping

from .dates import PaymentRule, rule_dates, shift_date
from .models import CalculationOptions, Deal
from .rates import RateCurve, RatePoint, decimal_value
from .engine import calculate_schedule


def present(value):
    return value is not None and value != ""


def as_date(value, name="date"):
    if isinstance(value, datetime):
        if value.time().isoformat() != "00:00:00":
            raise ValueError(f"{name}: intraday timestamps are not supported")
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return as_date(datetime.fromisoformat(str(value).strip()), name)
    except (ValueError, TypeError) as error:
        raise ValueError(f"{name} must be an ISO calendar date") from error


def dates_from_field(value):
    if not present(value):
        return None
    if isinstance(value, (date, datetime)):
        return (as_date(value),)
    entries = value if isinstance(value, (list, tuple)) else str(value).split()
    return tuple(sorted({as_date(v) for v in entries}))


def pairs_from_field(value, name):
    if not present(value):
        return None
    entries = value if isinstance(value, (list, tuple)) else str(value).split()
    result = []
    for entry in entries:
        parts = entry.split(",") if isinstance(entry, str) else entry
        if not isinstance(parts, (list, tuple)) or len(parts) != 2:
            raise ValueError(f"{name}: expected date,number pairs")
        result.append((as_date(parts[0], name), decimal_value(parts[1], name)))
    return tuple(sorted(result))


def _rule(record, prefix, start):
    period = record.get(prefix + "_period_cd")
    if not present(period):
        return None
    day = record.get(prefix + "_day_num")
    if present(day):
        number = decimal_value(day, prefix + "_day_num")
        if number != number.to_integral_value():
            raise ValueError("Payment day must be an integer")
        day = int(number)
    else:
        day = None
    return PaymentRule(as_date(record.get(prefix + "_start_dttm") or start), str(period), day)


def _rates(record, options, start, report, maturity, index_curves, warnings):
    rate = decimal_value(record.get("interest_rate"), "interest_rate")
    floor = record.get("floor_limit_interest_rate")
    cap = record.get("cap_limit_interest_rate")
    floor = decimal_value(floor, "floor") if present(floor) else None
    cap = decimal_value(cap, "cap") if present(cap) else None
    if floor is not None and cap is not None and floor > cap:
        raise ValueError("Interest-rate floor exceeds cap")

    def limited(value):
        if floor is not None:
            value = max(floor, value)
        if cap is not None:
            value = min(cap, value)
        return value

    fixed = pairs_from_field(record.get("repricing_dttm_rate_schedule_fixed"), "fixed rate schedule")
    seen = {}
    for when, value in fixed or ():
        if when in seen and seen[when] != value:
            raise ValueError("Conflicting fixed rate fixings on the same date")
        seen[when] = value
    if present(record.get("repricing_dttm_rate_schedule")):
        raise ValueError("repricing_dttm_rate_schedule needs a documented format")
    rate_type = str(record.get("rate_type_cd", "")).upper()
    if rate_type == "FIXED":
        points = {start: limited(rate)}
        for when, value in fixed or ():
            if not start <= when <= maturity:
                raise ValueError("Fixed rate date lies outside the deal")
            points[when] = limited(value)
        return RateCurve(tuple(RatePoint(d, r) for d, r in points.items()))
    if rate_type != "FLOAT":
        raise ValueError(f"Unsupported rate type: {rate_type!r}")
    mode = options.floating_rate_mode
    if mode not in ("spread_plus_index", "current_coupon"):
        raise ValueError("FLOAT requires floating_rate_mode: spread_plus_index or current_coupon")
    if fixed:
        raise ValueError("FLOAT with repricing_dttm_rate_schedule_fixed needs clarification")
    name = record.get("base_indicator")
    if not name or name not in index_curves:
        raise ValueError(f"Missing floating index curve: {name!r}")
    index = index_curves[name]
    lag = record.get("indicator_lag_cd")

    def fixing(when):
        lookup = shift_date(when, str(lag)) if present(lag) else when
        # Never use realised observations after the valuation date.
        return index.at(min(lookup, report))

    initial = record.get("base_indicator_rate")
    current_index = decimal_value(initial, "base_indicator_rate") if present(initial) else fixing(report)
    spread = rate if mode == "spread_plus_index" else rate - current_index
    reset_rule = _rule(record, "repricing_rule", start)
    explicit = dates_from_field(record.get("repricing_dttm_schedule"))
    resets = explicit if explicit is not None else (
        tuple(d for d in rule_dates(reset_rule, maturity) if d < maturity) if reset_rule else ()
    )
    if any(d > maturity for d in resets):
        raise ValueError("Repricing date lies outside the deal")
    if not resets:
        points = {start: limited(spread + current_index)}
        warnings.append("FLOAT: no reset calendar; current coupon held to maturity")
    else:
        initial_reset = max((d for d in resets if d <= start), default=start)
        points = {start: limited(spread + fixing(initial_reset))}
        for when in resets:
            if when > start:
                points[when] = limited(spread + fixing(when))
        active = max(start, max((d for d in resets if d <= report), default=start))
        points[active] = limited(spread + current_index)
    warnings.append(f"FLOAT mode={mode}; future index observations frozen at report date")
    return RateCurve(tuple(RatePoint(d, r) for d, r in points.items()))


def deal_from_record(record: Mapping, *, index_curves=None, options=None) -> Deal:
    options = options or CalculationOptions()
    if not isinstance(record, Mapping) or not all(isinstance(k, str) for k in record):
        raise ValueError("A deal must be an object with named fields")
    warnings = []
    subsidy = sorted(k for k, v in record.items() if k.startswith("sub_") and present(v))
    if subsidy:
        if not options.contract_only:
            raise ValueError("Unspecified sub_* leg: " + ", ".join(subsidy))
        warnings.append("Excluded sub_* leg; output contains the main contractual leg only")
    if present(record.get("behavior_model_cd")):
        warnings.append("Behaviour model not applied: contractual cash flows only")
    start = as_date(record.get("deal_dttm"), "deal_dttm")
    report = as_date(record.get("report_dttm"), "report_dttm")
    maturity = as_date(record.get("maturity_dttm"), "maturity_dttm")
    with localcontext() as context:
        context.prec = 50
        rates = _rates(record, options, start, report, maturity, index_curves or {}, warnings)
    convention = str(record.get("day_convention_cd") or "ACT/ACT ISDA").upper()
    if convention == "ACT/ACT":
        warnings.append("ACT/ACT interpreted as ACT/ACT ISDA")
    accrued = record.get("accrued_interest")
    return Deal(
        deal_id=str(record.get("deal_id", "")),
        kind=str(record.get("discriminator", "")).upper(),
        report_date=report, start_date=start, maturity=maturity,
        principal=decimal_value(record.get("current_principal_amt"), "current_principal_amt"),
        rates=rates, day_count=convention,
        principal_rule=_rule(record, "regular_payment_rule", start),
        interest_rule=_rule(record, "interest_payment_rule", start),
        interest_dates=dates_from_field(record.get("interest_payment")),
        principal_payments=pairs_from_field(record.get("principal_payment"), "principal_payment"),
        accrued_interest=decimal_value(accrued, "accrued_interest") if present(accrued) else None,
        warnings=tuple(warnings), currency=str(record.get("currency_id") or "RUB"),
    )


def calculate_record(record, *, index_curves=None, options=None):
    return calculate_schedule(deal_from_record(record, index_curves=index_curves, options=options), options)
