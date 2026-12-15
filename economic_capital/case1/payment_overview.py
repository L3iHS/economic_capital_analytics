"""Summarize payments by calendar month and by the snapshot's maturity grid."""
from bisect import bisect_left
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal

from ..valuation.curves import Bucket


MONTH_COUNT = 12
ZERO = (Decimal(0), Decimal(0), 0)


def month_number(day: date) -> int:
    return day.year * 12 + day.month - 1


class PaymentOverview:
    def __init__(self, report_date: date, buckets: tuple[Bucket, ...] = ()):
        self.report_date = report_date
        self.first_month = month_number(report_date + timedelta(days=1))
        self.totals = defaultdict(dict)
        self.buckets = buckets
        self.ends = tuple(bucket.end(report_date) for bucket in buckets)
        self.by_term = defaultdict(dict)

    def add(self, currency: str, day: date, principal: Decimal, interest: Decimal) -> None:
        bucket = min(month_number(day) - self.first_month, MONTH_COUNT)
        self._add(self.totals[currency], bucket, principal, interest)
        if self.ends:
            self._add(self.by_term[currency], bisect_left(self.ends, day), principal, interest)

    @staticmethod
    def _add(totals: dict, index: int, principal: Decimal, interest: Decimal) -> None:
        old_principal, old_interest, count = totals.get(index, ZERO)
        totals[index] = (old_principal + principal, old_interest + interest, count + 1)

    def to_dict(self, default_currency: str) -> dict:
        currencies = []
        for currency in sorted(self.totals or {default_currency: {}}):
            totals = self.totals.get(currency, {})
            months = []
            for index in range(MONTH_COUNT):
                year, month = divmod(self.first_month + index, 12)
                months.append({"month": f"{year:04d}-{month + 1:02d}", **self.amounts(totals.get(index, ZERO))})
            terms = self.by_term.get(currency, {})
            intervals = [
                {"label": bucket.label, "end": self.ends[i].isoformat(), **self.amounts(terms.get(i, ZERO))}
                for i, bucket in enumerate(self.buckets)
            ]
            if len(self.ends) in terms:
                intervals.append({"label": None, "end": None, **self.amounts(terms[len(self.ends)])})
            currencies.append({"currency": currency, "months": months, "terms": intervals,
                               "later": self.amounts(totals.get(MONTH_COUNT, ZERO))})
        return {"report_date": self.report_date.isoformat(), "currencies": currencies}

    @staticmethod
    def amounts(totals: tuple[Decimal, Decimal, int]) -> dict:
        principal, interest, count = totals
        return {"principal": format(principal, "f"), "interest": format(interest, "f"),
                "cashflow": format(principal + interest, "f"), "payment_count": count}
