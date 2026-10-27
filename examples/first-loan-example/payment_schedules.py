"""Reproduce the supplied ANN example and compare explicit payment scenarios.

Read-only XLSX extraction uses cached values plus source formula metadata.
This educational model is separate from the bank's unspecified NPV/EC method.
"""

from __future__ import annotations

import argparse
import calendar
import hashlib
import json
import posixpath
import xml.etree.ElementTree as ET
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP, getcontext
from pathlib import Path
from zipfile import ZipFile

getcontext().prec = 40
D = Decimal
CENT = D("0.01")
NS = {"s": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
REL_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


def money(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def read_source(path: Path) -> dict:
    """Read named worksheets, without editing or recalculating the source file."""
    with ZipFile(path) as archive:
        workbook = ET.fromstring(archive.read("xl/workbook.xml"))
        properties = workbook.find("s:workbookPr", NS)
        if properties is not None and properties.get("date1904") in ("1", "true"):
            raise ValueError("The example importer expects the Excel 1900 date system.")
        shared = []
        if "xl/sharedStrings.xml" in archive.namelist():
            shared = [
                "".join(node.itertext())
                for node in ET.fromstring(archive.read("xl/sharedStrings.xml")).findall("s:si", NS)
            ]
        relationships = {
            item.get("Id"): item.get("Target")
            for item in ET.fromstring(archive.read("xl/_rels/workbook.xml.rels"))
        }
        sheets = {}
        for sheet in workbook.findall("s:sheets/s:sheet", NS):
            target = relationships[sheet.get(f"{{{REL_NS}}}id")]
            filename = target.lstrip("/") if target.startswith("/") else posixpath.normpath("xl/" + target)
            cells = {}
            for cell in ET.fromstring(archive.read(filename)).findall(".//s:sheetData/s:row/s:c", NS):
                value = cell.find("s:v", NS)
                value = value.text if value is not None else None
                if cell.get("t") == "s" and value is not None:
                    value = shared[int(value)]
                elif cell.get("t") == "inlineStr":
                    value = "".join(cell.find("s:is", NS).itertext())
                formula = cell.find("s:f", NS)
                cells[cell.get("r")] = {"value": value, "formula": formula.text if formula is not None else None}
            sheets[sheet.get("name")] = cells
        return sheets


def excel_date(value: str) -> date:
    return date(1899, 12, 30) + timedelta(days=int(value))


def add_months(value: date, months: int) -> date:
    month_index = value.year * 12 + value.month - 1 + months
    year, month = divmod(month_index, 12)
    month += 1
    return date(year, month, min(value.day, calendar.monthrange(year, month)[1]))


def discount_factors(days: list[int], rate: Decimal, basis: Decimal) -> list[Decimal]:
    coefficient = D(1)
    result = []
    for length in days:
        coefficient /= 1 + rate * D(length) / basis
        result.append(coefficient)
    return result


def build_schedule(
    principal: Decimal, loan_rate: Decimal, days: list[int], basis: Decimal, kind: str
) -> tuple[list[dict], Decimal | None]:
    count = len(days)
    annuity = money(principal / sum(discount_factors(days, loan_rate, basis))) if kind == "ANN" else None
    fixed_principal = money(principal / count)
    balance = principal
    rows = []
    for index, length in enumerate(days):
        interest = money(balance * loan_rate * D(length) / basis)
        last = index == count - 1
        if kind == "ANN":
            payment = balance + interest if last else min(annuity, balance + interest)
            repayment = money(payment - interest)
        elif kind == "SIMPLE":
            repayment = balance if last else D(0)
            payment = repayment + interest
        elif kind == "RGM":
            repayment = balance if last else min(fixed_principal, balance)
            payment = repayment + interest
        else:
            raise ValueError(f"Unknown payment scenario: {kind}")
        balance = money(balance - repayment)
        rows.append({"payment": payment, "interest": interest, "principal": repayment, "balance": balance})
    if balance != 0 or sum(row["principal"] for row in rows) != principal:
        raise ValueError("Principal reconciliation failed.")
    if any(row["payment"] != row["interest"] + row["principal"] for row in rows):
        raise ValueError("Payment reconciliation failed.")
    return rows, annuity


def analyze(path: Path) -> dict:
    source = read_source(path)
    cells = source["График платежей"]
    helper = source["Расчет платежа"]
    def value(address: str) -> str:
        cached = cells[address]["value"]
        if cached is None:
            raise ValueError(f"Source value unavailable: {address}")
        return cached
    principal, loan_rate, basis = D(value("I11")), D(value("I12")), D(value("I20"))
    if value("I19") != "Факт / 365" or basis != 365:
        raise ValueError("This reproduction supports the supplied ACT/365 example only.")
    count = int(value("I16"))
    if count <= 0 or principal <= 0:
        raise ValueError("Positive principal and remaining payment count are required.")
    as_of, first, maturity = (excel_date(value(address)) for address in ("I10", "I15", "I14"))
    frequency = int(value("I13"))
    if frequency <= 0:
        raise ValueError("Positive monthly payment frequency is required.")
    dates = [min(maturity, add_months(first, index * frequency)) for index in range(count)]
    boundaries = [as_of, *dates]
    days = [(boundaries[index + 1] - boundaries[index]).days for index in range(count)]
    if any(length <= 0 for length in days) or dates[-1] != maturity:
        raise ValueError("Invalid schedule dates.")

    schedules = {}
    mismatches = []
    for kind in ("ANN", "SIMPLE", "RGM"):
        rows, annuity = build_schedule(principal, loan_rate, days, basis, kind)
        if kind == "ANN":
            for index, row in enumerate(rows):
                excel_row = 10 + index
                if excel_date(value(f"B{excel_row}")) != dates[index]:
                    mismatches.append(f"B{excel_row}")
                for column, field in (("C", "payment"), ("D", "interest"), ("E", "principal"), ("F", "balance")):
                    if D(value(f"{column}{excel_row}")) != row[field]:
                        mismatches.append(f"{column}{excel_row}")
            if annuity != D(value("I18")):
                mismatches.append("I18")
            if money(sum(row["payment"] for row in rows)) != money(D(value("B5"))):
                mismatches.append("B5")
            if money(sum(row["interest"] for row in rows)) != money(D(value("D5"))):
                mismatches.append("D5")
        valuations = {}
        for rate in (D("0.05"), D("0.075"), D("0.10")):
            factors = discount_factors(days, rate, basis)
            pv = sum(row["payment"] * factor for row, factor in zip(rows, factors))
            years = [D((payment_date - as_of).days) / basis for payment_date in dates]
            effective_pv = sum(row["payment"] / (1 + rate) ** elapsed for row, elapsed in zip(rows, years))
            valuations[str(rate)] = {
                "pv": pv, "pv_less_opening_balance": pv - principal,
                "effective_annual_pv": effective_pv,
            }
        schedules[kind] = {
            "regular_annuity": annuity,
            "payment_total": sum(row["payment"] for row in rows),
            "interest_total": sum(row["interest"] for row in rows),
            "principal_total": sum(row["principal"] for row in rows),
            "valuations": valuations,
            "rows": [
                {"number": index + 1, "date": dates[index].isoformat(), "days": days[index], **row}
                for index, row in enumerate(rows)
            ],
        }

    if mismatches:
        raise ValueError(f"ANN differs from source cached values: {mismatches[:10]}")
    source_factors = [D(helper[f"F{10 + index}"]["value"]) for index in range(count)]
    factors = discount_factors(days, loan_rate, basis)
    factor_error = max(abs(actual - expected) for actual, expected in zip(factors, source_factors))
    factor_sum_gap = sum(factors) - D(helper["F5"]["value"])
    if factor_error > D("1e-12") or abs(factor_sum_gap) > D("1e-9"):
        raise ValueError("Annuity discount factors differ from the source.")

    def pv(kind: str, rate: str) -> Decimal:
        return schedules[kind]["valuations"][rate]["pv"]

    type_at_5 = pv("SIMPLE", "0.05") - pv("ANN", "0.05")
    type_at_10 = pv("SIMPLE", "0.10") - pv("ANN", "0.10")
    return {
        "source": {
            "filename": path.name, "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "source_as_of_date": as_of.isoformat(), "first_payment": first.isoformat(),
            "last_payment": maturity.isoformat(), "principal": principal, "loan_rate": loan_rate,
            "day_count_basis": basis, "remaining_payments": count,
        },
        "verification": {
            "annuity_money_cells_compared": count * 4, "dates_compared": count,
            "money_mismatches": 0, "discount_factor_max_error": factor_error,
            "discount_factor_sum_gap": factor_sum_gap,
        },
        "working_assumptions": {
            "SIMPLE": "Interest paid each date; principal paid at maturity.",
            "RGM": "Rounded equal principal instalments; final principal adjusted.",
            "discounting": "Product of inverse simple ACT/365 period accumulation factors.",
            "scenario_discount_rates": ["0.05", "0.075", "0.10"],
            "npv_comparator": "PV less opening balance is hypothetical, not the bank NPV definition.",
        },
        "schedules": schedules,
        "two_factor_example": {
            "baseline": "ANN, discount 5%", "comparison": "SIMPLE, discount 10%",
            "type_effect_at_5": type_at_5, "type_effect_at_10": type_at_10,
            "interaction_difference": type_at_10 - type_at_5,
            "type_shapley": (type_at_5 + type_at_10) / 2,
            "discount_shapley": (
                pv("ANN", "0.10") - pv("ANN", "0.05")
                + pv("SIMPLE", "0.10") - pv("SIMPLE", "0.05")
            ) / 2,
            "total_change": pv("SIMPLE", "0.10") - pv("ANN", "0.05"),
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workbook", type=Path)
    parser.add_argument("--json", type=Path, help="Optional complete calculation including all payment rows.")
    args = parser.parse_args()
    if args.json:
        same_path = args.json.resolve() == args.workbook.resolve()
        same_file = args.json.exists() and args.workbook.exists() and args.json.samefile(args.workbook)
        if same_path or same_file:
            parser.error("The JSON output must differ from the source workbook.")
    result = analyze(args.workbook)
    if args.json:
        args.json.write_text(json.dumps(result, ensure_ascii=False, indent=2, default=str) + "\n")
    print(json.dumps({
        "source": result["source"], "verification": result["verification"],
        "schedules": {
            key: {field: value for field, value in schedule.items() if field != "rows"}
            for key, schedule in result["schedules"].items()
        },
        "two_factor_example": result["two_factor_example"],
    }, ensure_ascii=False, indent=2, default=str))


if __name__ == "__main__":
    main()
