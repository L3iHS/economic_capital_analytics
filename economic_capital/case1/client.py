"""Send portfolio CSV to case 1 and validate returned payments and valuations."""
import csv
from datetime import date, datetime
from decimal import Decimal
import io
from itertools import chain
import json
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen
from uuid import uuid4

from ..cashflows.models import Payment, ScheduleResult
from ..cashflows.rates import decimal_value
from ..valuation.market_curves import SCENARIOS
from .synthetic import INPUT_DATE_FORMAT


_PAYMENT_TYPES = frozenset(("principal_payment", "interest_payment", "close_payment", "prepayment",
                            "sub_interest_payment"))
_NON_PAYMENT_TYPES = frozenset(("repricing", "sub_repricing", "time_bucket_end"))
_CASHFLOW_BATCH_LIMIT = 100


def request_cashflows(portfolio_csv: str, base_url: str, *, timeout: float = 120,
                      market: tuple[date, str] | None = None, revision=None) -> dict:
    url = urlsplit(base_url)
    if url.scheme not in ("http", "https") or not url.hostname or url.query or url.fragment:
        raise ValueError("Expected an HTTP(S) base URL for the case 1 calculator")
    endpoint = base_url.rstrip("/") + "/calculate"
    batches = _cashflow_batches(portfolio_csv)
    first = next(batches)
    if first == portfolio_csv:
        return _request_batch(first, endpoint, timeout, market, revision)

    flows = []
    count = 0
    npv = {}
    for batch in chain((first,), batches):
        deals = _portfolio_deals(batch)
        result = _request_batch(batch, endpoint, timeout, market, revision)
        flows.extend(_validated_cashflows(deals, result))
        if market is not None:
            npv.update(result["npv"])
        count += len(deals)
    return _cashflow_payload(count, flows) | (_market_values(market, npv) if market is not None else {})


def _cashflow_batches(portfolio_csv: str):
    reader = csv.reader(io.StringIO(portfolio_csv, newline=""), delimiter=";")
    header = next(reader, [])
    rows = [row for row in reader if row]
    if len(rows) <= _CASHFLOW_BATCH_LIMIT:
        yield portfolio_csv
        return
    for offset in range(0, len(rows), _CASHFLOW_BATCH_LIMIT):
        batch = io.StringIO(newline="")
        writer = csv.writer(batch, delimiter=";", lineterminator="\r\n")
        writer.writerow(header)
        writer.writerows(rows[offset:offset + _CASHFLOW_BATCH_LIMIT])
        yield batch.getvalue()


def _request_batch(portfolio_csv: str, endpoint: str, timeout: float, market: tuple[date, str] | None, revision=None) -> dict:
    boundary = uuid4().hex
    header = (
        f"--{boundary}\r\n"
        'Content-Disposition: form-data; name="file"; filename="portfolio.csv"\r\n'
        "Content-Type: text/csv; charset=utf-8\r\n\r\n"
    )
    fields = {"include_cashflow": "true"}
    if market:
        fields["scenario_version"] = market[1]
    if revision is not None:
        fields["custom_curve"] = json.dumps(revision.wire(), separators=(",", ":"))
    parts = "".join(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'
                    for name, value in fields.items())
    body = f"{header}{portfolio_csv}\r\n{parts}--{boundary}--\r\n".encode("utf-8")
    request = Request(
        endpoint, data=body,
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}",
                 "Accept": "application/json"},
    )
    try:
        with urlopen(request, timeout=timeout) as response:
            payload = json.load(response, parse_float=str if market is not None else None)
            if not isinstance(payload, dict):
                raise ValueError("Calculator response must be a JSON object")
            if market is None and "status" in payload:
                return payload
            return _normalize_details(_portfolio_deals(portfolio_csv), payload, market, revision)
    except HTTPError as error:
        with error:
            detail = error.read(4096).decode("utf-8", errors="replace").strip()
        raise ValueError(f"Calculator HTTP {error.code}: {detail or error.reason}") from error


def _portfolio_deals(portfolio_csv: str) -> dict[int, dict]:
    reader = csv.DictReader(io.StringIO(portfolio_csv, newline=""), delimiter=";")
    deals = {}
    for row in reader:
        deal_id = int(row["deal_id"])
        if deal_id in deals:
            raise ValueError(f"Duplicate deal ID in portfolio: {deal_id}")
        deals[deal_id] = row
    if not deals:
        raise ValueError("Portfolio CSV has no deals")
    return deals


def _cashflow_payload(count: int, flows: list) -> dict:
    return {"status": "success", "deals_loaded": count, "cashflows_generated": len(flows),
            "errors": 0, "row_errors": 0, "cashflows": flows}


def _market_values(market: tuple[date, str], npv: dict[str, dict[str, str]]) -> dict:
    report, version = market
    return {"curve_date": report.isoformat(), "scenario_version": version, "npv": npv}


def _deal_npv(deal_id: int, result: dict, revision=None) -> dict[str, str]:
    npv, dnpv = result.get("npv"), result.get("dnpv")
    names = {name: info[0] for name, info in SCENARIOS.items()}
    if revision is not None:
        names[revision.key] = revision.key
    if (not isinstance(npv, dict) or npv.keys() != names.keys()
            or not isinstance(dnpv, dict) or dnpv.keys() != names.keys() - {"Baseline"}):
        raise ValueError(f"Команда 1 вернула неполные NPV/dNPV для сделки {deal_id}.")
    values = {scenario: decimal_value(value, "NPV") for scenario, value in npv.items()}
    if any(decimal_value(change, "dNPV") != values[scenario] - values["Baseline"]
           for scenario, change in dnpv.items()):
        raise ValueError(f"NPV и dNPV команды 1 не сходятся для сделки {deal_id}.")
    return {names[scenario]: str(value) for scenario, value in values.items()}


def _normalize_details(deals: dict[int, dict], payload: dict, market: tuple[date, str] | None, revision=None) -> dict:
    errors = payload.get("errors", [])
    error_count = payload.get("deals_errors", 0)
    if not isinstance(errors, list) or type(error_count) is not int or error_count < 0:
        raise ValueError("Calculator returned invalid deal errors")
    if errors or error_count:
        detail = errors[0] if errors else "no details"
        if revision is not None and "outside custom curve horizon" in str(detail):
            raise ValueError("Срок платежа выходит за границы сценария. Увеличьте последний интервал кривой.")
        raise ValueError(f"Calculator skipped deals or rows: {detail}")
    results = payload.get("results")
    count = payload.get("deals_loaded", len(deals))
    if not isinstance(results, list) or type(count) is not int or count != len(deals):
        raise ValueError("Calculator batch counts do not match the portfolio or response")
    if market is not None:
        report, version = market
        if payload.get("curve_date") != report.isoformat() or payload.get("scenario_version") != version:
            raise ValueError(f"Команда 1 не подтвердила кривые на {report} с версией стрессов {version}.")

    seen = set()
    flows = []
    npv = {}
    for result in results:
        if not isinstance(result, dict):
            raise ValueError("Calculator returned an invalid deal result")
        deal_id = result.get("deal_id")
        if type(deal_id) is not int or deal_id not in deals or deal_id in seen:
            raise ValueError(f"Unexpected or duplicate deal ID in response: {deal_id}")
        seen.add(deal_id)
        if market is not None:
            npv[str(deal_id)] = _deal_npv(deal_id, result, revision)
        deal_flows = result.get("cashflow")
        if not isinstance(deal_flows, list) or not deal_flows:
            raise ValueError(f"Calculator did not return cash flows for deal {deal_id}")
        for flow in deal_flows:
            if not isinstance(flow, dict) or flow.get("deal_id") != deal_id:
                raise ValueError(f"Calculator returned mismatched cash flows for deal {deal_id}")
            if flow.get("scenario") != "Baseline":
                raise ValueError(f"Calculator returned scenario-dependent cash flows for deal {deal_id}")
        flows.extend(deal_flows)
    if seen != deals.keys():
        raise ValueError("Calculator batch counts do not match the portfolio or response")
    return _cashflow_payload(len(seen), flows) | (_market_values(market, npv) if market is not None else {})


def _validated_cashflows(deals: dict[int, dict], payload: dict) -> list:
    if payload.get("status") != "success":
        raise ValueError("Calculator did not return a successful batch")
    for key in ("errors", "row_errors", "deals_loaded", "cashflows_generated"):
        if type(payload.get(key)) is not int or payload[key] < 0:
            raise ValueError(f"Calculator returned an invalid count: {key}")
    if payload["errors"] or payload["row_errors"]:
        detail = payload.get("first_deal_error") or payload.get("first_row_error")
        raise ValueError(
            f"Calculator skipped deals or rows ({payload['errors']} deal errors, "
            f"{payload['row_errors']} row errors): {detail or 'no details'}"
        )
    flows = payload["cashflows"]
    if (payload["deals_loaded"] != len(deals) or not isinstance(flows, list)
            or payload["cashflows_generated"] != len(flows)):
        raise ValueError("Calculator batch counts do not match the portfolio or response")
    return flows


def schedules_from_response(
    portfolio_csv: str, payload: dict,
) -> list[tuple[date, ScheduleResult]]:
    """Validate batch completeness and keep the report date alongside each schedule.

    Ordinary and subsidy interest both contribute to PV. The upstream response
    retains the separate legs and event types for later analysis.
    """
    deals = _portfolio_deals(portfolio_csv)
    flows = _validated_cashflows(deals, payload)

    grouped = {deal_id: [] for deal_id in deals}
    for flow in flows:
        deal_id = flow["deal_id"]
        if type(deal_id) is not int or deal_id not in grouped:
            raise ValueError(f"Unexpected deal ID in response: {deal_id}")
        grouped[deal_id].append(flow)

    schedules = []
    for deal_id, row in deals.items():
        report = datetime.strptime(row["report_dttm"], INPUT_DATE_FORMAT).date()
        maturity = datetime.strptime(row["maturity_dttm"], INPUT_DATE_FORMAT).date()
        currency = row["currency_id"]
        opening = decimal_value(row["current_principal_amt"], "current_principal_amt")
        payments = []
        for flow in grouped[deal_id]:
            payment_date = _response_date(flow["payment_dttm"])
            if (_response_date(flow["report_dttm"]) != report or flow["currency_cd"] != currency
                    or flow["discriminator"] != row["discriminator"]):
                raise ValueError(f"Calculator returned mismatched deal metadata for {deal_id}")
            principal = decimal_value(flow["principal_amt"], "principal_amt")
            interest = decimal_value(flow["interest_amt"], "interest_amt")
            subsidy = decimal_value(flow["sub_interest_amt"], "sub_interest_amt")
            event = flow["payment_type"]
            if event in _NON_PAYMENT_TYPES:
                if principal or interest or subsidy:
                    raise ValueError(f"Non-payment event has a cash amount for deal {deal_id}")
                continue
            if event not in _PAYMENT_TYPES:
                raise ValueError(f"Calculator returned an unknown payment type for deal {deal_id}")
            if not report < payment_date <= maturity:
                raise ValueError(f"Payment date {payment_date} falls outside deal {deal_id}")
            balance = decimal_value(flow["remaining_balance"], "remaining_balance")
            payments.append(Payment(payment_date, principal, interest + subsidy, balance))
        payments.sort(key=lambda payment: payment.date)
        result = ScheduleResult(str(deal_id), opening, tuple(payments), currency=currency)
        if not payments or abs(result.principal_total - opening) > Decimal("0.01"):
            raise ValueError(f"Calculator returned an incomplete principal schedule for deal {deal_id}")
        schedules.append((report, result))
    return schedules


def _response_date(value: str) -> date:
    # Python 3.11 accepts the Go RFC3339 UTC suffix directly.
    return datetime.fromisoformat(value).date()
