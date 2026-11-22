"""Principal and interest are separate events on one contractual timeline."""
from collections import defaultdict
from dataclasses import replace
from datetime import date
from decimal import Decimal, ROUND_HALF_UP, localcontext

from .dates import PaymentRule, payment_dates, period_parts, previous_payment, rule_dates
from .models import CalculationOptions, Deal, Payment, ScheduleResult
from .rates import annuity_payment, decimal_value

D = Decimal
CENT = D("0.01")


def _cash(value: Decimal, options: CalculationOptions) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP) if options.round_cash else value


def _principal_schedule(deal: Deal) -> dict[date, Decimal] | None:
    if deal.principal_payments is None:
        return None
    payments = defaultdict(lambda: D(0))
    for when, amount in deal.principal_payments:
        if not isinstance(when, date) or when < deal.start_date or when > deal.maturity:
            raise ValueError("Explicit principal payment lies outside the deal")
        amount = decimal_value(amount, "principal payment")
        if amount < 0:
            raise ValueError("Principal repayments cannot be negative")
        payments[when] += amount
    return dict(payments)


def _initial_accrual(deal, interest_rule, equal_part, explicit, convention):
    if deal.accrued_interest is not None:
        accrued = decimal_value(deal.accrued_interest, "accrued interest")
        start = deal.last_interest_date if accrued else deal.report_date
        if start is not None and not deal.start_date <= start <= deal.report_date:
            start = None
        return accrued, start, ()
    if deal.last_interest_date is not None:
        start = deal.last_interest_date
    elif deal.interest_dates is not None:
        start = max((d for d in deal.interest_dates if deal.start_date <= d <= deal.report_date),
                    default=deal.start_date)
    else:
        start = previous_payment(interest_rule, deal.report_date, deal.start_date)
    if start < deal.start_date or start > deal.report_date:
        raise ValueError("Previous interest date lies outside the elapsed deal period")
    historical = {}
    if explicit is not None:
        historical = {d: a for d, a in explicit.items() if start < d <= deal.report_date}
    elif deal.kind.upper() == "RGM" and deal.principal_rule is not None:
        historical = {d: equal_part for d in rule_dates(deal.principal_rule, deal.report_date)
                      if start < d <= deal.report_date and d in rule_dates(deal.principal_rule, deal.maturity)}
    balance = decimal_value(deal.principal, "principal") + sum(historical.values(), D(0))
    cursor, accrued = start, D(0)
    for when, amount in sorted(historical.items()):
        accrued += deal.rates.interest(balance, cursor, when, convention)
        balance -= amount
        cursor = when
    accrued += deal.rates.interest(balance, cursor, deal.report_date, convention)
    warnings = (f"Accrued interest inferred from {start.isoformat()}",) if start < deal.report_date else ()
    return accrued, start, warnings


def calculate_schedule(deal: Deal, options: CalculationOptions | None = None) -> ScheduleResult:
    """Calculate future contractual payments strictly after report_date.

    Rates are an explicit timeline, not an external-data lookup. By default the
    maturity payment settles principal and any unpaid interest. Turning off
    settle_maturity reproduces a fixed-payment example with residual debt.
    """
    options = options or CalculationOptions()
    with localcontext() as context:
        context.prec = 50
        principal = decimal_value(deal.principal, "principal")
        direction = D(-1) if principal < 0 else D(1)
        normalised = replace(
            deal, principal=abs(principal), kind=deal.kind.upper(),
            accrued_interest=(decimal_value(deal.accrued_interest, "accrued interest") * direction
                              if deal.accrued_interest is not None else None),
            principal_payments=(tuple((d, decimal_value(a, "principal payment") * direction)
                                      for d, a in deal.principal_payments)
                                if deal.principal_payments is not None else None),
        )
        result = _calculate(normalised, options)
        if direction > 0:
            return result
        return replace(result, opening_principal=principal,
                       rows=tuple(replace(r, principal=-r.principal, interest=-r.interest, balance=-r.balance)
                                  for r in result.rows))


def _calculate(deal: Deal, options: CalculationOptions) -> ScheduleResult:
    kind = deal.kind.upper()
    if kind not in ("ANN", "RGM", "SIMPLE"):
        raise ValueError(f"Unsupported payment type: {deal.kind!r}")
    principal = decimal_value(deal.principal, "principal")
    if principal < 0:
        raise ValueError("Principal cannot be negative")
    if not deal.start_date <= deal.report_date < deal.maturity:
        raise ValueError("Require deal start <= report date < maturity")
    if options.round_cash and principal != principal.quantize(CENT):
        raise ValueError("Cash rounding requires opening principal in whole cents")
    convention = options.day_count_override or deal.day_count
    # Validate the convention even for a zero-length elapsed coupon.
    from .dates import year_fraction
    year_fraction(deal.report_date, deal.report_date, convention)
    explicit = _principal_schedule(deal)
    regular = deal.principal_rule or deal.interest_rule or PaymentRule(deal.start_date, "ENDDATE")
    interest_rule = deal.interest_rule or deal.principal_rule or PaymentRule(deal.start_date, "ENDDATE")
    principal_dates = payment_dates(regular, deal.report_date, deal.maturity)
    if explicit is not None:
        principal_dates = tuple(sorted(d for d in explicit if d > deal.report_date))
        future_total = sum((explicit[d] for d in principal_dates), D(0))
        if future_total > principal:
            raise ValueError("Explicit future principal repayments exceed the current balance")
    elif kind == "SIMPLE":
        principal_dates = (deal.maturity,)
    if deal.interest_dates is not None:
        if any(d < deal.start_date or d > deal.maturity for d in deal.interest_dates):
            raise ValueError("Explicit interest date lies outside the deal")
        interest_dates = tuple(sorted({d for d in deal.interest_dates if d > deal.report_date} | {deal.maturity}))
    else:
        interest_dates = payment_dates(interest_rule, deal.report_date, deal.maturity)
    if kind == "ANN" and explicit is None and principal_dates != interest_dates:
        raise ValueError("ANN requires matching regular-payment and interest calendars")
    if options.settle_maturity:
        principal_dates = tuple(sorted(set(principal_dates) | {deal.maturity}))
    equal_part = _cash(principal / len(principal_dates), options) if principal_dates else D(0)
    accrued, accrual_start, inferred = _initial_accrual(deal, interest_rule, equal_part, explicit, convention)
    warnings = tuple(dict.fromkeys(deal.warnings + inferred))
    if principal == 0:
        # Zero principal keeps only the accrued amount already calculated as of the report date.
        rows = (Payment(interest_dates[0], D(0), _cash(accrued, options), D(0)),) if accrued else ()
        return ScheduleResult(deal.deal_id, principal, rows, warnings, deal.currency, convention)
    events = sorted(set(principal_dates) | set(interest_dates))
    balance, cursor = principal, deal.report_date
    rate_seen = deal.rates.at(deal.report_date)
    fixed_annuity = None
    if kind == "ANN" and explicit is None:
        if regular.period == "ENDDATE":
            fraction = D((deal.maturity - deal.report_date).days) / 365
        else:
            size, unit = period_parts(regular.period)
            fraction = D(size) / 12 if unit == "M" else (D(size) if unit == "Y" else D(size * (7 if unit == "W" else 1)) / 365)
        fixed_annuity = _cash(annuity_payment(principal, rate_seen * fraction, len(principal_dates)), options)
    rows = []
    for when in events:
        accrued += deal.rates.interest(balance, cursor, when, convention)
        pays_interest = when in interest_dates
        interest = _cash(accrued, options) if pays_interest else D(0)
        if pays_interest:
            accrued = D(0)
        repayment = D(0)
        if when in principal_dates:
            if explicit is not None:
                repayment = _cash(explicit.get(when, D(0)), options)
            elif kind == "SIMPLE":
                repayment = balance
            elif kind == "RGM":
                repayment = min(equal_part, balance)
            else:
                current_rate = deal.rates.at(when)
                if current_rate != rate_seen:
                    remaining = sum(d >= when for d in principal_dates)
                    fixed_annuity = _cash(annuity_payment(balance, current_rate * fraction, remaining), options)
                    rate_seen = current_rate
                repayment = fixed_annuity - interest
            if when == deal.maturity and options.settle_maturity:
                repayment = balance
            if repayment < 0:
                raise ValueError("Annuity payment does not cover interest; negative amortisation needs an explicit policy")
            if repayment > balance:
                if explicit is not None:
                    raise ValueError("Rounded explicit principal repayment exceeds the remaining balance")
                repayment = balance
        balance -= repayment
        rows.append(Payment(when, repayment, interest, balance, accrual_start if pays_interest else None))
        if pays_interest:
            accrual_start = when
        cursor = when
    return ScheduleResult(deal.deal_id, principal, tuple(rows), warnings, deal.currency, convention)
