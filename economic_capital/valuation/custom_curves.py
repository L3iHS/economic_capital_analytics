"""Adapter for team 2's versioned custom curves. Never modifies an existing scenario."""
from datetime import date
from decimal import Decimal, localcontext
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Response
import httpx
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError, model_validator

from .curves import Bucket as Tenor, DiscountCurve


class Bucket(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    lower_years: Decimal = Field(ge=0, lt=100, decimal_places=6)
    upper_years: Decimal = Field(gt=0, le=100, decimal_places=6)
    absolute_rate_pct: Decimal = Field(ge=-99, le=100, decimal_places=6)
    shock_bps: Decimal = Field(default=Decimal(0), ge=-10_000, le=10_000, decimal_places=6)


class Grid(BaseModel):
    model_config = ConfigDict(extra="forbid")
    buckets: list[Bucket] = Field(min_length=1, max_length=100)

    @model_validator(mode="after")
    def check_grid(self):
        start = Decimal(0)
        for i, bucket in enumerate(self.buckets, 1):
            if bucket.lower_years != start or bucket.upper_years <= start:
                raise ValueError(f"Проверьте границы интервала {i}. Сетка должна идти от нуля без разрывов.")
            if not -100 < bucket.absolute_rate_pct + bucket.shock_bps / 100 <= 100:
                raise ValueError(f"Ставка со сдвигом в интервале {i} должна быть выше −100% и не выше 100%.")
            start = bucket.upper_years
        return self


Name = Annotated[str, Field(min_length=1, max_length=120, pattern=r"^[^\x00]+$")]


class NewScenario(Grid):
    model_config = ConfigDict(str_strip_whitespace=True)
    name: Name
    curve_date: date | None = None


class Summary(BaseModel):
    scenario_id: UUID
    version: int = Field(ge=1)
    name: Name
    curve_date: date
    is_active: bool


class Selection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scenario_id: UUID
    version: int = Field(strict=True, ge=1, le=2**31 - 1)


class Revision(Summary, Grid):
    model_config = ConfigDict(extra="ignore")

    @property
    def key(self) -> str:
        return f"custom-{self.scenario_id}-v{self.version}"

    @property
    def rates(self) -> tuple[Decimal, ...]:
        return tuple(b.absolute_rate_pct + b.shock_bps / 100 for b in self.buckets)

    def wire(self) -> dict:
        return {"scenario_id": str(self.scenario_id), "version": self.version, "buckets": [
            {"upper_years": str(b.upper_years), "stressed_rate_pct": str(rate)}
            for b, rate in zip(self.buckets, self.rates)
        ]}

    def curve(self) -> DiscountCurve:
        terms = tuple(Tenor(f"{b.upper_years:f}y", b.upper_years) for b in self.buckets)
        with localcontext() as ctx:
            ctx.prec = 50
            factors = tuple((1 + rate / 100) ** -b.tenor for b, rate in zip(terms, self.rates))
        return DiscountCurve(self.key, self.name, terms, factors, method="custom_buckets_v1", rates_pct=self.rates)


class Point(Bucket):
    bucket_index: int
    tenor_years: Decimal
    stressed_rate_pct: Decimal
    discount_factor: Decimal = Field(gt=0)


class Preview(BaseModel):
    methodology_version: Literal["custom_buckets_v1"]
    points: list[Point] = Field(min_length=1, max_length=100)


def _request(base_url, timeout, schema, suffix="", payload: Grid | None = None):
    endpoint = base_url.rstrip("/") + "/custom/scenarios"
    try:
        with httpx.Client(timeout=min(12, timeout), trust_env=False) as client:
            # A POST can create an object. Never retry a write on timeout.
            result = (client.get(endpoint + suffix) if payload is None else
                      client.post(endpoint + suffix, json=payload.model_dump(mode="json", exclude_none=True)))
        if result.status_code == 404:
            raise HTTPException(404, "Сценарий не найден." if suffix.startswith("/") and payload is None
                                else "Конструктор недоступен на подключённом сервисе кривых.")
        if result.status_code in (409, 422):
            raise HTTPException(result.status_code, "Сервис кривых отклонил параметры. Проверьте сроки и ставки.")
        result.raise_for_status()
        return TypeAdapter(schema).validate_json(result.content)
    except httpx.TimeoutException as error:
        message = ("Проверьте список сценариев перед повторным сохранением." if isinstance(payload, NewScenario)
                   else "Повторите запрос позже.")
        raise HTTPException(504, "Сервис кривых не ответил вовремя. " + message) from error
    except (httpx.HTTPError, ValidationError) as error:
        raise HTTPException(502, "Не удалось получить корректный ответ от сервиса кривых.") from error


def resolve_revision(selection: Selection, base_url: str, timeout: float) -> Revision:
    revision = _request(base_url, timeout, Revision, f"/{selection.scenario_id}")
    if (revision.scenario_id != selection.scenario_id or not revision.is_active
            or revision.version != selection.version):
        raise HTTPException(409, "Сценарий изменён или архивирован. Обновите список и выберите его заново.")
    return revision


def create_custom_router(base_url: str, timeout: float) -> APIRouter:
    router = APIRouter(prefix="/api/curves/custom")

    def request(response: Response, schema, suffix="", payload: Grid | None = None):
        response.headers["Cache-Control"] = "no-store"
        return _request(base_url, timeout, schema, suffix, payload)

    @router.get("")
    def scenarios(response: Response) -> list[Summary]:
        return [s for s in request(response, list[Summary]) if s.is_active]

    @router.post("/calculate")
    def calculate(grid: Grid, response: Response) -> Preview:
        result = request(response, Preview, "/calculate", grid)
        if len(result.points) != len(grid.buckets):
            raise HTTPException(502, "Сервис вернул неполную кривую.")
        for i, (point, bucket) in enumerate(zip(result.points, grid.buckets)):
            if (point.bucket_index != i or point.tenor_years != bucket.upper_years
                    or point.model_dump(include=set(Bucket.model_fields)) != bucket.model_dump()
                    or point.stressed_rate_pct != bucket.absolute_rate_pct + bucket.shock_bps / 100):
                raise HTTPException(502, "Точки кривой не соответствуют отправленным интервалам.")
        return result

    @router.get("/{scenario_id}")
    def scenario(scenario_id: UUID, response: Response) -> Revision:
        result = request(response, Revision, f"/{scenario_id}")
        if result.scenario_id != scenario_id or not result.is_active:
            raise HTTPException(404, "Сценарий больше не доступен. Обновите список.")
        return result

    @router.post("", status_code=201)
    def create(scenario: NewScenario, response: Response) -> Revision:
        saved = request(response, Revision, payload=scenario)
        if (saved.buckets != scenario.buckets or saved.name != scenario.name or not saved.is_active
                or (scenario.curve_date and saved.curve_date != scenario.curve_date)):
            raise HTTPException(502, "Проверьте сохранённый сценарий в IRRBB Monitor.")
        return saved

    return router
