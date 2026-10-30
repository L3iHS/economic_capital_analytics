"""Present value of a contractual schedule on a bucketed discount curve."""
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, localcontext

from ..cashflows.models import ScheduleResult
from .curves import DiscountCurve

D = Decimal


@dataclass(frozen=True)
class Valuation:
    curve_id: str
    total: Decimal
    principal: Decimal
    interest: Decimal
    by_bucket: tuple[Decimal, ...]


def present_value(result: ScheduleResult, report: date, curve: DiscountCurve) -> Valuation:
    """PV = sum(CF_i * DF_bucket(i)); principal and interest legs are valued separately."""
    with localcontext() as context:
        context.prec = 50
        principal, interest = D(0), D(0)
        by_bucket = [D(0)] * len(curve.buckets)
        for row in result.rows:
            index = curve.bucket_index(report, row.date)
            factor = curve.factor(report, row.date)
            principal += row.principal * factor
            interest += row.interest * factor
            by_bucket[index] += row.cashflow * factor
        return Valuation(curve.id, principal + interest, principal, interest, tuple(by_bucket))
