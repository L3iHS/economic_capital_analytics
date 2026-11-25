"""Summarize each saved payment schedule in a fixed number of calendar buckets."""
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal


MONTH_COUNT = 12
ZERO = (Decimal(0), Decimal(0), 0)


def month_number(day: date) -> int:
    return day.year * 12 + day.month - 1


class PaymentOverview:
    def __init__(self, report_date: date):
        self.report_date = report_date
        self.first_month = month_number(report_date + timedelta(days=1))
        self.totals = defaultdict(dict)

    def add(self, currency: str, day: date, principal: Decimal, interest: Decimal) -> None:
        bucket = min(month_number(day) - self.first_month, MONTH_COUNT)
        months = self.totals[currency]
        old_principal, old_interest, count = months.get(bucket, ZERO)
        months[bucket] = (old_principal + principal, old_interest + interest, count + 1)

    def to_dict(self, default_currency: str) -> dict:
        currencies = []
        for currency in sorted(self.totals or {default_currency: {}}):
            totals = self.totals.get(currency, {})
            months = []
            for index in range(MONTH_COUNT):
                year, month = divmod(self.first_month + index, 12)
                months.append({"month": f"{year:04d}-{month + 1:02d}", **self.amounts(totals.get(index, ZERO))})
            currencies.append({"currency": currency, "months": months,
                               "later": self.amounts(totals.get(MONTH_COUNT, ZERO))})
        return {"report_date": self.report_date.isoformat(), "currencies": currencies}

    @staticmethod
    def amounts(totals: tuple[Decimal, Decimal, int]) -> dict:
        principal, interest, count = totals
        return {"principal": format(principal, "f"), "interest": format(interest, "f"),
                "cashflow": format(principal + interest, "f"), "payment_count": count}
