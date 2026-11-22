"""Inputs and outputs independent of Excel, HTTP and model providers."""
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from .dates import PaymentRule
from .rates import RateCurve

D = Decimal


@dataclass(frozen=True)
class CalculationOptions:
    settle_maturity: bool = True
    round_cash: bool = False
    day_count_override: str | None = None
    contract_only: bool = False
    floating_rate_mode: str | None = None


@dataclass(frozen=True)
class Deal:
    deal_id: str
    kind: str
    report_date: date
    start_date: date
    maturity: date
    principal: Decimal
    rates: RateCurve
    day_count: str = "ACT/ACT ISDA"
    principal_rule: PaymentRule | None = None
    interest_rule: PaymentRule | None = None
    interest_dates: tuple[date, ...] | None = None
    principal_payments: tuple[tuple[date, Decimal], ...] | None = None
    accrued_interest: Decimal | None = None
    last_interest_date: date | None = None
    warnings: tuple[str, ...] = ()
    currency: str = "RUB"


@dataclass(frozen=True)
class Payment:
    date: date
    principal: Decimal
    interest: Decimal
    balance: Decimal
    accrual_start: date | None = None

    @property
    def cashflow(self) -> Decimal:
        return self.principal + self.interest


@dataclass(frozen=True)
class ScheduleResult:
    deal_id: str
    opening_principal: Decimal
    rows: tuple[Payment, ...]
    warnings: tuple[str, ...] = ()
    currency: str = "RUB"
    day_count: str = "ACT/365"

    @property
    def ending_balance(self) -> Decimal:
        return self.rows[-1].balance if self.rows else self.opening_principal

    @property
    def principal_total(self) -> Decimal:
        return sum((r.principal for r in self.rows), D(0))

    @property
    def interest_total(self) -> Decimal:
        return sum((r.interest for r in self.rows), D(0))

    @property
    def cashflow_total(self) -> Decimal:
        return sum((r.cashflow for r in self.rows), D(0))

    def payment_records(self, *, round_to_cents: bool = False) -> list[dict[str, str]]:
        amount_format = ".2f" if round_to_cents else ""
        return [
            {"date": row.date.isoformat(), "principal": format(row.principal, amount_format),
             "interest": format(row.interest, amount_format), "cashflow": format(row.cashflow, amount_format),
             "balance": format(row.balance, amount_format)}
            for row in self.rows
        ]

    def to_dict(self) -> dict:
        return {
            "deal_id": self.deal_id,
            "currency": self.currency,
            "opening_principal": str(self.opening_principal),
            "ending_balance": str(self.ending_balance),
            "principal_total": str(self.principal_total),
            "interest_total": str(self.interest_total),
            "cashflow_total": str(self.cashflow_total),
            "warnings": list(self.warnings),
            "payments": self.payment_records(),
        }
