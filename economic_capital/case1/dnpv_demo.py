"""Reproducible monthly data shared by the two dNPV attribution methods."""
import csv
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from functools import lru_cache
from io import StringIO

from ..cashflows import calculate_record
from ..valuation import DiscountCurve
from .comparison import Snapshot, _roll_forward
from .synthetic import COLUMNS, INPUT_DATE_FORMAT, write_portfolio

SEED = 42
PORTFOLIO = "demo:synthetic-monthly"
SCENARIOS = {"up": "Рост ставок", "down": "Снижение ставок"}
MONTHLY_RATES = (
    "0.105", "0.115", "0.110", "0.124", "0.118", "0.132", "0.139",
    "0.125", "0.131", "0.122", "0.137", "0.128",
)


@dataclass(frozen=True)
class DemoMonth:
    snapshot: Snapshot
    rows: dict[str, dict[str, str]]
    curves: dict[str, DiscountCurve]
    market_rate: Decimal
    shifts: dict[str, Decimal]


def read_rows(contents: str) -> dict[str, dict[str, str]]:
    return {row["deal_id"]: row for row in csv.DictReader(StringIO(contents), delimiter=";")}


def _csv(rows) -> str:
    stream = StringIO(newline="")
    writer = csv.DictWriter(stream, COLUMNS, delimiter=";", lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return stream.getvalue()


def schedule_from_row(row: dict[str, str]):
    return calculate_record({
        key: datetime.strptime(value, INPUT_DATE_FORMAT).date() if value and key.endswith("dttm") else value
        for key, value in row.items()
    })


def expected_rows(before: DemoMonth, after_date: date) -> dict[str, dict[str, str]]:
    return read_rows(_roll_forward(before.snapshot, after_date))


def product(row: dict[str, str]) -> str:
    return "DEPOSIT" if Decimal(row["current_principal_amt"]) < 0 else row["discriminator"]


@lru_cache(maxsize=1)
def months() -> tuple[DemoMonth, ...]:
    result = []
    for index, rate in enumerate(map(Decimal, MONTHLY_RATES)):
        report = date(2024, index + 1, 1)
        rows = expected_rows(result[-1], report) if result else {}
        for deal_id, row in rows.items():
            number = int(deal_id)
            if (number + index * 13) % 47 == 0:
                row["current_principal_amt"] = str(
                    (Decimal(row["current_principal_amt"]) * Decimal("0.90")).quantize(Decimal("0.01"))
                )
            if (number + index * 17) % 53 == 0:
                row["interest_rate"] = str(Decimal(row["interest_rate"]) + Decimal("0.015"))
        incoming = StringIO(newline="")
        write_portfolio(incoming, count=220 if index == 0 else 56, seed=SEED + index, report_date=report)
        for deal_id, row in read_rows(incoming.getvalue()).items():
            row["deal_id"] = str(index * 1000 + int(deal_id))
            rows[row["deal_id"]] = row
        schedules = {deal_id: schedule_from_row(row) for deal_id, row in rows.items()}
        snapshot = Snapshot(report, _csv(rows.values()), {
            "cashflows_generated": sum(len(schedule.rows) for schedule in schedules.values()),
        }, schedules)
        base = DiscountCurve.flat("base", "Базовая кривая", rate)
        variation = Decimal(index % 4) / 1000
        shifts = {"up": Decimal("0.018") + variation, "down": -Decimal("0.017") + variation}
        curves = {"base": base, **{
            key: base.shifted(key, SCENARIOS[key], shift) for key, shift in shifts.items()
        }}
        result.append(DemoMonth(snapshot, rows, curves, rate, shifts))
    return tuple(result)
