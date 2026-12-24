"""Load a complete MOEX snapshot from the yield-curves service."""
from collections.abc import Iterable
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

    def preview(self) -> dict:
        day = date.fromisoformat(self.source["curve_date"])
        rates = {
            SCENARIOS[row["scenario"]][0]: {Decimal(str(p["tenor"])): str(p["yield_rate"]) for p in row["points"]}
            for row in self.source["curves"]
        }
        return {
            "date": day.isoformat(), "quote_time": self.source["quote_time"],
            "terms": [{"label": b.label, "end": b.end(day).isoformat(), "years": str(b.tenor)}
                      for b in self.curves[0].buckets],
            "curves": [
                {"id": curve.id, "name": curve.name,
                 "rates": [rates[curve.id][b.tenor] for b in curve.buckets],
                 "factors": [str(f) for f in curve.factors]}
                for curve in self.curves
            ],
        }


def _market_bucket(tenor: Decimal) -> Bucket:
    # The API expresses maturities in years to six decimal places. Preserve the
    # exact node for interpolation, use calendar months for month-end payments.
    if not 0 < tenor <= 30 or round(tenor * 365) < 1:
        raise ValueError("Market tenor outside supported horizon")
    months = round(tenor * 12)
    if months and abs(tenor - Decimal(months) / 12) <= Decimal("0.0000005"):
        if months % 12 == 0:
            label = f"{months // 12}y"
        elif months >= 12 and months % 6 == 0:
            label = f"{months // 12}.5y"
        else:
            label = f"{months}m"
    else:
        label = f"{round(tenor * 365)}d"
    return Bucket(label, tenor)


def market_buckets(tenors: Iterable[Decimal], requested: date) -> tuple[Bucket, ...]:
    buckets = tuple(_market_bucket(t) for t in sorted(tenors))
    ends = [bucket.end(requested) for bucket in buckets]
    if len(ends) < 2 or any(a >= b for a, b in zip(ends, ends[1:])):
        raise ValueError("Expected distinct increasing maturity dates")
    return buckets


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
    buckets = ()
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
        if name == "Baseline":
            buckets = market_buckets(by_tenor, requested)
        elif by_tenor.keys() != {bucket.tenor for bucket in buckets}:
            raise ValueError("Stress grid differs from baseline")
        factors = tuple(by_tenor[bucket.tenor] for bucket in buckets)
        curves.append(DiscountCurve(curve_id, label, buckets, factors, description, "exact"))

    return MarketSnapshot(tuple(curves), {
        "curve_date": day,
        "quote_time": snapshot["quote_time"],
        "scenario_version": version,
        "curves": upstream_curves,
    })


def load_market_snapshot(base_url: str, requested: date, *, timeout: float,
                         scenario_version: str | None = None, load_missing: bool = True) -> MarketSnapshot:
    params = {"date": requested.isoformat()}
    if not load_missing:
        params["load_missing"] = "false"
    if scenario_version is not None:
        params["scenario_version"] = scenario_version
    query = urlencode(params)
    url = f"{base_url.rstrip('/')}/curves/processed?{query}"
    try:
        with urlopen(url, timeout=timeout) as response:
            history = json.load(response, parse_float=Decimal)
    except HTTPError as error:
        error.close()
        if error.code == 404 and not load_missing:
            raise MarketSnapshotUnavailable(f"На {requested} нет полного снимка кривых MOEX.") from error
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
