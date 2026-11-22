"""Present value of a contractual schedule on a bucketed discount curve."""
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, localcontext

from ..cashflows.models import ScheduleResult
from .curves import DiscountCurve

D = Decimal


@dataclass(frozen=True)
class PaymentValue:
    bucket_index: int
    factor: Decimal
    total: Decimal


@dataclass(frozen=True)
class Valuation:
    curve_id: str
    total: Decimal
    principal: Decimal
    interest: Decimal
    by_bucket: tuple[Decimal, ...]
    payments: tuple[PaymentValue, ...] = ()


def present_value(
    result: ScheduleResult, report: date, curve: DiscountCurve, *, include_payments: bool = False,
) -> Valuation:
    """Value each cash flow with the curve's method and sum the principal and interest legs."""
    with localcontext() as context:
        context.prec = 50
        principal, interest = D(0), D(0)
        by_bucket = [D(0)] * len(curve.buckets)
        payments = []
        for row in result.rows:
            index = curve.bucket_index(report, row.date)
            factor = curve.factor(report, row.date)
            principal += row.principal * factor
            interest += row.interest * factor
            payment_pv = row.cashflow * factor
            by_bucket[index] += payment_pv
            if include_payments:
                payments.append(PaymentValue(index, factor, payment_pv))
        return Valuation(curve.id, principal + interest, principal, interest, tuple(by_bucket), tuple(payments))
