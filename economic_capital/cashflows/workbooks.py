"""Read organiser workbooks without changing or recalculating them."""
from datetime import date, datetime
from decimal import Decimal as D, localcontext
from pathlib import Path

from .models import CalculationOptions
from .records import as_date, calculate_record
from .rates import RateCurve, RatePoint, decimal_value


def _open(path, *, data_only=True):
    try:
        from openpyxl import load_workbook
    except ImportError as error:
        raise ValueError("Excel input requires installation with the [excel] extra") from error
    return load_workbook(Path(path), read_only=True, data_only=data_only)


def _records(sheet):
    rows = sheet.iter_rows(values_only=True)
    headers = next(rows)
    for row in rows:
        record = {k: v for k, v in zip(headers, row) if k and v is not None}
        if record.get("report_dttm") == "Дата, на которую выполняется расчет" and record.get("deal_id") == "Номер сделки":
            continue
        if any(record.get(k) is not None for k in ("deal_id", "discriminator", "current_principal_amt")):
            yield record


def read_workbook(path, sheet="Тестовые сделки"):
    workbook = _open(path)
    try:
        if sheet not in workbook.sheetnames:
            raise ValueError(f"Missing worksheet: {sheet}")
        records = list(_records(workbook[sheet]))
        indices = {}
        if "КС ЦБ" in workbook.sheetnames:
            points = []
            for row in workbook["КС ЦБ"].iter_rows(values_only=True):
                if isinstance(row[0], (date, datetime)) and row[1] is not None:
                    points.append(RatePoint(as_date(row[0]), decimal_value(row[1], "key rate")))
            if points:
                indices["CBKEY1M"] = RateCurve(tuple(points))
        return records, indices
    finally:
        workbook.close()


def read_reference(path):
    workbook = _open(path)
    try:
        sheet = workbook["1 сделка"]
        headers = next(workbook["Тестовые сделки"].iter_rows(values_only=True))
        row = next(sheet.iter_rows(min_row=3, max_row=3, values_only=True))
        record = {k: v for k, v in zip(headers, row) if k and v is not None}
        factors = {sheet.cell(5, c).value: {
            "base": str(sheet.cell(9, c).value),
            "stress": str(sheet.cell(11, c).value)}
            for c in range(2, 22) if sheet.cell(5, c).value}
        payments = []
        for row in sheet.iter_rows(min_row=19, max_row=352, values_only=True):
            payments.append({
                "date": as_date(row[1]).isoformat(), "principal": str(row[3]),
                "balance": str(row[4]), "interest": str(row[5]),
                "cashflow": str(row[6]), "bucket": row[8],
            })
        return dict(record=record, payments=payments, discount_factors=factors,
                    options=dict(day_count_override="ACT/365", settle_maturity=False),
                    base_pv=str(sheet["K353"].value), stress_pv=str(sheet["M353"].value),
                    dnpv=str(sheet["N353"].value))
    finally:
        workbook.close()


def compare_reference(result, reference, tolerance=D("0.01")):
    errors = []
    rows = reference["payments"]
    if len(result.rows) != len(rows):
        errors.append(f"Payment count: {len(result.rows)} versus {len(rows)}")
    maximum = D(0)
    base, stress = D(0), D(0)
    with localcontext() as context:
        context.prec = 50
        for index, (actual, expected) in enumerate(zip(result.rows, rows), 1):
            if actual.date.isoformat() != expected["date"]:
                errors.append(f"Row {index}: payment date differs")
            for name in ("principal", "interest", "balance", "cashflow"):
                delta = abs(getattr(actual, name) - D(expected[name]))
                maximum = max(maximum, delta)
                if delta > tolerance:
                    errors.append(f"Row {index}: {name} differs by {delta}")
            # Use the bucket assignment supplied in the worked example.
            factors = reference["discount_factors"][expected["bucket"]]
            base += actual.cashflow * D(factors["base"])
            stress += actual.cashflow * D(factors["stress"])
        for name, actual in (("base_pv", base), ("stress_pv", stress), ("dnpv", stress - base)):
            if abs(actual - D(reference[name])) > tolerance:
                errors.append(f"{name} differs")
        return dict(matches=not errors, payment_rows=len(result.rows),
                    compared_money_cells=min(len(rows), len(result.rows)) * 4,
                    max_money_difference=str(maximum), base_pv=str(base),
                    stress_pv=str(stress), dnpv=str(stress - base),
                    ending_balance=str(result.ending_balance), errors=errors)


def audit_reference(path):
    reference = read_reference(path)
    result = calculate_record(reference["record"], options=CalculationOptions(**reference["options"]))
    report = compare_reference(result, reference)
    workbook = _open(path, data_only=False)
    try:
        sheet = workbook["1 сделка"]
        report["observations"] = {
            "day_count_field": sheet["P3"].value,
            "first_interest_formula": sheet["F19"].value,
            "reference_options": reference["options"],
            "positive_final_principal": result.ending_balance > 0,
            "portfolio_ref_errors": [
                cell.coordinate for row in workbook["Портфель 5 сделок"].iter_rows()
                for cell in row if cell.data_type == "f" and "#REF!" in cell.value
            ],
        }
        return report
    finally:
        workbook.close()
