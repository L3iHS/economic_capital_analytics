"""Send portfolio CSV to case 1 and adapt returned payments for valuation."""
import csv
from datetime import date, datetime
from decimal import Decimal
import io
import json
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen
from uuid import uuid4

from ..cashflows.models import Payment, ScheduleResult
from ..cashflows.rates import decimal_value
from .synthetic import INPUT_DATE_FORMAT


_PAYMENT_TYPES = frozenset(("principal_payment", "interest_payment", "close_payment", "prepayment",
                            "sub_interest_payment"))
_NON_PAYMENT_TYPES = frozenset(("repricing", "sub_repricing", "time_bucket_end"))


def request_cashflows(portfolio_csv: str, base_url: str, *, timeout: float = 120) -> dict:
    url = urlsplit(base_url)
    if url.scheme not in ("http", "https") or not url.hostname or url.query or url.fragment:
        raise ValueError("Expected an HTTP(S) base URL for the case 1 calculator")
    boundary = uuid4().hex
    header = (
        f"--{boundary}\r\n"
        'Content-Disposition: form-data; name="file"; filename="portfolio.csv"\r\n'
        "Content-Type: text/csv; charset=utf-8\r\n\r\n"
    )
    body = f"{header}{portfolio_csv}\r\n--{boundary}--\r\n".encode("utf-8")
    request = Request(
        base_url.rstrip("/") + "/calculate", data=body,
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}",
                 "Accept": "application/json"},
    )
    try:
        with urlopen(request, timeout=timeout) as response:
            payload = json.load(response)
            if not isinstance(payload, dict):
                raise ValueError("Calculator response must be a JSON object")
            return payload
    except HTTPError as error:
        with error:
            detail = error.read(4096).decode("utf-8", errors="replace").strip()
        raise ValueError(f"Calculator HTTP {error.code}: {detail or error.reason}") from error


def schedules_from_response(
    portfolio_csv: str, payload: dict,
) -> list[tuple[date, ScheduleResult]]:
    """Validate batch completeness and keep the report date alongside each schedule.

    Ordinary and subsidy interest both contribute to PV. The upstream response
    retains the separate legs and event types for later analysis.
    """
    reader = csv.DictReader(io.StringIO(portfolio_csv, newline=""), delimiter=";")
    deals = {}
    for row in reader:
        deal_id = int(row["deal_id"])
        if deal_id in deals:
            raise ValueError(f"Duplicate deal ID in portfolio: {deal_id}")
        deals[deal_id] = row
    if not deals:
        raise ValueError("Portfolio CSV has no deals")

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
