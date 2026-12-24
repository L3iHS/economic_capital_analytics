"""Value a supplied portfolio using case 1 cash flows and explicit curve provenance."""
from collections.abc import Mapping, Sequence
from datetime import date
from decimal import Decimal, ROUND_HALF_UP, localcontext
from http.client import HTTPException as HTTPTransportError
import logging
from typing import Literal
from urllib.error import HTTPError

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from ..cashflows.models import ScheduleResult
from ..cashflows.records import as_date
from ..valuation import DiscountCurve, present_value
from ..valuation.custom_curves import Selection, resolve_revision
from ..valuation.market_curves import MarketDataError, MarketSnapshotUnavailable, load_market_snapshot
from ..valuation.sensitivity import reference_curves
from .client import request_cashflows, schedules_from_response
from .uploaded import LAST_REPORT_DATE, PortfolioInputError, validate_portfolio_csv


LOGGER = logging.getLogger(__name__)
MAX_VALUATION_DEALS = 500
_CENT = Decimal("0.01")
_ZERO = Decimal("0.00")


class ValuationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    report_date: date = Field(le=LAST_REPORT_DATE, description="Дата оценки. Все сделки относятся к этой дате.")
    portfolio_csv: str = Field(description="CSV с разделителем `;` и заголовком. До 500 сделок и 4 МиБ в UTF-8.")
    valuation: Literal["team2", "reference"] = Field(
        default="team2", description="Рыночные кривые команды 2 или демонстрационные факторы контрольного примера.",
    )
    custom_scenario: Selection | None = None
    scenario_version: str | None = Field(
        default=None, min_length=1, max_length=100, description="Версия калибровки стрессов команды 2.",
    )

    @field_validator("report_date", mode="before")
    @classmethod
    def iso_report_date(cls, value):
        if type(value) is date:
            return value
        if isinstance(value, str):
            parsed = date.fromisoformat(value)
            if value == parsed.isoformat():
                return parsed
        raise ValueError("Укажите report_date в формате ГГГГ-ММ-ДД.")

    @model_validator(mode="after")
    def market_version_only(self):
        if self.valuation == "reference" and (self.scenario_version is not None or self.custom_scenario):
            raise ValueError("scenario_version и custom_scenario задаются только в режиме team2.")
        return self


class ScenarioValue(BaseModel):
    npv: str = Field(pattern=r"^-?[0-9]+\.[0-9]{2}$", description="Приведённая стоимость будущих потоков в RUB.")
    dnpv: str = Field(pattern=r"^-?[0-9]+\.[0-9]{2}$", description="NPV сценария минус NPV базы на ту же дату.")


class PortfolioValue(BaseModel):
    scenarios: dict[str, ScenarioValue]


class DealValue(PortfolioValue):
    deal_id: str = Field(pattern=r"^[1-9][0-9]{0,18}$", description="Идентификатор сделки из CSV в виде строки.")


class MarketCurveSource(BaseModel):
    mode: Literal["team2"] = "team2"
    curve_date: date
    quote_time: str
    scenario_version: str
    discounting_method: Literal["linear_df"] = "linear_df"
    custom_scenario: Selection | None = None


class ReferenceCurveSource(BaseModel):
    mode: Literal["reference"] = "reference"
    file: str
    reference_date: date
    discounting_method: Literal["bucket"] = "bucket"


class ValuationResponse(BaseModel):
    report_date: date
    currency: Literal["RUB"] = "RUB"
    curve_source: MarketCurveSource | ReferenceCurveSource = Field(discriminator="mode")
    baseline_scenario: str
    scenario_labels: dict[str, str]
    deal_count: int
    cashflow_count: int = Field(description="Число событий в ответе калькулятора, включая технические строки.")
    portfolio: PortfolioValue
    deals: list[DealValue]


def create_valuation_router(*, calculator_url: str, curve_url: str, curve_timeout: float,
                            reference: dict, reference_source: str, custom_url: str | None = None) -> APIRouter:
    router = APIRouter()

    @router.post(
        "/api/case1/valuation", response_model=ValuationResponse, tags=["Case 1"],
        summary="NPV и dNPV переданного портфеля",
        description="Для рыночных кривых сервис возвращает оценки команды 1 по базовому и стрессовым "
                    "сценариям. В режиме reference графики команды 1 оцениваются по контрольным кривым.",
        responses={
            404: {"description": "На дату оценки нет полного рыночного снимка."},
            413: {"description": "Превышен лимит числа сделок или размера CSV."},
            422: {"description": "Запрос, параметры сделки или срок потока вне поддерживаемого контракта."},
            502: {"description": "Источник кривых или графиков вернул ошибку либо неполные данные."},
            503: {"description": "Калькулятор или источник кривых временно недоступен."},
            504: {"description": "Истекло время ожидания источника кривых."},
        },
    )
    def value_portfolio(parameters: ValuationRequest):
        try:
            validate_portfolio_csv(parameters.portfolio_csv, parameters.report_date, max_deals=MAX_VALUATION_DEALS)
        except PortfolioInputError as error:
            status = 413 if error.code == "portfolio_too_large" else 422
            raise _error(status, error.code, str(error)) from error

        if parameters.valuation == "reference":
            curves, source = _reference_source(reference, reference_source)
        else:
            curves, source = _market_source(parameters, curve_url, curve_timeout)
        market = (parameters.report_date, source.scenario_version) if isinstance(source, MarketCurveSource) else None
        revision = None
        if parameters.custom_scenario:
            revision = resolve_revision(parameters.custom_scenario, custom_url or curve_url, curve_timeout)
            curves = (*curves, revision.curve())
            source.custom_scenario = parameters.custom_scenario
        schedules, payload = _calculate_schedules(parameters.portfolio_csv, calculator_url, market, revision)
        try:
            return value_schedules(schedules, parameters.report_date, curves, source, payload["cashflows_generated"],
                                   payload["npv"] if market is not None else None)
        except ArithmeticError as error:
            raise _error(502, "valuation_arithmetic_failure", "Числа в ответе источника выходят за диапазон оценки.") from error
        except ValueError as error:
            raise _error(422, "unsupported_discounting", str(error)) from error

    return router


def _reference_source(reference: dict, file: str) -> tuple[tuple[DiscountCurve, ...], ReferenceCurveSource]:
    try:
        return reference_curves(reference), ReferenceCurveSource(
            file=file, reference_date=as_date(reference["record"]["report_dttm"]),
        )
    except (ArithmeticError, KeyError, TypeError, ValueError) as error:
        LOGGER.warning("Reference curves are unavailable: %s", error)
        raise _error(503, "reference_unavailable", "Контрольные кривые недоступны на сервере.") from error


def _market_source(parameters: ValuationRequest, curve_url: str, timeout: float
                   ) -> tuple[tuple[DiscountCurve, ...], MarketCurveSource]:
    try:
        snapshot = load_market_snapshot(curve_url, parameters.report_date, timeout=timeout,
                                        scenario_version=parameters.scenario_version)
    except MarketSnapshotUnavailable as error:
        raise _error(404, "market_snapshot_missing", str(error)) from error
    except MarketDataError as error:
        raise _error(error.status, "market_curves_failure", str(error)) from error
    return snapshot.curves, MarketCurveSource(
        curve_date=snapshot.source["curve_date"], quote_time=snapshot.source["quote_time"],
        scenario_version=snapshot.source["scenario_version"],
    )


def _calculate_schedules(portfolio_csv: str, calculator_url: str, market: tuple[date, str] | None, revision=None
                         ) -> tuple[list[ScheduleResult], dict]:
    try:
        options = {"market": market} if market is not None else {}
        if revision is not None:
            options["revision"] = revision
        payload = request_cashflows(portfolio_csv, calculator_url, **options)
    except (TimeoutError, OSError, HTTPTransportError) as error:
        raise _error(503, "calculator_unavailable", "Не удалось получить ответ калькулятора команды 1.") from error
    except ValueError as error:
        if revision and "границы сценария" in str(error):
            raise _error(422, "custom_curve_horizon", str(error)) from error
        cause = error.__cause__
        if isinstance(cause, HTTPError) and cause.code in (503, 504):
            raise _error(503, "calculator_unavailable", "Сервис команды 1 временно недоступен.") from error
        LOGGER.warning("Case 1 calculator response failed: %s", error)
        raise _error(502, "calculator_response_invalid", "Калькулятор команды 1 вернул некорректный ответ.") from error

    try:
        items = schedules_from_response(portfolio_csv, payload)
    except ValueError as error:
        raise _error(502, "calculator_response_invalid", str(error)) from error
    except (ArithmeticError, KeyError, TypeError) as error:
        raise _error(502, "calculator_response_invalid", "В ответе калькулятора команды 1 неполные данные.") from error
    return [schedule for _, schedule in items], payload


def value_schedules(schedules: Sequence[ScheduleResult], report_date: date, curves: Sequence[DiscountCurve],
                    curve_source: MarketCurveSource | ReferenceCurveSource, cashflow_count: int,
                    npv: Mapping[str, Mapping[str, str]] | None = None) -> ValuationResponse:
    """Aggregate case 1 market values or evaluate schedules against local reference curves."""
    baseline = curves[0].id
    with localcontext() as context:
        context.prec = 50
        totals = dict.fromkeys((curve.id for curve in curves), Decimal(0))
        deals = []
        for schedule in sorted(schedules, key=lambda item: int(item.deal_id)):
            values = ({curve.id: Decimal(npv[schedule.deal_id][curve.id]) for curve in curves} if npv is not None else
                      {curve.id: present_value(schedule, report_date, curve).total for curve in curves})
            for key, value in values.items():
                totals[key] += value
            deals.append(DealValue(deal_id=schedule.deal_id, scenarios=_display(values, baseline)))
        return ValuationResponse(
            report_date=report_date, curve_source=curve_source, baseline_scenario=baseline,
            scenario_labels={curve.id: curve.name for curve in curves},
            deal_count=len(deals), cashflow_count=cashflow_count,
            portfolio=PortfolioValue(scenarios=_display(totals, baseline)), deals=deals,
        )


def _display(values: Mapping[str, Decimal], baseline: str) -> dict[str, ScenarioValue]:
    rounded = {key: value.quantize(_CENT, rounding=ROUND_HALF_UP) for key, value in values.items()}
    return {
        key: ScenarioValue(npv=str(amount or _ZERO), dnpv=str((amount - rounded[baseline]) or _ZERO))
        for key, amount in rounded.items()
    }


def _error(status: int, code: str, message: str) -> HTTPException:
    return HTTPException(status, detail={"code": code, "message": message})
