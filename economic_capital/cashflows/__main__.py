"""Command-line JSON/CSV calculation and reference-workbook audit."""
import argparse
import csv
from dataclasses import asdict
from datetime import date
from decimal import Decimal
import io
import json
from pathlib import Path
import sys

from .models import CalculationOptions
from .rates import RateCurve, RatePoint
from .records import as_date, calculate_record
from .workbooks import audit_reference, read_workbook


def load_input(path, sheet):
    if path.suffix.lower() == ".xlsx":
        return read_workbook(path, sheet)
    payload = json.loads(path.read_text(encoding="utf-8"))
    indices = {}
    if isinstance(payload, dict) and "deals" in payload:
        for name, points in payload.get("index_curves", {}).items():
            indices[name] = RateCurve(tuple(RatePoint(as_date(p["date"]), p["rate"]) for p in points))
        records = payload["deals"]
    else:
        records = payload if isinstance(payload, list) else [payload]
    if not isinstance(records, list) or not records:
        raise ValueError("Expected a nonempty list of deals")
    return records, indices


def serialise(value):
    if isinstance(value, (date, Decimal)):
        return str(value)
    raise TypeError(f"Cannot serialise {type(value).__name__}")


def output_text(data, format):
    if format == "json":
        return json.dumps(data, ensure_ascii=False, indent=2, default=serialise) + "\n"
    stream = io.StringIO(newline="")
    writer = csv.DictWriter(stream, fieldnames=[
        "deal_id", "currency", "date", "principal", "interest", "cashflow", "balance"])
    writer.writeheader()
    for result in data["results"]:
        for payment in result["payments"]:
            writer.writerow(dict(deal_id=result["deal_id"], currency=result["currency"], **payment))
    return stream.getvalue()


def main(argv=None):
    parser = argparse.ArgumentParser(description="Contractual ANN/RGM/SIMPLE cash-flow calculator")
    commands = parser.add_subparsers(dest="command", required=True)
    calc = commands.add_parser("calculate", help="Calculate one or more deals from JSON or XLSX")
    calc.add_argument("input", type=Path)
    calc.add_argument("--sheet", default="Тестовые сделки")
    calc.add_argument("--output", type=Path)
    calc.add_argument("--format", choices=("json", "csv"), default="json")
    calc.add_argument("--cash-rounding", action="store_true")
    calc.add_argument("--day-count")
    calc.add_argument("--keep-final-balance", action="store_true")
    calc.add_argument("--contract-only", action="store_true", help="Explicitly exclude an unspecified sub_* leg")
    calc.add_argument("--floating-rate-mode", choices=("spread_plus_index", "current_coupon"))
    audit = commands.add_parser("audit-reference", help="Compare all saved rows of the worked ANN example")
    audit.add_argument("input", type=Path)
    audit.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.output and (args.output.resolve() == args.input.resolve()
                            or (args.output.exists() and args.input.samefile(args.output))):
            raise ValueError("Output must not overwrite the input")
        if args.command == "audit-reference":
            data = audit_reference(args.input)
            text = output_text(data, "json")
            status = 0 if data["matches"] else 1
        else:
            records, indices = load_input(args.input, args.sheet)
            if not records:
                raise ValueError("No deals found")
            options = CalculationOptions(
                settle_maturity=not args.keep_final_balance, round_cash=args.cash_rounding,
                day_count_override=args.day_count, contract_only=args.contract_only,
                floating_rate_mode=args.floating_rate_mode)
            results, errors = [], []
            for record in records:
                try:
                    result = calculate_record(record, index_curves=indices, options=options)
                    results.append(result.to_dict())
                except ValueError as error:
                    identity = str(record.get("deal_id", "")) if isinstance(record, dict) else ""
                    errors.append(dict(deal_id=identity, error=str(error)))
            data = dict(options=asdict(options), results=results, errors=errors)
            text = output_text(data, args.format)
            status = 2 if errors else 0
            if args.format == "csv":
                print(json.dumps(dict(options=data["options"], errors=errors,
                                      warnings={r["deal_id"]: r["warnings"] for r in results}),
                                 ensure_ascii=False), file=sys.stderr)
        if args.output:
            args.output.write_text(text, encoding="utf-8")
        else:
            sys.stdout.write(text)
        return status
    except (OSError, ValueError, KeyError, TypeError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
