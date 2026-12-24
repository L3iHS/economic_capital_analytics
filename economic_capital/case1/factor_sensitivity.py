"""Evaluate the dNPV sensitivity of a fixed-rate RUB portfolio to two contract factors."""
import argparse
import csv
from datetime import date
from decimal import Decimal, ROUND_HALF_UP, localcontext
from http.client import HTTPException
import io
import json
from math import isfinite
from pathlib import Path
import re
import sys
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from ..cashflows.rates import decimal_value
from .uploaded import MAX_PORTFOLIO_BYTES, validate_portfolio_csv


_CENT = Decimal("0.01")
_MONEY = re.compile(r"-?[0-9]+\.[0-9]{2}\Z")
_MAX_DEALS = 500
_EXPERIMENTS = ("baseline", "balance_only", "rate_only", "both")
_UNSUPPORTED = frozenset(("cap_limit_interest_rate", "floor_limit_interest_rate",
                          "interest_payment", "principal_payment", "behavior_model_cd"))


def analyse(portfolio_csv: str, report_date: date, *, api_url: str, valuation: str = "team2",
            balance_change_pct: Decimal = Decimal(10), rate_change_bps: int = 100,
            timeout: float = 600) -> dict:
    """Revalue four portfolios on the same date and decompose each stress dNPV change."""
    if valuation not in ("reference", "team2"):
        raise ValueError("valuation должен быть team2 или reference.")
    if not isfinite(timeout) or timeout <= 0:
        raise ValueError("Тайм-аут должен быть положительным конечным числом секунд.")
    url = urlsplit(api_url)
    if (url.scheme not in ("http", "https") or not url.hostname or url.query or url.fragment
            or url.username is not None or url.password is not None):
        raise ValueError("Укажите базовый HTTP(S) URL API без учётных данных, запроса и фрагмента.")
    endpoint = api_url.rstrip("/") + "/api/case1/valuation"

    ids = validate_portfolio_csv(portfolio_csv, report_date, max_deals=_MAX_DEALS)
    balance_change_pct = decimal_value(balance_change_pct, "Изменение остатка в процентах")
    if balance_change_pct <= -100:
        raise ValueError("Изменение остатка должно превышать -100%, чтобы сохранить его знак.")
    if type(rate_change_bps) is not int:
        raise ValueError("Изменение ставки задаётся целым числом базисных пунктов.")

    with localcontext() as context:
        context.prec = 50
        scale = 1 + balance_change_pct / 100
        rate_change = Decimal(rate_change_bps).scaleb(-4)
        portfolios = _counterfactuals(portfolio_csv, scale, rate_change)
        for name in _EXPERIMENTS[1:]:
            try:
                validate_portfolio_csv(portfolios[name], report_date, max_deals=_MAX_DEALS)
            except ValueError as error:
                raise ValueError(f"Эксперимент {name}: {error}") from error

        responses = {}
        baseline = None
        for name in _EXPERIMENTS:
            request = {"report_date": report_date.isoformat(), "portfolio_csv": portfolios[name], "valuation": valuation}
            if baseline is not None and valuation == "team2":
                request["scenario_version"] = baseline["curve_source"]["scenario_version"]
            try:
                response = _request_valuation(endpoint, request, timeout=timeout)
                scenarios = _validate_response(response, request["report_date"], ids, valuation)
                if baseline is None:
                    baseline = response
                elif any(response[key] != baseline[key] for key in ("curve_source", "baseline_scenario", "scenario_labels")):
                    raise ValueError("Источник, снимок кривых или состав сценариев изменились. Повторите все четыре оценки.")
                responses[name] = scenarios
            except ValueError as error:
                raise ValueError(f"Эксперимент {name}: {error}") from error

        return {
            "report_date": report_date.isoformat(), "currency": "RUB", "deal_count": len(ids),
            "curve_source": baseline["curve_source"], "baseline_scenario": baseline["baseline_scenario"],
            "shocks": {"balance_change_pct": str(balance_change_pct), "rate_change_bps": rate_change_bps},
            "scenarios": {
                scenario: {"label": label, **_effects({name: values[scenario] for name, values in responses.items()})}
                for scenario, label in baseline["scenario_labels"].items() if scenario != baseline["baseline_scenario"]
            },
        }


def _counterfactuals(portfolio_csv: str, scale: Decimal, rate_change: Decimal) -> dict[str, str]:
    reader = csv.DictReader(io.StringIO(portfolio_csv, newline=""), delimiter=";")
    streams = {name: io.StringIO(newline="") for name in _EXPERIMENTS[1:]}
    writers = {name: csv.DictWriter(stream, reader.fieldnames, delimiter=";", lineterminator="\n")
               for name, stream in streams.items()}
    for writer in writers.values():
        writer.writeheader()

    for row in reader:
        deal_id = row["deal_id"]
        unsupported = sorted(key for key, value in row.items() if value.strip() and (key in _UNSUPPORTED or key.startswith("sub_")))
        if row.get("accrued_interest") and Decimal(row["accrued_interest"]):
            unsupported.append("accrued_interest")
        if unsupported:
            raise ValueError(f"Сделка {deal_id}: эксперимент не определён для полей {', '.join(unsupported)}.")

        amount = Decimal(row["current_principal_amt"])
        changed_amount = (amount * scale).quantize(_CENT, rounding=ROUND_HALF_UP)
        balance = {"current_principal_amt": format(changed_amount, "f")}
        if row["deal_dttm"] == row["report_dttm"] and "start_principal_amt" in row:
            if row["start_principal_amt"] and Decimal(row["start_principal_amt"]) != amount:
                raise ValueError(f"Сделка {deal_id}: на дату выдачи начальная сумма и текущий остаток должны совпадать.")
            balance["start_principal_amt"] = balance["current_principal_amt"]
        rate = {"interest_rate": format(Decimal(row["interest_rate"]) + rate_change, "f")}
        writers["balance_only"].writerow({**row, **balance})
        writers["rate_only"].writerow({**row, **rate})
        writers["both"].writerow({**row, **balance, **rate})

    return {"baseline": portfolio_csv, **{name: stream.getvalue() for name, stream in streams.items()}}


def _request_valuation(endpoint: str, payload: dict, *, timeout: float) -> dict:
    request = Request(endpoint, data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                      headers={"Content-Type": "application/json", "Accept": "application/json"})
    try:
        with urlopen(request, timeout=timeout) as response:
            result = json.load(response)
    except HTTPError as error:
        with error:
            body = error.read(4096).decode("utf-8", errors="replace")
        try:
            detail = json.loads(body)["detail"]
            message = detail["message"] if isinstance(detail, dict) else error.reason
        except (ValueError, TypeError, KeyError):
            message = error.reason
        raise ValueError(f"API оценки вернул HTTP {error.code}: {message}") from error
    except (OSError, HTTPException) as error:
        raise ValueError(f"Ответ API оценки недоступен: {error}") from error
    except ValueError as error:
        raise ValueError("API оценки вернул некорректный JSON.") from error
    if not isinstance(result, dict):
        raise ValueError("API оценки должен вернуть JSON-объект.")
    return result


def _validate_response(response: dict, report: str, ids: set[str], valuation: str) -> dict[str, Decimal]:
    try:
        source = response["curve_source"]
        basis = response["baseline_scenario"]
        labels = response["scenario_labels"]
        scenarios = response["portfolio"]["scenarios"]
        rows = response["deals"]
        if (response["report_date"] != report or response["currency"] != "RUB" or source["mode"] != valuation
                or type(response["deal_count"]) is not int or response["deal_count"] != len(ids)
                or not isinstance(rows, list) or len(rows) != len(ids) or {row["deal_id"] for row in rows} != ids):
            raise ValueError("API вернул другой срез, валюту, источник кривых или состав портфеля.")
        if (valuation == "team2" and (source["curve_date"] != report or not source["quote_time"]
                                       or source["discounting_method"] not in ("exact", "linear_df")
                                       or not isinstance(source["scenario_version"], str) or not source["scenario_version"])):
            raise ValueError("API не идентифицировал рыночный снимок и версию стрессовых кривых.")
        if (valuation == "reference" and (not source["file"] or not source["reference_date"]
                                           or source["discounting_method"] != "bucket")):
            raise ValueError("API не идентифицировал контрольный источник кривых.")
        if basis not in labels or len(labels) < 2 or scenarios.keys() != labels.keys():
            raise ValueError("API не вернул полный набор значений по базовой и стрессовым кривым.")
        if any(not isinstance(label, str) or not label for label in labels.values()):
            raise ValueError("API не вернул названия кривых.")
        base_npv = _money(scenarios[basis]["npv"])
        changes = {key: _money(value["dnpv"]) for key, value in scenarios.items()}
        if any(changes[key] != _money(value["npv"]) - base_npv for key, value in scenarios.items()):
            raise ValueError("Ответ API нарушает равенство dNPV = NPV сценария − NPV базы.")
        return changes
    except (AttributeError, KeyError, TypeError) as error:
        raise ValueError("Ответ API оценки не соответствует контракту.") from error


def _money(value: str) -> Decimal:
    if not isinstance(value, str) or not _MONEY.fullmatch(value):
        raise ValueError("API должен вернуть денежные суммы десятичными строками с точностью до копейки.")
    return Decimal(value)


def _effects(values: dict[str, Decimal]) -> dict:
    start = values["baseline"]
    balance = values["balance_only"] - start
    rate = values["rate_only"] - start
    joint = values["both"] - start
    interaction = joint - balance - rate
    balance_shapley = balance + interaction / 2
    rate_shapley = rate + interaction / 2
    balance_rounded = balance_shapley.quantize(_CENT, rounding=ROUND_HALF_UP)
    return {
        "dnpv": {key: _format(value) for key, value in values.items()},
        "effects": {"balance": _format(balance), "rate": _format(rate),
                    "interaction": _format(interaction), "joint": _format(joint)},
        "shapley_exact": {"balance": _format(balance_shapley, 3), "rate": _format(rate_shapley, 3)},
        "shapley_rounded": {"balance": _format(balance_rounded), "rate": _format(joint - balance_rounded)},
    }


def _format(value: Decimal, digits: int = 2) -> str:
    return format(value or Decimal(0), f".{digits}f")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, help="Portfolio CSV accepted by /api/case1/valuation")
    parser.add_argument("--report-date", type=date.fromisoformat, required=True)
    parser.add_argument("--api-url", default="http://127.0.0.1:8080", help="Dashboard API base URL")
    parser.add_argument("--valuation", choices=("team2", "reference"), default="team2")
    parser.add_argument("--balance-change-pct", default="10", help="Relative change of signed balances, in percent")
    parser.add_argument("--rate-change-bps", type=int, default=100, help="Change in contract rates, in basis points")
    parser.add_argument("--timeout", type=float, default=600, help="Timeout per valuation request, in seconds")
    parser.add_argument("--output", type=Path, help="Write JSON to this path instead of standard output")
    args = parser.parse_args(argv)
    try:
        if args.output is not None and (args.output.resolve() == args.input.resolve()
                                       or (args.output.exists() and args.input.samefile(args.output))):
            raise ValueError("JSON нельзя сохранять поверх входного CSV.")
        with args.input.open(encoding="utf-8", newline="") as source:
            portfolio = source.read(MAX_PORTFOLIO_BYTES + 1)
        result = analyse(portfolio, args.report_date, api_url=args.api_url, valuation=args.valuation,
                         balance_change_pct=decimal_value(args.balance_change_pct, "Изменение остатка в процентах"),
                         rate_change_bps=args.rate_change_bps, timeout=args.timeout)
        text = json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
        if args.output is None:
            sys.stdout.write(text)
        else:
            args.output.write_text(text, encoding="utf-8")
    except (ArithmeticError, OSError, ValueError) as error:
        print(f"Ошибка: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
