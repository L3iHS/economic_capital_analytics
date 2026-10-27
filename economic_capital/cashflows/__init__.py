"""Public cash-flow calculation interfaces."""
from .dates import PaymentRule, payment_dates, year_fraction
from .models import CalculationOptions, Deal, Payment, ScheduleResult
from .rates import RateCurve, RatePoint, annuity_payment
from .engine import calculate_schedule

__all__ = ["PaymentRule", "payment_dates", "year_fraction", "CalculationOptions",
           "Deal", "Payment", "ScheduleResult", "RateCurve", "RatePoint", "annuity_payment",
           "calculate_schedule", "deal_from_record", "calculate_record"]

from .records import deal_from_record, calculate_record
