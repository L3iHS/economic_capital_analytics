"""Decimal coupon timelines; rates are fractions, e.g. 0.075."""
from bisect import bisect_right
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation, localcontext
from .dates import year_fraction

D = Decimal


def decimal_value(value, name: str = "value") -> Decimal:
    if isinstance(value, bool) or value is None:
        raise ValueError(f"{name} must be a finite number")
    try:
        number = D(str(value))
    except (InvalidOperation, ValueError, TypeError) as error:
        raise ValueError(f"{name} must be a finite number") from error
    if not number.is_finite():
        raise ValueError(f"{name} must be a finite number")
    return number


@dataclass(frozen=True)
class RatePoint:
    effective_date: date
    rate: Decimal

    def __post_init__(self):
        if not isinstance(self.effective_date, date):
            raise ValueError("Rate fixing requires a date")
        object.__setattr__(self, "rate", decimal_value(self.rate, "rate"))


@dataclass(frozen=True)
class RateCurve:
    points: tuple[RatePoint, ...]

    def __post_init__(self):
        if not self.points:
            raise ValueError("At least one rate fixing is required")
        unique = {}
        for point in self.points:
            if point.effective_date in unique and unique[point.effective_date] != point.rate:
                raise ValueError("Conflicting rate fixings on the same date")
            unique[point.effective_date] = point.rate
        object.__setattr__(self, "points", tuple(RatePoint(d, r) for d, r in sorted(unique.items())))

    def at(self, when: date) -> Decimal:
        index = bisect_right([p.effective_date for p in self.points], when) - 1
        if index < 0:
            raise ValueError(f"No rate fixing on or before {when}")
        return self.points[index].rate

    def interest(self, principal: Decimal, start: date, end: date, convention: str) -> Decimal:
        if end < start:
            raise ValueError("Accrual end precedes start")
        boundaries = [start] + [p.effective_date for p in self.points if start < p.effective_date < end] + [end]
        with localcontext() as context:
            context.prec = 50
            return sum((principal * self.at(a) * year_fraction(a, b, convention)
                        for a, b in zip(boundaries, boundaries[1:]) if a < b), D(0))


def annuity_payment(principal: Decimal, period_rate: Decimal, count: int) -> Decimal:
    principal, period_rate = decimal_value(principal, "principal"), decimal_value(period_rate, "period rate")
    if principal < 0 or isinstance(count, bool) or not isinstance(count, int) or count <= 0:
        raise ValueError("Annuity requires nonnegative principal and a positive integer term")
    if period_rate <= -1:
        raise ValueError("Period rate must exceed -1")
    with localcontext() as context:
        context.prec = 50
        if period_rate == 0:
            return principal / count
        denominator = 1 - (1 + period_rate) ** (-count)
        return principal / count if denominator == 0 else principal * period_rate / denominator
