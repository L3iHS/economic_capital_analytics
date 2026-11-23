"""Generate a reproducible portfolio in the case 1 input CSV format."""
import csv
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from random import Random
from typing import TextIO

from ..cashflows.dates import shift_date

INPUT_DATE_FORMAT = "%d.%m.%Y"
PROFILES = (("ANN", False), ("RGM", False), ("SIMPLE", False), ("SIMPLE", True))
PROFILE_NAMES = ("ANN", "RGM", "SIMPLE", "DEPOSIT")
COLUMNS = (
    "deal_id", "discriminator", "currency_id", "report_dttm", "deal_dttm",
    "maturity_dttm", "start_principal_amt", "current_principal_amt",
    "rate_type_cd", "interest_rate", "day_convention_cd", "accrued_interest",
    "interest_payment_rule_start_dttm", "interest_payment_rule_period_cd",
    "interest_payment_rule_day_num", "regular_payment_rule_start_dttm",
    "regular_payment_rule_period_cd", "regular_payment_rule_day_num",
)


@dataclass(frozen=True)
class PortfolioOptions:
    shares: tuple[int, int, int, int] = (34, 33, 33, 0)
    term_months: tuple[int, int] = (2, 36)
    periods: tuple[int, ...] = (1, 3)
    principal: tuple[int, int] = (100_000, 5_000_000)
    rate_bps: tuple[int, int] = (500, 2000)

    def __post_init__(self):
        if any(weight < 0 for weight in self.shares) or sum(self.shares) != 100:
            raise ValueError("Доли типов сделок должны составлять 100%.")
        for (low, high), label, minimum, maximum in (
            (self.term_months, "Срок", 1, 360),
            (self.principal, "Сумма", 1, 1_000_000_000),
            (self.rate_bps, "Ставка", 0, 10_000),
        ):
            if not minimum <= low <= high <= maximum:
                raise ValueError(f"{label}: проверьте границы диапазона.")
        if not self.periods or any(period not in (1, 3) for period in self.periods):
            raise ValueError("Выберите ежемесячные или квартальные платежи.")
        if not self.term_options():
            raise ValueError("В диапазоне сроков нет целого числа выбранных платёжных периодов.")

    def term_options(self) -> dict[int, range]:
        low, high = self.term_months
        return {
            period: range((low + period - 1) // period, high // period + 1)
            for period in dict.fromkeys(self.periods)
            if (low + period - 1) // period <= high // period
        }

    def composition(self, count: int) -> dict[str, int]:
        quotas = [divmod(count * weight, 100) for weight in self.shares]
        counts = [whole for whole, _ in quotas]
        remainder = count - sum(counts)
        order = sorted(range(len(quotas)), key=lambda index: -quotas[index][1])
        for index in order[:remainder]:
            counts[index] += 1
        return dict(zip(PROFILE_NAMES, counts))


def write_portfolio(output: TextIO, *, count: int, seed: int, report_date: date,
                    options: PortfolioOptions | None = None) -> None:
    if count < 1:
        raise ValueError("Deal count must be positive")
    rng = Random(seed)
    if options:
        profiles = [
            profile for profile, amount in zip(PROFILES, options.composition(count).values())
            for _ in range(amount)
        ]
        Random(seed).shuffle(profiles)
        terms = options.term_options()
    start = report_date.strftime(INPUT_DATE_FORMAT)
    writer = csv.writer(output, delimiter=";", lineterminator="\n")
    writer.writerow(COLUMNS)
    for index in range(count):
        if options:
            kind, deposit = profiles[index]
            period_months = rng.choice(tuple(terms))
            term_months = rng.choice(terms[period_months]) * period_months
            amount = rng.randint(*options.principal)
            rate_bps = rng.randint(*options.rate_bps)
        else:
            kind, deposit = PROFILES[index % len(PROFILES)]
            period_months = rng.choice((1, 3))
            term_months = rng.randint(2, 12) * period_months
            amount = rng.randint(100, 5000) * 1000
            rate_bps = rng.randint(500, 2000)
        maturity = shift_date(report_date, f"{term_months}M")
        principal = -amount if deposit else amount
        rate = Decimal(rate_bps).scaleb(-4)
        calendar = (start, f"{period_months}M", report_date.day)
        principal_calendar = calendar if kind != "SIMPLE" else ("", "", "")
        writer.writerow((
            index + 1, kind, "RUB", start, start, maturity.strftime(INPUT_DATE_FORMAT),
            principal, principal, "FIXED", rate, "ACT/365", 0,
            *calendar, *principal_calendar,
        ))
