"""Store completed batches and serve saved portfolio runs by ID."""
from contextlib import closing, contextmanager
import json
import logging
from pathlib import Path
import sqlite3
from uuid import uuid4

from ..valuation.market_curves import MarketDataError, MarketSnapshotUnavailable, load_market_snapshot
from .comparison import Snapshot, compare_batches

LOGGER = logging.getLogger(__name__)


class RunStore:
    def __init__(self, directory: Path):
        self.directory = directory
        directory.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS runs (
                    id TEXT PRIMARY KEY, status TEXT NOT NULL, parameters TEXT NOT NULL,
                    processed INTEGER NOT NULL DEFAULT 0, summary TEXT, error TEXT
                );
                CREATE TABLE IF NOT EXISTS deals (
                    run_id TEXT NOT NULL, deal_id INTEGER NOT NULL,
                    summary TEXT NOT NULL, payments TEXT NOT NULL,
                    PRIMARY KEY (run_id, deal_id)
                );
            """)
            if "phase" not in {row["name"] for row in db.execute("PRAGMA table_info(runs)")}:
                db.execute("ALTER TABLE runs ADD COLUMN phase TEXT")
            db.execute(
                "UPDATE runs SET status = 'failed', error = ? WHERE status = 'running'",
                ("Сервис был перезапущен во время расчёта. Запустите расчёт повторно.",),
            )

    @contextmanager
    def connect(self):
        with closing(sqlite3.connect(self.directory / "runs.sqlite3")) as db, db:
            db.row_factory = sqlite3.Row
            yield db

    def start(self, parameters: dict) -> str | None:
        run_id = uuid4().hex
        with self.connect() as db:
            inserted = db.execute("""
                INSERT INTO runs (id, status, parameters, phase)
                SELECT ?, 'running', ?, ?
                WHERE NOT EXISTS (SELECT 1 FROM runs WHERE status = 'running')
            """, (run_id, json.dumps(parameters), "loading_curves" if parameters.get("valuation") == "team2"
                   else "calculating")).rowcount
        return run_id if inserted else None

    def get(self, run_id: str) -> dict | None:
        with self.connect() as db:
            row = db.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
        if row is None:
            return None
        return {
            **dict(row),
            "parameters": json.loads(row["parameters"]),
            "summary": json.loads(row["summary"]) if row["summary"] else None,
        }

    def deals(self, run_id: str, offset: int, limit: int) -> list[dict]:
        with self.connect() as db:
            rows = db.execute("""
                SELECT summary FROM deals WHERE run_id = ? ORDER BY deal_id LIMIT ? OFFSET ?
            """, (run_id, limit, offset)).fetchall()
        return [json.loads(row["summary"]) for row in rows]

    def deal(self, run_id: str, deal_id: int) -> dict | None:
        with self.connect() as db:
            row = db.execute("""
                SELECT summary, payments FROM deals WHERE run_id = ? AND deal_id = ?
            """, (run_id, deal_id)).fetchone()
        if row is None:
            return None
        return {"summary": json.loads(row["summary"]), "payments": json.loads(row["payments"])}

    def calculate(self, run_id: str, *, valuation: str = "flat", curve_url: str = "",
                  curve_timeout: float = 390, curve_source: dict | None = None, **options) -> None:
        try:
            directory = self.directory / run_id
            directory.mkdir()
            metadata = {}
            if valuation == "team2":
                after = load_market_snapshot(curve_url, options["after_date"], timeout=curve_timeout)
                before = load_market_snapshot(curve_url, options["before_date"], timeout=curve_timeout,
                                              scenario_version=after.source["scenario_version"])
                with (directory / "curves.json").open("w", encoding="utf-8") as stream:
                    json.dump({"before": before.source, "after": after.source}, stream, default=str)
                options["curves"] = {old.id: (old, new) for old, new in zip(before.curves, after.curves)}
                metadata = {
                    "source_before": {key: before.source[key] for key in ("curve_date", "quote_time")},
                    "source_after": {key: after.source[key] for key in ("curve_date", "quote_time")},
                    "scenario_version": after.source["scenario_version"],
                    "scenarios": {curve.id: curve.name for curve in after.curves},
                }
                with self.connect() as db:
                    db.execute("UPDATE runs SET phase = 'calculating' WHERE id = ?", (run_id,))
            summary = compare_batches(
                **options,
                save_batch=lambda offset, before, after, deals: self._save_batch(
                    run_id, directory, offset, before, after, deals,
                ),
            )
            with self.connect() as db:
                if metadata:
                    summary["market"] = metadata
                if curve_source:
                    summary["curve_source"] = curve_source
                db.execute("UPDATE runs SET status = 'completed', summary = ?, phase = NULL WHERE id = ?",
                           (json.dumps(summary), run_id))
        except Exception as error:
            LOGGER.exception("Portfolio run %s failed", run_id)
            message = (str(error) if isinstance(error, (ValueError, MarketDataError, MarketSnapshotUnavailable))
                       else "Ошибка выполнения расчёта.")
            with self.connect() as db:
                db.execute("UPDATE runs SET status = 'failed', error = ?, phase = NULL WHERE id = ?", (message, run_id))

    def _save_batch(self, run_id: str, directory: Path, offset: int,
                    before: Snapshot, after: Snapshot, deals: list[dict]) -> None:
        for label, snapshot in (("before", before), ("after", after)):
            prefix = directory / f"batch-{offset + 1:05d}-{label}"
            prefix.with_suffix(".csv").write_text(snapshot.portfolio_csv, encoding="utf-8", newline="")
            with prefix.with_suffix(".json").open("w", encoding="utf-8") as stream:
                json.dump(snapshot.response, stream, ensure_ascii=False, allow_nan=False)
        records = []
        for deal in deals:
            deal_id = deal["deal_id"]
            payments = {}
            for label, snapshot in (("before", before), ("after", after)):
                schedule = snapshot.schedules.get(deal_id)
                payments[label] = schedule.to_dict() if schedule else None
            records.append((run_id, int(deal_id), json.dumps(deal), json.dumps(payments)))
        with self.connect() as db:
            db.executemany("INSERT INTO deals VALUES (?, ?, ?, ?)", records)
            db.execute("UPDATE runs SET processed = ? WHERE id = ?", (offset + len(deals), run_id))
