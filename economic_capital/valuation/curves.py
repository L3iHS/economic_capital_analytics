"""Discount curves on a tenor grid.

"bucket" reproduces the workbook: a payment takes the factor of its bucket, i.e.
it is discounted to the bucket's representative tenor. "exact" discounts to the
payment's own time using linear interpolation of continuous zero rates.
"linear_df" follows case 1: interpolate discount factors directly. Each method
holds its interpolated quantity flat beyond the grid.
"""
from dataclasses import dataclass
from datetime import date
from functools import cached_property
from decimal import Decimal, localcontext
import re

from ..cashflows.dates import shift_date, year_fraction
from ..cashflows.rates import decimal_value

D = Decimal
METHODS = ("bucket", "exact", "linear_df", "custom_buckets_v1")


@dataclass(frozen=True)
class Bucket:
    label: str
    tenor: Decimal

    def end(self, report: date) -> date:
        """Last date of the bucket: report date shifted by the label, e.g. 1.5y -> 18M."""
        match = re.fullmatch(r"([0-9]+(?:\.[0-9]+)?)([dmy])", self.label.strip().lower())
        if not match:
            raise ValueError(f"Unsupported bucket label: {self.label!r}")
        size, unit = D(match[1]), match[2]
        if unit == "d":
            return shift_date(report, f"{int(size)}D")
        months = size * (12 if unit == "y" else 1)
        if months != months.to_integral_value():
            raise ValueError(f"Bucket {self.label!r} is not a whole number of months")
        return shift_date(report, f"{int(months)}M")


# Grid and representative tenors of the organiser workbook, sheet «1 сделка», rows 5-6.
STANDARD_BUCKETS = tuple(Bucket(label, D(tenor)) for label, tenor in (
    ("1d", "0.0028"), ("1m", "0.0417"), ("3m", "0.1667"), ("6m", "0.375"), ("9m", "0.625"),
    ("1y", "0.875"), ("1.5y", "1.25"), ("2y", "1.75"), ("3y", "2.5"), ("4y", "3.5"),
    ("5y", "4.5"), ("6y", "5.5"), ("7y", "6.5"), ("8y", "7.5"), ("9y", "8.5"),
    ("10y", "9.5"), ("15y", "12.5"), ("20y", "17.5"), ("30y", "25"),
))


@dataclass(frozen=True)
class DiscountCurve:
    id: str
    name: str
    buckets: tuple[Bucket, ...]
    factors: tuple[Decimal, ...]
    description: str = ""
    method: str = "bucket"
    rates_pct: tuple[Decimal, ...] = ()

    def __post_init__(self):
        if not self.buckets or len(self.buckets) != len(self.factors):
            raise ValueError("A curve needs one discount factor per bucket")
        if self.method == "custom_buckets_v1" and len(self.rates_pct) != len(self.buckets):
            raise ValueError("Custom curves require rates for every interval")
        if self.method not in METHODS:
            raise ValueError(f"Unsupported discounting method: {self.method!r}")
        factors = tuple(decimal_value(f, f"discount factor {b.label}") for b, f in zip(self.buckets, self.factors))
        if any(f <= 0 for f in factors):
            raise ValueError("Discount factors must be positive")
        object.__setattr__(self, "factors", factors)

    def bucket_index(self, report: date, when: date) -> int:
        """First bucket whose end is on or after the payment date (the workbook's assignment)."""
        if when <= report:
            raise ValueError("Only payments after the report date are discounted")
        for index, end in enumerate(self._bucket_ends(report)):
            if when <= end:
                return index
        raise ValueError(f"Payment on {when} lies beyond the last bucket {self.buckets[-1].label}")

    def factor(self, report: date, when: date) -> Decimal:
        if self.method == "bucket":
            return self.factors[self.bucket_index(report, when)]
        if when <= report:
            raise ValueError("Only payments after the report date are discounted")
        with localcontext() as context:
            context.prec = 50
            time = year_fraction(report, when, "ACT/365")
            if self.method == "custom_buckets_v1":
                rate = self.custom_rate(time)
                return (1 + rate / 100) ** -time
            if self.method == "linear_df":
                return self._interpolate(time, self.factors)
            return (-self.zero_rate_at(time) * time).exp()

    def custom_rate(self, time: Decimal) -> Decimal:
        if not self.rates_pct or not 0 <= time <= self.buckets[-1].tenor:
            raise ValueError("Срок платежа выходит за границы сценария. Увеличьте последний интервал кривой.")
        for b, rate in zip(self.buckets, self.rates_pct):
            if time < b.tenor:
                return rate
        return self.rates_pct[-1]

    def zero_rate_at(self, time: Decimal) -> Decimal:
        """Continuous zero rate, linear between representative tenors, flat outside them."""
        return self._interpolate(time, self.zero_rates())

    def _interpolate(self, time: Decimal, values: tuple[Decimal, ...]) -> Decimal:
        tenors = [bucket.tenor for bucket in self.buckets]
        if time <= tenors[0]:
            return values[0]
        for (t0, r0), (t1, r1) in zip(zip(tenors, values), zip(tenors[1:], values[1:])):
            if time <= t1:
                return r0 + (r1 - r0) * (time - t0) / (t1 - t0)
        return values[-1]

    def with_method(self, id: str, name: str, method: str, description: str = "") -> "DiscountCurve":
        return DiscountCurve(id, name, self.buckets, self.factors, description, method)

    def zero_rates(self) -> tuple[Decimal, ...]:
        """Continuously compounded rates implied at each representative tenor."""
        return self._zero_rates

    @cached_property
    def _zero_rates(self) -> tuple[Decimal, ...]:
        with localcontext() as context:
            context.prec = 50
            return tuple(-f.ln() / b.tenor for b, f in zip(self.buckets, self.factors))

    def _bucket_ends(self, report: date) -> tuple[date, ...]:
        cache = self.__dict__.setdefault("_ends", {})
        if report not in cache:
            cache[report] = tuple(b.end(report) for b in self.buckets)
        return cache[report]

    def shifted(self, id: str, name: str, shift: Decimal, description: str = "") -> "DiscountCurve":
        """Parallel shift of the implied zero rates; shift is a fraction, 0.01 = +100 bp."""
        shift = decimal_value(shift, "shift")
        with localcontext() as context:
            context.prec = 50
            factors = tuple(f * (-shift * b.tenor).exp() for b, f in zip(self.buckets, self.factors))
        return DiscountCurve(id, name, self.buckets, factors, description, self.method)

    @classmethod
    def flat(cls, id: str, name: str, rate: Decimal, buckets=STANDARD_BUCKETS,
             description: str = "", method: str = "exact") -> "DiscountCurve":
        """Annually compounded flat rate: DF = (1 + rate) ** -t; exact time by default."""
        rate = decimal_value(rate, "rate")
        if rate <= -1:
            raise ValueError("Flat rate must exceed -100%")
        with localcontext() as context:
            context.prec = 50
            factors = tuple(((1 + rate).ln() * -b.tenor).exp() for b in buckets)
        return cls(id, name, tuple(buckets), factors, description, method)
