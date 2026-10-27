"""Contract calendars and day-count fractions."""
from calendar import isleap, monthrange
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal, localcontext
import re

D = Decimal


def period_parts(code: str, *, signed: bool = False) -> tuple[int, str]:
    pattern = r"(-?[1-9][0-9]*)([DMYW])" if signed else r"([1-9][0-9]*)([DMYW])"
    match = re.fullmatch(pattern, str(code).strip().upper())
    if not match:
        raise ValueError(f"Unsupported period: {code!r}")
    return int(match[1]), match[2]


def shift_date(value: date, code: str, day: int | None = None) -> date:
    count, unit = period_parts(code, signed=True)
    if unit in ("D", "W"):
        return value + timedelta(days=count * (7 if unit == "W" else 1))
    months = count * (12 if unit == "Y" else 1)
    index = value.year * 12 + value.month - 1 + months
    year, month = divmod(index, 12)
    month += 1
    maximum = monthrange(year, month)[1]
    requested = value.day if day is None else day
    return date(year, month, maximum if requested == -1 else min(requested, maximum))


@dataclass(frozen=True)
class PaymentRule:
    start: date
    period: str = "1M"
    day: int | None = None

    def __post_init__(self):
        if not isinstance(self.start, date):
            raise ValueError("Payment-rule start must be a date")
        object.__setattr__(self, "period", self.period.strip().upper())
        if self.period != "ENDDATE":
            _, unit = period_parts(self.period)
            if unit in ("D", "W") and self.day is not None:
                raise ValueError("Day-of-month applies only to monthly/yearly rules")
        if self.day is not None and (isinstance(self.day, bool) or not isinstance(self.day, int)
                                     or self.day not in (-1, *range(1, 32))):
            raise ValueError("Day-of-month must be 1..31 or -1")


def rule_dates(rule: PaymentRule, maturity: date) -> tuple[date, ...]:
    if rule.period == "ENDDATE":
        return (maturity,)
    count, unit = period_parts(rule.period)
    result = []
    for index in range(100_000):
        if unit in ("M", "Y"):
            months = count * index * (12 if unit == "Y" else 1)
            if months:
                current = shift_date(rule.start, f"{months}M", rule.day)
            else:
                maximum = monthrange(rule.start.year, rule.start.month)[1]
                requested = rule.start.day if rule.day is None else rule.day
                current = rule.start.replace(day=maximum if requested == -1 else min(requested, maximum))
        else:
            current = rule.start + timedelta(days=count * index * (7 if unit == "W" else 1))
        if current > maturity:
            break
        if current >= rule.start:
            result.append(current)
    else:
        raise ValueError("Payment schedule exceeds 100,000 dates")
    return tuple(sorted(set(result) | {maturity}))


def payment_dates(rule: PaymentRule, after: date, maturity: date) -> tuple[date, ...]:
    if after > maturity:
        raise ValueError("Report date is after maturity")
    return tuple(value for value in rule_dates(rule, maturity) if value > after)


def previous_payment(rule: PaymentRule, at: date, deal_start: date) -> date:
    if rule.period == "ENDDATE":
        return deal_start
    # rule_dates appends its supplied endpoint; it is not a contractual coupon.
    actual = rule_dates(rule, at + timedelta(days=1))
    past = [d for d in actual if d <= at and d >= deal_start]
    return max(past, default=deal_start)


def year_fraction(start: date, end: date, convention: str = "ACT/365") -> Decimal:
    if end < start:
        raise ValueError("Accrual end precedes start")
    code = convention.upper().strip().replace(".", " ")
    with localcontext() as context:
        context.prec = 50
        if code in ("ACT/365", "ACT/365F", "ACT/365 FIXED"):
            return D((end - start).days) / D(365)
        if code not in ("ACT/ACT", "ACT/ACT ISDA"):
            raise ValueError(f"Unsupported day-count convention: {convention!r}")
        result = D(0)
        cursor = start
        while cursor < end:
            boundary = min(end, date(cursor.year + 1, 1, 1))
            result += D((boundary - cursor).days) / D(366 if isleap(cursor.year) else 365)
            cursor = boundary
        return +result
