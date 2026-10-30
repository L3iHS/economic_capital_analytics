"""Command-line one-factor sensitivity of the worked deal."""
import argparse
import json
from pathlib import Path
import sys

from ..cashflows.records import as_date
from ..cashflows.workbooks import read_reference, read_workbook
from .sensitivity import analyse


def load_reference(path: Path, key_rate):
    if path.suffix.lower() == ".xlsx":
        reference = read_reference(path)
        if key_rate is None:
            _, indices = read_workbook(path)
            curve = indices.get("CBKEY1M")
            if curve is not None:
                key_rate = curve.at(as_date(reference["record"]["report_dttm"]))
        return reference, key_rate
    return json.loads(path.read_text(encoding="utf-8")), key_rate


def main(argv=None):
    parser = argparse.ArgumentParser(description="One-factor-at-a-time PV sensitivity of the worked deal")
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("sensitivity", help="Change one input at a time and value it on several curves")
    run.add_argument("input", type=Path, help="Organiser workbook (.xlsx) or a saved reference JSON")
    run.add_argument("--key-rate", help="Flat curve rate as a fraction; read from «КС ЦБ» by default")
    run.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    try:
        reference, key_rate = load_reference(args.input, args.key_rate)
        data = analyse(reference, key_rate=key_rate, source=args.input.name)
        text = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
        if args.output:
            args.output.write_text(text, encoding="utf-8")
        else:
            sys.stdout.write(text)
        return 0 if all(check["status"] == "passed" for check in data["checks"]) else 1
    except (OSError, ValueError, KeyError, TypeError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
