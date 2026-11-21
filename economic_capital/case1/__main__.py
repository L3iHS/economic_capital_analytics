"""Generate a test portfolio and run it through the case 1 service."""
import argparse
from datetime import date
import io
import json
from pathlib import Path
import sys

from ..cashflows.rates import decimal_value
from .client import request_cashflows, schedules_from_response
from .comparison import compare_portfolio
from .synthetic import write_portfolio


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    generate = commands.add_parser("generate", help="Write a synthetic case 1 portfolio as CSV")
    generate.add_argument("--count", type=int, default=12)
    generate.add_argument("--seed", type=int, default=42)
    generate.add_argument("--report-date", type=date.fromisoformat, default=date(2026, 8, 31))
    generate.add_argument("--output", type=Path)
    calculate = commands.add_parser("calculate", help="Send portfolio CSV and save validated cash flows")
    calculate.add_argument("input", type=Path)
    calculate.add_argument("--calculator-url", default="http://127.0.0.1:8082")
    calculate.add_argument("--output", type=Path)
    compare = commands.add_parser("compare", help="Recalculate the same deals on two report dates")
    compare.add_argument("--before-date", type=date.fromisoformat, required=True)
    compare.add_argument("--after-date", type=date.fromisoformat, required=True)
    compare.add_argument("--count", type=int, default=12)
    compare.add_argument("--seed", type=int, default=42)
    compare.add_argument("--discount-rate", default="0.10", help="Flat annual rate as a fraction")
    compare.add_argument("--calculator-url", default="http://127.0.0.1:8082")
    compare.add_argument("--output-dir", type=Path)
    args = parser.parse_args(argv)

    try:
        if args.command == "compare":
            before, after, report = compare_portfolio(
                before_date=args.before_date, after_date=args.after_date, count=args.count, seed=args.seed,
                discount_rate=decimal_value(args.discount_rate, "discount rate"), calculator_url=args.calculator_url,
            )
            text = json.dumps(report, indent=2) + "\n"
            if args.output_dir:
                args.output_dir.mkdir(parents=True, exist_ok=True)
                for suffix, snapshot in (("before", before), ("after", after)):
                    (args.output_dir / f"portfolio-{suffix}.csv").write_text(snapshot.portfolio_csv, encoding="utf-8")
                    (args.output_dir / f"cashflows-{suffix}.json").write_text(
                        json.dumps(snapshot.response, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
                        encoding="utf-8",
                    )
                (args.output_dir / "comparison.json").write_text(text, encoding="utf-8")
        elif args.command == "generate":
            output = io.StringIO(newline="")
            write_portfolio(output, count=args.count, seed=args.seed, report_date=args.report_date)
            text = output.getvalue()
        else:
            if args.output and (args.output.resolve() == args.input.resolve()
                                or (args.output.exists() and args.input.samefile(args.output))):
                raise ValueError("Output must not overwrite the input CSV")
            portfolio = args.input.read_text(encoding="utf-8")
            payload = request_cashflows(portfolio, args.calculator_url)
            schedules_from_response(portfolio, payload)
            text = json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False) + "\n"

        if args.command != "compare" and args.output:
            args.output.write_text(text, encoding="utf-8")
        else:
            sys.stdout.write(text)
        return 0
    except (OSError, ValueError, KeyError, TypeError, OverflowError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
