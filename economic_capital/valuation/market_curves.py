"""Load a complete MOEX snapshot from the yield-curves service."""
from dataclasses import dataclass
from datetime import date, time
from decimal import Decimal
from http.client import HTTPException
import json
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import urlopen
from uuid import UUID

from ..cashflows.rates import decimal_value
from .curves import Bucket, DiscountCurve


MARKET_BUCKETS = tuple(Bucket(label, Decimal(tenor)) for label, tenor in (
    ("1d", "0.002740"), ("1m", "0.083333"), ("3m", "0.25"), ("6m", "0.5"), ("9m", "0.75"),
    ("1y", "1"), ("1.5y", "1.5"), ("2y", "2"), ("3y", "3"), ("4y", "4"), ("5y", "5"),
    ("6y", "6"), ("7y", "7"), ("8y", "8"), ("9y", "9"), ("10y", "10"),
    ("15y", "15"), ("20y", "20"), ("30y", "30"),
))
SCENARIOS = {
    "Baseline": ("moex-base", "Базовая MOEX", "Базовая кривая бескупонной доходности MOEX."),
    "Parallel_Up": ("moex-parallel-up", "Параллельно вверх", "Параллельный рост ставок."),
    "Parallel_Down": ("moex-parallel-down", "Параллельно вниз", "Параллельное снижение ставок."),
    "Short_Up": ("moex-short-up", "Короткие ставки вверх", "Рост ставок сильнее на коротких сроках."),
    "Short_Down": ("moex-short-down", "Короткие ставки вниз", "Снижение ставок сильнее на коротких сроках."),
    "Steepener": ("moex-steepener", "Рост крутизны", "Снижение коротких и рост длинных ставок."),
    "Flattener": ("moex-flattener", "Снижение крутизны", "Рост коротких и снижение длинных ставок."),
}


class MarketSnapshotUnavailable(LookupError):
    """The provider returned a valid response with no quotes on the requested date."""


class MarketDataError(RuntimeError):
    def __init__(self, message: str, status: int = 502):
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class MarketSnapshot:
    curves: tuple[DiscountCurve, ...]
    source: dict


def _parse_snapshot(history: dict, requested: date) -> MarketSnapshot:
    day = requested.isoformat()
    if history["date_from"] != day or history["date_to"] != day:
        raise ValueError("Unexpected quote date range")
    snapshots = history["snapshots"]
    missing_dates = history["missing_dates"]
    if not isinstance(snapshots, list) or not isinstance(missing_dates, list):
        raise ValueError("Expected history arrays")
    if missing_dates == [day] and not snapshots:
        raise MarketSnapshotUnavailable(f"На {day} нет полного снимка кривых MOEX.")
    if not snapshots or missing_dates or any(item["curve_date"] != day for item in snapshots):
        raise ValueError("Unexpected or incomplete history")

    snapshot = max(snapshots, key=lambda item: time.fromisoformat(item["quote_time"]))
    upstream_curves = snapshot["curves"]
    by_scenario = {curve["scenario"]: curve for curve in upstream_curves}
    if len(upstream_curves) != len(SCENARIOS) or by_scenario.keys() != SCENARIOS.keys():
        raise ValueError("Expected a baseline and all six stress scenarios")
    versions = {curve["scenario_version"] for name, curve in by_scenario.items() if name != "Baseline"}
    if len(versions) != 1 or by_scenario["Baseline"]["scenario_version"] is not None:
        raise ValueError("Inconsistent calibration versions")
    version = versions.pop()
    if not isinstance(version, str) or not version:
        raise ValueError("Missing stress calibration version")

    curves = []
    target_tenors = {bucket.tenor for bucket in MARKET_BUCKETS}
    for name, (curve_id, label, description) in SCENARIOS.items():
        points = by_scenario[name]["points"]
        by_tenor = {}
        for point in points:
            tenor = decimal_value(point["tenor"], "market tenor")
            if tenor in by_tenor:
                raise ValueError("Duplicate market tenor")
            if decimal_value(point["yield_rate"], "market yield") <= -1:
                raise ValueError("Market yield must exceed -100%")
            UUID(point["etl_run_id"])
            if any(not isinstance(point[flag], bool) for flag in ("is_interpolated", "is_extrapolated")):
                raise ValueError("Expected market point flags")
            by_tenor[tenor] = decimal_value(point["discount_factor"], "market discount factor")
        if by_tenor.keys() != target_tenors:
            raise ValueError("Unexpected market tenor grid")
        factors = tuple(by_tenor[bucket.tenor] for bucket in MARKET_BUCKETS)
        curves.append(DiscountCurve(curve_id, label, MARKET_BUCKETS, factors, description, "exact"))

    return MarketSnapshot(tuple(curves), {
        "curve_date": day,
        "quote_time": snapshot["quote_time"],
        "scenario_version": version,
        "curves": upstream_curves,
    })


def load_market_snapshot(base_url: str, requested: date, *, timeout: float,
                         scenario_version: str | None = None) -> MarketSnapshot:
    params = {"date": requested.isoformat()}
    if scenario_version is not None:
        params["scenario_version"] = scenario_version
    query = urlencode(params)
    url = f"{base_url.rstrip('/')}/curves/processed?{query}"
    try:
        with urlopen(url, timeout=timeout) as response:
            history = json.load(response, parse_float=Decimal)
    except HTTPError as error:
        error.close()
        if error.code == 504:
            raise MarketDataError("Сервис кривых не дождался завершения загрузки.", 504) from error
        if error.code == 503:
            raise MarketDataError("База данных сервиса кривых недоступна.", 503) from error
        if error.code in (404, 422) and scenario_version:
            raise MarketDataError(f"Сервис кривых не может загрузить калибровку {scenario_version} на {requested}.") from error
        raise MarketDataError(f"Сервис кривых вернул ошибку HTTP {error.code}.") from error
    except (TimeoutError, URLError) as error:
        if isinstance(error, TimeoutError) or isinstance(error.reason, TimeoutError):
            raise MarketDataError("Истекло время ожидания сервиса кривых MOEX.", 504) from error
        raise MarketDataError("Не удалось подключиться к сервису кривых MOEX.", 503) from error
    except (OSError, HTTPException) as error:
        raise MarketDataError("Соединение с сервисом кривых MOEX прервано.", 503) from error
    except ValueError as error:
        raise MarketDataError("Сервис кривых вернул некорректный JSON.") from error

    try:
        snapshot = _parse_snapshot(history, requested)
        if scenario_version and snapshot.source["scenario_version"] != scenario_version:
            raise ValueError("Unexpected stress calibration version")
        return snapshot
    except (AttributeError, KeyError, TypeError, ValueError) as error:
        raise MarketDataError("Ответ сервиса кривых не соответствует контракту.") from error
