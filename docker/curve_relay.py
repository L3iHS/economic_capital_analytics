"""Internal, read-through access to the same remote quotes for analytics and Go."""
import asyncio
from contextlib import asynccontextmanager
from datetime import date as Date
import os

from fastapi import FastAPI, HTTPException, Response
import httpx


@asynccontextmanager
async def lifespan(app):
    async with httpx.AsyncClient(base_url=os.environ["CURVE_UPSTREAM"], trust_env=False) as client:
        app.state.client = client
        yield


app = FastAPI(lifespan=lifespan, openapi_url=None)


@app.get("/health")
async def health():
    return {"ok": True}


async def read_quotes(params):
    # Keep retries within the preview's 10-second timeout. Never retry ingestion.
    for attempt in range(4):
        if attempt:
            await asyncio.sleep(0.1 * attempt)
        try:
            async with asyncio.timeout(2):
                result = await app.state.client.get("curves/processed", params={**params, "load_missing": "false"})
            if result.status_code not in (502, 503, 504) or attempt == 3:
                return result
        except (TimeoutError, httpx.TransportError) as error:
            if attempt == 3:
                status = 504 if isinstance(error, (TimeoutError, httpx.TimeoutException)) else 503
                raise HTTPException(status, "Не удалось получить кривые.") from error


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
    result = await read_quotes(params)
    if load_missing and missing(result, params["date"]):
        try:
            result = await app.state.client.get("curves/processed", params=params, timeout=360)
        except httpx.TransportError as error:
            raise HTTPException(504, "Не удалось загрузить кривые.") from error
    return Response(result.content, status_code=result.status_code, media_type="application/json")
