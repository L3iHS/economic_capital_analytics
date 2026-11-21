"""Generate a reproducible portfolio in the case 1 input CSV format."""
import csv
from datetime import date
from decimal import Decimal
from random import Random
from typing import TextIO

from ..cashflows.dates import shift_date

INPUT_DATE_FORMAT = "%d.%m.%Y"
PROFILES = (("ANN", False), ("RGM", False), ("SIMPLE", False), ("SIMPLE", True))
COLUMNS = (
    "deal_id", "discriminator", "currency_id", "report_dttm", "deal_dttm",
    "maturity_dttm", "start_principal_amt", "current_principal_amt",
    "rate_type_cd", "interest_rate", "day_convention_cd", "accrued_interest",
    "interest_payment_rule_start_dttm", "interest_payment_rule_period_cd",
    "interest_payment_rule_day_num", "regular_payment_rule_start_dttm",
    "regular_payment_rule_period_cd", "regular_payment_rule_day_num",
)


def write_portfolio(output: TextIO, *, count: int, seed: int, report_date: date) -> None:
    if count < 1:
        raise ValueError("Deal count must be positive")
    rng = Random(seed)
    start = report_date.strftime(INPUT_DATE_FORMAT)
    writer = csv.writer(output, delimiter=";", lineterminator="\n")
    writer.writerow(COLUMNS)
    for index in range(count):
        kind, deposit = PROFILES[index % len(PROFILES)]
        period_months = rng.choice((1, 3))
        term_months = rng.randint(2, 12) * period_months
        maturity = shift_date(report_date, f"{term_months}M")
        principal = rng.randint(100, 5000) * 1000 * (-1 if deposit else 1)
        rate = Decimal(rng.randint(500, 2000)).scaleb(-4)
        calendar = (start, f"{period_months}M", report_date.day)
        principal_calendar = calendar if kind != "SIMPLE" else ("", "", "")
        writer.writerow((
            index + 1, kind, "RUB", start, start, maturity.strftime(INPUT_DATE_FORMAT),
            principal, principal, "FIXED", rate, "ACT/365", 0,
            *calendar, *principal_calendar,
        ))
