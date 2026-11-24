"""Validate external portfolio snapshots before sending them to the Go calculator."""
import csv
from datetime import date, datetime
from decimal import Decimal, ROUND_HALF_UP
import io
import re

from ..cashflows.dates import shift_date
from .synthetic import INPUT_DATE_FORMAT


MAX_PORTFOLIO_BYTES = 4 * 1024 * 1024
LAST_REPORT_DATE = date(9969, 12, 31)
REQUIRED_COLUMNS = frozenset((
    "deal_id", "currency_id", "discriminator", "report_dttm", "deal_dttm",
    "maturity_dttm", "current_principal_amt", "rate_type_cd", "interest_rate",
))
CALENDARS = ("interest_payment_rule", "regular_payment_rule", "sub_payment_rule")
SUPPORTED_COLUMNS = REQUIRED_COLUMNS | {
    f"{prefix}_{field}" for prefix in CALENDARS for field in ("start_dttm", "period_cd", "day_num")
} | {
    "day_convention_cd", "interest_payment", "principal_payment", "behavior_model_cd",
    "cap_limit_interest_rate", "floor_limit_interest_rate", "sub_rate_type_cd", "sub_interest_rate",
    "sub_cap_limit_interest_rate", "sub_floor_limit_interest_rate", "start_principal_amt",
    "deal_report_dttm", "product", "accrued_interest",
}
BEHAVIOR_MODELS = frozenset((
    "PREPAYMENT_CONSUMER", "PREPAYMENT_MORTGAGE", "PREPAYMENT_AUTO", "PREPAYMENT_MR8_CRED", "PREPAYMENT_MR8_DEP",
))
_DATE = re.compile(r"[0-9]{2}\.[0-9]{2}\.[0-9]{4}\Z")
_ISO_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}\Z")
_DEAL_ID = re.compile(r"[1-9][0-9]{0,18}\Z")
_MONEY = re.compile(r"-?[0-9]{1,13}(?:\.[0-9]{1,2})?\Z")
_RATE = re.compile(r"-?[0-9]{1,3}(?:\.[0-9]{1,12})?\Z")
_PERIOD = re.compile(r"([1-9][0-9]{0,3})([DMY])\Z")
_ANCHOR = re.compile(r"(?:-1|[1-9]|[12][0-9]|3[01])\Z")


class PortfolioInputError(ValueError):
    def __init__(self, message: str, code: str = "invalid_portfolio"):
        super().__init__(message)
        self.code = code


def validate_portfolio_csv(portfolio_csv: str, report_date: date, *, max_deals: int,
                           allow_empty: bool = False) -> set[str]:
    """Return the validated snapshot's canonical deal IDs. Raise before upstream on bad input."""
    if report_date > LAST_REPORT_DATE:
        raise PortfolioInputError(f"Дата оценки должна быть не позже {LAST_REPORT_DATE.isoformat()}.")
    try:
        size = len(portfolio_csv.encode("utf-8"))
    except UnicodeEncodeError as error:
        raise PortfolioInputError("CSV должен содержать корректный текст UTF-8.") from error
    if size > MAX_PORTFOLIO_BYTES:
        raise PortfolioInputError("CSV должен занимать не более 4 МиБ в UTF-8.", "portfolio_too_large")

    reader = csv.reader(io.StringIO(portfolio_csv, newline=""), delimiter=";", strict=True)
    ids: set[str] = set()
    try:
        header = next(reader, [])
        if not header or any(not key or key != key.strip() for key in header) or len(set(header)) != len(header):
            raise PortfolioInputError("Укажите уникальные непустые заголовки CSV без пробелов и BOM.")
        missing = REQUIRED_COLUMNS.difference(header)
        if missing:
            raise PortfolioInputError(f"Отсутствуют поля CSV: {', '.join(sorted(missing))}.")

        for fields in reader:
            if not fields:  # Go CSV also skips empty lines.
                continue
            try:
                if len(fields) != len(header):
                    raise ValueError("Число полей отличается от заголовка.")
                row = dict(zip(header, fields, strict=True))
                deal_id = row["deal_id"]
                if not _DEAL_ID.fullmatch(deal_id) or int(deal_id) > 2**63 - 1:
                    raise ValueError("deal_id должен быть положительным целым числом (int64) без ведущих нулей.")
                if deal_id in ids:
                    raise ValueError(f"Повторяется deal_id {deal_id}.")
                if len(ids) >= max_deals:
                    raise PortfolioInputError(f"В одном CSV допускается до {max_deals} сделок.", "portfolio_too_large")
                _validate_deal(row, report_date)
            except PortfolioInputError:
                raise
            except ValueError as error:
                raise PortfolioInputError(f"Строка {reader.line_num}: {error}") from error
            ids.add(deal_id)
    except csv.Error as error:
        raise PortfolioInputError(f"Строка {reader.line_num}: некорректный CSV ({error}).") from error
    if not ids and not allow_empty:
        raise PortfolioInputError("CSV должен содержать хотя бы одну сделку.")
    return ids


def _validate_deal(row: dict[str, str], report: date) -> None:
    if row["currency_id"] != "RUB":
        raise ValueError("currency_id должен быть RUB.")
    kind = row["discriminator"]
    if kind not in ("ANN", "RGM", "SIMPLE") or row["rate_type_cd"] != "FIXED":
        raise ValueError("Поддерживаются ANN, RGM и SIMPLE с rate_type_cd=FIXED.")
    unsupported = sorted(key for key in row.keys() - SUPPORTED_COLUMNS if row[key].strip())
    if unsupported:
        raise ValueError(f"Заполнены неподдерживаемые поля: {', '.join(unsupported)}.")
    if _parse_date(row["report_dttm"], "report_dttm") != report:
        raise ValueError(f"report_dttm должен соответствовать дате оценки {report.isoformat()}.")
    opened = _parse_date(row["deal_dttm"], "deal_dttm")
    maturity = _parse_date(row["maturity_dttm"], "maturity_dttm")
    if not opened <= report < maturity <= shift_date(report, "30Y"):
        raise ValueError("Сделка должна быть открыта к дате оценки и погашаться в пределах следующих 30 лет.")
    opening = _number(row["current_principal_amt"], "current_principal_amt", _MONEY)
    if not opening or abs(opening) > Decimal("1000000000000"):
        raise ValueError("Абсолютный текущий остаток должен быть больше нуля и не превышать 1 трлн ₽.")
    rate = _number(row["interest_rate"], "interest_rate", _RATE)
    if kind == "ANN" and rate < 0:
        raise ValueError("Для ANN ставка должна быть неотрицательной.")
    if row.get("day_convention_cd", "") not in ("", "ACT/365", "ACT/ACT", "ACT/ACT ISDA"):
        raise ValueError("Укажите ACT/365, ACT/ACT или ACT/ACT ISDA.")
    if row.get("start_principal_amt"):
        _number(row["start_principal_amt"], "start_principal_amt", _MONEY)
    if row.get("deal_report_dttm"):
        _parse_date(row["deal_report_dttm"], "deal_report_dttm")
    _validate_limits(row, "")
    _validate_limits(row, "sub_")
    for prefix in CALENDARS:
        _validate_calendar(row, prefix, opened, maturity)

    behavior = row.get("behavior_model_cd", "")
    if behavior and (kind == "SIMPLE" or behavior not in BEHAVIOR_MODELS):
        raise ValueError("Неизвестная или неприменимая для сделки модель behavior_model_cd.")
    if row.get("regular_payment_rule_start_dttm") and kind == "SIMPLE":
        raise ValueError("Для SIMPLE задайте платежи тела через principal_payment.")

    if any(value for key, value in row.items() if key.startswith("sub_")):
        if row.get("sub_rate_type_cd") != "FIXED" or not row.get("sub_payment_rule_start_dttm"):
            raise ValueError("Фиксированная субсидия требует sub_rate_type_cd=FIXED и календарь sub_payment_rule.")
        _number(row.get("sub_interest_rate", ""), "sub_interest_rate", _RATE)

    for field in ("interest_payment", "principal_payment"):
        if row.get(field):
            if kind != "SIMPLE":
                raise ValueError(f"Ручной график {field} поддерживается только для SIMPLE.")
            if field == "interest_payment" and row.get("interest_payment_rule_start_dttm"):
                raise ValueError("Укажите для SIMPLE один способ задать календарь процентов.")
            _validate_manual(row[field], field, opened, report, maturity, abs(opening))

    if row.get("accrued_interest"):
        accrued = _number(row["accrued_interest"], "accrued_interest", _MONEY)
        if accrued and accrued != _accrual_from_anchor(row, report, opening, rate):
            raise ValueError("accrued_interest должен совпадать с начислением по поддерживаемому графику ACT/365 "
                             "или быть пустым, чтобы калькулятор восстановил начисление по календарю.")


def _parse_date(value: str, field: str, *, allow_iso: bool = False) -> date:
    try:
        if allow_iso and _ISO_DATE.fullmatch(value):
            return date.fromisoformat(value)
        if _DATE.fullmatch(value):
            return datetime.strptime(value, INPUT_DATE_FORMAT).date()
    except ValueError:
        pass
    raise ValueError(f"{field}: требуется корректная дата ДД.ММ.ГГГГ{' или ГГГГ-ММ-ДД' if allow_iso else ''}.")


def _number(value: str, field: str, pattern: re.Pattern) -> Decimal:
    if not pattern.fullmatch(value):
        raise ValueError(f"{field}: требуется число с десятичной точкой и поддерживаемой точностью.")
    return Decimal(value)


def _validate_limits(row: dict[str, str], prefix: str) -> None:
    floor = f"{prefix}floor_limit_interest_rate"
    cap = f"{prefix}cap_limit_interest_rate"
    floor_value = _number(row[floor], floor, _RATE) if row.get(floor) else None
    cap_value = _number(row[cap], cap, _RATE) if row.get(cap) else None
    if floor_value is not None and cap_value is not None and floor_value > cap_value:
        raise ValueError(f"{floor} не может превышать {cap}.")


def _validate_calendar(row: dict[str, str], prefix: str, opened: date, maturity: date) -> None:
    start_key = f"{prefix}_start_dttm"
    start, period, anchor = (row.get(key, "") for key in (start_key, f"{prefix}_period_cd", f"{prefix}_day_num"))
    if not (start or period or anchor):
        return
    first = _parse_date(start, start_key, allow_iso=True)
    steps = _PERIOD.fullmatch(period)
    if first < opened or first >= maturity or (period != "ENDDATE" and not steps):
        raise ValueError(f"{prefix}: начало должно быть в сроке сделки, период — ENDDATE или целое число с D/M/Y.")
    if anchor and not _ANCHOR.fullmatch(anchor):
        raise ValueError(f"{prefix}_day_num должен быть -1 или числом от 1 до 31.")
    if steps:
        count, unit = steps.groups()
        interval_days = int(count) * {"D": 1, "M": 28, "Y": 365}[unit]
        if int(count) > {"D": 9999, "M": 360, "Y": 30}[unit] or (maturity - first).days > 400 * interval_days:
            raise ValueError(f"{prefix}: слишком частый или слишком длинный график для API.")


def _validate_manual(value: str, field: str, opened: date, report: date, maturity: date, opening: Decimal) -> None:
    dates = set()
    principal = Decimal(0)
    for token in value.split():
        raw_date, _, amount = token.partition(",") if field == "principal_payment" else (token, "", "")
        day = _parse_date(raw_date, field, allow_iso=True)
        if day in dates or not opened <= day <= maturity or day == report:
            raise ValueError(f"{field}: даты должны быть уникальными, в сроке сделки и вне даты оценки.")
        dates.add(day)
        if field == "principal_payment":
            payment = _number(amount, field, _MONEY)
            if payment <= 0:
                raise ValueError(f"{field}: сумма указывается положительным числом.")
            if day > report:
                principal += payment
    if len(dates) > 400 or not any(day > report for day in dates):
        raise ValueError(f"{field}: укажите до 400 дат, включая будущий платёж.")
    if principal > opening or (field == "principal_payment" and maturity in dates and principal != opening):
        raise ValueError(f"{field}: тело не должно превышать остаток и должно совпасть с ним при явном платеже на дату погашения.")


def _accrual_from_anchor(row: dict[str, str], report: date, opening: Decimal, rate: Decimal) -> Decimal | None:
    """Go reconstructs accrued interest from the last coupon and the current balance."""
    if row.get("day_convention_cd") != "ACT/365" or any(row.get(key) for key in (
        "interest_payment", "principal_payment", "cap_limit_interest_rate", "floor_limit_interest_rate",
        "sub_rate_type_cd", "behavior_model_cd",
    )):
        return None
    start = row.get("interest_payment_rule_start_dttm", "")
    period = row.get("interest_payment_rule_period_cd", "")
    if not start or period == "ENDDATE":
        return None
    anchor = _parse_date(start, "interest_payment_rule_start_dttm", allow_iso=True)
    anchor_day = int(row.get("interest_payment_rule_day_num") or anchor.day)
    if row["discriminator"] != "SIMPLE":
        regular_start = row.get("regular_payment_rule_start_dttm", "")
        if (not regular_start or _parse_date(regular_start, "regular_payment_rule_start_dttm", allow_iso=True) != anchor
                or row.get("regular_payment_rule_period_cd") != period
                or int(row.get("regular_payment_rule_day_num") or anchor.day) != anchor_day):
            return None
    if not anchor < report < shift_date(anchor, period, anchor_day):
        return None
    rounded_rate = rate.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
    return (opening * rounded_rate * (report - anchor).days / 365).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
