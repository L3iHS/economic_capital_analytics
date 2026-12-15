"""Bounded, read-only dashboard assistant contract."""
from datetime import date
from typing import Annotated, Literal, Self
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator, model_validator

TextID = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160, pattern=r"^[^\x00-\x1f\x7f]+$")]
Token = Annotated[str, Field(pattern=r"^[a-f0-9]{32}$")]
View = Literal["overview", "factors", "deals", "data", "deal", "generator"]


class StrictInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class DealSelection(StrictInput):
    deal_id: Annotated[str, Field(pattern=r"^[1-9][0-9]{0,18}$")] | None = None

    @field_validator("deal_id")
    @classmethod
    def valid_deal_id(cls, value):
        if value is not None and not 1 <= int(value) <= 2**63 - 1:
            raise ValueError("Номер сделки вне диапазона.")
        return value


class Focus(DealSelection):
    """Untrusted conversation pointers. Values are always re-read from the active screen."""
    tool: Literal["change", "factors", "interactions", "deals", "deal_factors", "payments", "curve",
                  "scenario", "stresses", "history", "method", "composition", "quality"]
    direction: Literal["absolute", "positive", "negative"] = "absolute"
    metric: Literal["auto", "pv", "dnpv"] = "auto"
    term: Annotated[str, Field(max_length=16, pattern=r"^\d+(?:\.\d+)?[dmy]$")] | None = None
    limit: int = Field(default=1, ge=1, le=5)
    scenario_id: TextID | None = None
    point: Literal["before", "after", "delta"] = "delta"


class Screen(DealSelection):
    view: View
    run_id: Token | None = None
    portfolio_id: TextID | None = None
    series_id: TextID | None = None
    scenario: TextID | None = None
    before: date | None = None
    after: date | None = None
    history_series_id: TextID | None = None
    history_scenario: TextID | None = None
    history_before: date | None = None
    history_after: date | None = None
    method: Literal["direct", "model"] | None = None
    payment_period: Literal["before", "after"] | None = None
    payment_currency: Annotated[str, Field(pattern="^[A-Z]{3}$")] | None = None
    sensitivity_source: Literal["excel", "moex"] | None = None
    sensitivity_snapshot: Token | None = None
    curve_id: TextID | None = None
    sensitivity_scenario: TextID | None = None


class Turn(StrictInput):
    role: Literal["user", "assistant"]
    content: Annotated[str, Field(min_length=1, max_length=4000)]
    focus: Focus | None = None

    @model_validator(mode="after")
    def user_length(self) -> Self:
        if self.role == "user" and self.focus is not None:
            raise ValueError("Контекст допустим только для предыдущих ответов помощника.")
        if self.role == "user" and len(self.content) > 1600:
            raise ValueError("Сообщение пользователя длиннее 1600 символов.")
        return self


class Question(StrictInput):
    messages: list[Turn] = Field(min_length=1, max_length=9)
    context: Screen

    @field_validator("messages")
    @classmethod
    def dialogue(cls, turns):
        if len(turns) % 2 == 0 or any(turn.role != ("user" if i % 2 == 0 else "assistant")
                                     for i, turn in enumerate(turns)):
            raise ValueError("Диалог должен начинаться и заканчиваться сообщением пользователя.")
        return turns


class Source(BaseModel):
    label: str
    href: str | None = None


class Answer(BaseModel):
    answer: str
    sources: list[Source]
    mode: Literal["model", "local", "calculation"]
    focus: Focus | None = None
    notice: str | None = None
