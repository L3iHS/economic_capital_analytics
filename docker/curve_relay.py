"""Internal access to market quotes and the versioned curve editor."""
import asyncio
from contextlib import asynccontextmanager
from datetime import date as Date
import os
from uuid import UUID

from fastapi import FastAPI, HTTPException, Request, Response
import httpx


# A healthy upstream normally answers in 0.1–0.3 s. Leave headroom for
# slower responses and stay below the preview's 10 s deadline including delays.
READ_TIMEOUTS = (0.8, 0.8, 1, 1, 1.2, 1.2, 2)


@asynccontextmanager
async def lifespan(app):
    limits = httpx.Limits(max_connections=16, max_keepalive_connections=8, keepalive_expiry=60)
    async with httpx.AsyncClient(base_url=os.environ["CURVE_UPSTREAM"], trust_env=False, limits=limits) as client:
        app.state.client = client
        yield


app = FastAPI(lifespan=lifespan, openapi_url=None)


@app.get("/health")
async def health():
    return {"ok": True}


async def read_only(send, *args, **kwargs):
    # Retry a stalled connection, but back off sooner on explicit server errors.
    for attempt, timeout in enumerate(READ_TIMEOUTS):
        if attempt:
            await asyncio.sleep(0.04 * attempt)
        try:
            async with asyncio.timeout(timeout):
                result = await send(*args, **kwargs)
            if result.status_code not in (502, 503, 504) or attempt >= 2 or "retry-after" in result.headers:
                return result
        except (TimeoutError, httpx.TransportError) as error:
            if attempt == len(READ_TIMEOUTS) - 1:
                status = 504 if isinstance(error, (TimeoutError, httpx.TimeoutException)) else 503
                raise HTTPException(status, "Не удалось получить кривые.") from error


def forward(result):
    return Response(result.content, status_code=result.status_code, media_type="application/json")


@app.get("/custom/scenarios")
async def scenarios():
    return forward(await read_only(app.state.client.get, "custom/scenarios"))


@app.get("/custom/scenarios/{scenario_id}")
async def scenario(scenario_id: UUID):
    return forward(await read_only(app.state.client.get, f"custom/scenarios/{scenario_id}"))


@app.post("/custom/scenarios/calculate")
async def preview(request: Request):
    # This endpoint only previews a grid. Preserve the adapter's decimal strings.
    return forward(await read_only(app.state.client.post, "custom/scenarios/calculate",
                                   content=await request.body(), headers={"Content-Type": "application/json"}))


@app.post("/custom/scenarios")
async def create_scenario(request: Request):
    # A lost response can mean a successful save. Never resend this POST.
    try:
        body = await request.body()
        async with asyncio.timeout(10):
            result = await app.state.client.post("custom/scenarios", content=body,
                                                 headers={"Content-Type": "application/json"}, timeout=10)
    except (TimeoutError, httpx.TransportError) as error:
        raise HTTPException(504, "Проверьте список сценариев перед повторным сохранением.") from error
    return forward(result)


def missing(result, day):
    if result.status_code != 200:
        return result.status_code == 404
    try:
        body = result.json()
    except ValueError as error:
        raise HTTPException(502, "Некорректный ответ сервиса кривых.") from error
    return isinstance(body, dict) and body.get("snapshots") == [] and body.get("missing_dates") == [day]


@app.get("/curves/processed")
async def processed(date: Date, scenario_version: str | None = None, load_missing: bool = True):
    params = {"date": date.isoformat()}
    if scenario_version is not None:
        params["scenario_version"] = scenario_version
    result = await read_only(app.state.client.get, "curves/processed", params={**params, "load_missing": "false"})
    if load_missing and missing(result, params["date"]):
        try:
            result = await app.state.client.get("curves/processed", params=params, timeout=360)
        except httpx.TransportError as error:
            raise HTTPException(504, "Не удалось загрузить кривые.") from error
    return forward(result)
