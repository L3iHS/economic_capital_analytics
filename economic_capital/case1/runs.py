"""Store completed batches and serve saved portfolio runs by ID."""
from contextlib import closing, contextmanager
from dataclasses import replace
from datetime import date
from decimal import Decimal
import json
import logging
from pathlib import Path
import sqlite3
from threading import Lock
from uuid import uuid4

from ..valuation.market_curves import MarketDataError, MarketSnapshotUnavailable, load_market_snapshot, market_buckets
from .comparison import Snapshot, compare_batches
from .history import curve_record, history_point, restore_curve, restore_schedule, series_key
from .payment_overview import PaymentOverview

LOGGER = logging.getLogger(__name__)


class RunStore:
    def __init__(self, directory: Path):
        self.directory = directory
        self.overview_lock = Lock()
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
                CREATE TABLE IF NOT EXISTS payment_overviews (
                    run_id TEXT PRIMARY KEY, overview TEXT NOT NULL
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
                   and "snapshots" not in parameters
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

    def recent(self, limit: int, offset: int) -> list[dict]:
        with self.connect() as db:
            return [
                {**dict(row), "parameters": json.loads(row["parameters"])}
                for row in db.execute("""
                    SELECT id, status, parameters FROM runs ORDER BY rowid DESC LIMIT ? OFFSET ?
                """, (limit, offset))
            ]

    def portfolio_ids(self) -> list[str]:
        with self.connect() as db:
            return [row["portfolio"] for row in db.execute("""
                SELECT DISTINCT json_extract(parameters, '$.portfolio_id') AS portfolio
                FROM runs
                WHERE portfolio IS NOT NULL
                ORDER BY portfolio
            """)]

    def portfolio_history(self, portfolio_id: str) -> list[dict]:
        with self.connect() as db:
            rows = db.execute("""
                SELECT id, status, summary, parameters FROM runs WHERE status IN ('completed', 'failed')
                    AND json_extract(parameters, '$.portfolio_id') = ?
                    AND json_extract(parameters, '$.snapshots') IS NULL
                ORDER BY rowid DESC
            """, (portfolio_id,)).fetchall()
        series = {}
        unavailable: dict[tuple[str, str], set[str]] = {}
        for row in rows:
            parameters = json.loads(row["parameters"])
            if row["status"] == "failed":
                custom = parameters.get("custom_scenario")
                suffix = f"custom-{custom['scenario_id']}-v{custom['version']}" if custom else ""
                dates = unavailable.setdefault((parameters["valuation"], suffix), set())
                dates.update((parameters["before_date"], parameters["after_date"]))
                continue
            summary = json.loads(row["summary"])
            key = summary.get("history_series")
            if key is None:
                continue
            source = summary.get("market") or summary["curve_source"]
            group = series.setdefault(key, {
                "id": key, "currency": summary["currency"], "scenarios": source["scenarios"],
                "scenario_version": source.get("scenario_version"), "points": {},
            })
            for period in ("before", "after"):
                point = history_point(row["id"], summary, period)
                group["points"].setdefault(point["report_date"], point)
        for group in series.values():
            points = group["points"]
            custom = next((k for k in group["scenarios"] if k.startswith("custom-")), "")
            failed_dates = unavailable.get((group["id"].split(":", 1)[0], custom), set())
            group["missing_dates"] = sorted(failed_dates - points.keys())
            group["points"] = [points[day] for day in sorted(points)]
        return list(series.values())

    def snapshot_batches(self, before: dict, before_period: str, after: dict, after_period: str, batch_size: int):
        sources = ((before["summary"], before_period), (after["summary"], after_period))
        last_deal_id = 0
        offset = 0
        while True:
            with self.connect() as db:
                rows = db.execute("""
                    WITH ids AS (
                        SELECT deal_id FROM deals WHERE run_id = ? AND deal_id > ?
                        UNION
                        SELECT deal_id FROM deals WHERE run_id = ? AND deal_id > ?
                        ORDER BY deal_id LIMIT ?
                    )
                    SELECT ids.deal_id, json_extract(old.payments, ?) AS before,
                           json_extract(new.payments, ?) AS after
                    FROM ids LEFT JOIN deals AS old ON old.run_id = ? AND old.deal_id = ids.deal_id
                             LEFT JOIN deals AS new ON new.run_id = ? AND new.deal_id = ids.deal_id
                    ORDER BY ids.deal_id
                """, (before["id"], last_deal_id, after["id"], last_deal_id, batch_size,
                      f"$.{before_period}", f"$.{after_period}", before["id"], after["id"])).fetchall()
            if not rows:
                return
            last_deal_id = rows[-1]["deal_id"]
            active = [row for row in rows if row["before"] is not None or row["after"] is not None]
            if not active:
                continue
            sides = []
            for key, (summary, period) in zip(("before", "after"), sources):
                records = [json.loads(row[key]) for row in active if row[key] is not None]
                schedules = (restore_schedule(record) for record in records)
                npv = None
                if (summary.get("market") or {}).get("valuation_source") == "team1":
                    npv = {record["deal_id"]: record["npv"] for record in records}
                sides.append(Snapshot(date.fromisoformat(summary[f"report_date_{period}"]), "",
                                      {"cashflows_generated": summary[f"cashflow_rows_{period}"] if offset == 0 else 0},
                                      {schedule.deal_id: schedule for schedule in schedules}, npv))
            yield offset, sides[0], sides[1]
            offset += len(active)

    def snapshot_curves(self, run_id: str, period: str):
        records = json.loads((self.directory / run_id / "valuation-curves.json").read_text(encoding="utf-8"))
        return {record["id"]: restore_curve(record) for record in records[period]}

    def snapshot_deal_count(self, before: str, before_period: str, after: str, after_period: str) -> int:
        with self.connect() as db:
            return db.execute("""
                SELECT COUNT(DISTINCT deal_id) FROM deals
                WHERE (run_id = ? AND json_extract(payments, ?) IS NOT NULL)
                   OR (run_id = ? AND json_extract(payments, ?) IS NOT NULL)
            """, (before, f"$.{before_period}", after, f"$.{after_period}")).fetchone()[0]

    def find_comparison(self, refs: dict) -> str | None:
        with self.connect() as db:
            row = db.execute("""
                SELECT id FROM runs WHERE status IN ('running', 'completed')
                    AND json_extract(parameters, '$.snapshots') = ?
                ORDER BY rowid DESC LIMIT 1
            """, (json.dumps(refs, separators=(",", ":")),)).fetchone()
        return row["id"] if row else None

    def deals(self, run_id: str, offset: int, limit: int) -> list[dict]:
        with self.connect() as db:
            rows = db.execute("""
                SELECT summary FROM deals WHERE run_id = ? ORDER BY deal_id LIMIT ? OFFSET ?
            """, (run_id, limit, offset)).fetchall()
        return [json.loads(row["summary"]) for row in rows]

    def deal_summary(self, run_id: str, deal_id: int) -> dict | None:
        with self.connect() as db:
            row = db.execute("SELECT summary FROM deals WHERE run_id = ? AND deal_id = ?",
                             (run_id, deal_id)).fetchone()
        return json.loads(row["summary"]) if row else None

    def deal(self, run_id: str, deal_id: int) -> dict | None:
        with self.connect() as db:
            row = db.execute("""
                SELECT summary, payments FROM deals WHERE run_id = ? AND deal_id = ?
            """, (run_id, deal_id)).fetchone()
        if row is None:
            return None
        return {"summary": json.loads(row["summary"]), "payments": json.loads(row["payments"])}

    def deal_payments(self, run_id: str, deal_id: int, period: str, offset: int, limit: int | None) -> dict | None:
        with self.connect() as db:
            row = db.execute("""
                SELECT summary, json_extract(payments, ?) AS schedule
                FROM deals WHERE run_id = ? AND deal_id = ?
            """, (f"$.{period}", run_id, deal_id)).fetchone()
        if row is None:
            return None
        schedule = json.loads(row["schedule"]) if row["schedule"] is not None else None
        rows = schedule["payments"] if schedule else []
        end = offset + limit if limit is not None else None
        return {"summary": json.loads(row["summary"]), "closed": schedule is None,
                "currency": schedule["currency"] if schedule else None, "total": len(rows),
                "items": rows[offset:end]}

    def _saved_overviews(self, run: dict) -> dict[str, PaymentOverview]:
        # Never fetch current quotes to rebuild an archived payment breakdown.
        directory = self.directory / run["id"]
        grids = {}
        if run["summary"].get("market"):
            if (directory / "valuation-curves.json").exists():
                saved = json.loads((directory / "valuation-curves.json").read_text(encoding="utf-8"))
                grids = {period: restore_curve(records[0]).buckets for period, records in saved.items()}
            elif (directory / "curves.json").exists():
                sources = json.loads((directory / "curves.json").read_text(encoding="utf-8"))
                for period, source in sources.items():
                    base = next(c for c in source["curves"] if c["scenario"] == "Baseline")
                    grids[period] = market_buckets((Decimal(str(p["tenor"])) for p in base["points"]),
                                                   date.fromisoformat(source["curve_date"]))
        return {key: PaymentOverview(date.fromisoformat(run["parameters"][f"{key}_date"]), grids.get(key, ()))
                for key in ("before", "after")}

    def _cached_overview(self, run: dict, period: str) -> dict | None:
        with self.connect() as db:
            row = db.execute("SELECT overview FROM payment_overviews WHERE run_id = ?", (run["id"],)).fetchone()
        if row:
            result = json.loads(row["overview"])[period]
            if not run["summary"].get("market") or all("terms" in item for item in result["currencies"]):
                return result
        return None

    def payment_overview(self, run: dict, period: str, *, save_cache: bool = True) -> dict:
        run_id = run["id"]
        cached = self._cached_overview(run, period)
        if cached is not None:
            return cached

        # Legacy runs have schedules but no precomputed overview. Backfill once per run.
        with self.overview_lock:
            cached = self._cached_overview(run, period)
            if cached is not None:
                return cached
            overviews = self._saved_overviews(run)
            last_deal_id = 0
            while True:
                # Release the read lock before decoding schedules so new runs can persist their batches.
                with self.connect() as db:
                    rows = db.execute("""
                        SELECT deal_id, payments FROM deals WHERE run_id = ? AND deal_id > ?
                        ORDER BY deal_id LIMIT 100
                    """, (run_id, last_deal_id)).fetchall()
                if not rows:
                    break
                for row in rows:
                    for key, schedule in json.loads(row["payments"]).items():
                        if schedule is None:
                            continue
                        for payment in schedule["payments"]:
                            overviews[key].add(schedule["currency"], date.fromisoformat(payment["date"]),
                                               Decimal(payment["principal"]), Decimal(payment["interest"]))
                last_deal_id = rows[-1]["deal_id"]
            if not save_cache:
                return overviews[period].to_dict(run["summary"]["currency"])
            with self.connect() as db:
                result = self._save_overviews(db, run_id, overviews, run["summary"]["currency"])
            return result[period]

    @staticmethod
    def _save_overviews(db, run_id: str, overviews: dict[str, PaymentOverview], currency: str) -> dict:
        result = {key: overview.to_dict(currency) for key, overview in overviews.items()}
        db.execute("INSERT INTO payment_overviews (run_id, overview) VALUES (?, ?) "
                   "ON CONFLICT(run_id) DO UPDATE SET overview=excluded.overview",
                   (run_id, json.dumps(result)))
        return result

    def calculate(self, run_id: str, *, valuation: str = "flat", curve_url: str = "",
                  curve_timeout: float = 390, curve_source: dict | None = None, revision=None,
                  portfolio_id: str | None = None, saved_sources: tuple | None = None, **options) -> None:
        try:
            directory = self.directory / run_id
            directory.mkdir()
            metadata = {}
            if saved_sources:
                before_run, before_period, after_run, after_period = saved_sources
                before_curves = self.snapshot_curves(before_run["id"], before_period)
                after_curves = self.snapshot_curves(after_run["id"], after_period)
                options["curves"] = {key: (curve, after_curves[key]) for key, curve in before_curves.items()}
                options["saved_batches"] = self.snapshot_batches(
                    before_run, before_period, after_run, after_period, options["batch_size"],
                )
                before_market = before_run["summary"].get("market")
                if before_market:
                    metadata = {
                        **before_market,
                        "source_before": before_market[f"source_{before_period}"],
                        "source_after": after_run["summary"]["market"][f"source_{after_period}"],
                    }
                else:
                    curve_source = before_run["summary"]["curve_source"]
            elif valuation == "team2":
                after = load_market_snapshot(curve_url, options["after_date"], timeout=curve_timeout)
                before = load_market_snapshot(curve_url, options["before_date"], timeout=curve_timeout,
                                              scenario_version=after.source["scenario_version"])
                with (directory / "curves.json").open("w", encoding="utf-8") as stream:
                    json.dump({"before": before.source, "after": after.source}, stream, default=str)
                options["curves"] = {
                    old.id: (replace(old, method="linear_df"), replace(new, method="linear_df"))
                    for old, new in zip(before.curves, after.curves, strict=True)
                }
                options["market_version"] = after.source["scenario_version"]
                metadata = {
                    "source_before": {key: before.source[key] for key in ("curve_date", "quote_time")},
                    "source_after": {key: after.source[key] for key in ("curve_date", "quote_time")},
                    "scenario_version": after.source["scenario_version"],
                    "valuation_source": "team1",
                    "scenarios": {curve.id: curve.name for curve in after.curves},
                }
                if revision is not None:
                    custom = revision.curve()
                    options["curves"][custom.id] = (custom, custom)
                    options["revision"] = revision
                    metadata["scenarios"][custom.id] = custom.name
                    metadata["custom_scenario"] = revision.model_dump(mode="json")
                with self.connect() as db:
                    db.execute("UPDATE runs SET phase = 'calculating' WHERE id = ?", (run_id,))
            baseline = next(iter(options["curves"].values())) if metadata else None
            overviews = {key: PaymentOverview(options[f"{key}_date"], baseline[i].buckets if baseline else ())
                         for i, key in enumerate(("before", "after"))}

            def save_batch(offset: int, before: Snapshot, after: Snapshot, deals: list[dict]) -> None:
                self._save_batch(run_id, directory, offset, before, after, deals, save_inputs=not saved_sources)
                for key, snapshot in (("before", before), ("after", after)):
                    for schedule in snapshot.schedules.values():
                        for payment in schedule.rows:
                            overviews[key].add(schedule.currency, payment.date, payment.principal, payment.interest)

            summary = compare_batches(**options, save_batch=save_batch)
            if metadata:
                summary["market"] = metadata
            if curve_source:
                summary["curve_source"] = curve_source
            if portfolio_id or revision is not None:
                curves = {period: [curve_record(pair[index]) for pair in options["curves"].values()]
                          for index, period in enumerate(("before", "after"))}
                if portfolio_id:
                    summary["history_series"] = series_key(summary, curves)
                (directory / "valuation-curves.json").write_text(json.dumps(curves), encoding="utf-8")
            with self.connect() as db:
                self._save_overviews(db, run_id, overviews, summary["currency"])
                db.execute("UPDATE runs SET status = 'completed', summary = ?, phase = NULL WHERE id = ?",
                           (json.dumps(summary), run_id))
        except Exception as error:
            LOGGER.exception("Portfolio run %s failed", run_id)
            message = (str(error) if isinstance(error, (ValueError, MarketDataError, MarketSnapshotUnavailable))
                       else "Ошибка выполнения расчёта.")
            with self.connect() as db:
                db.execute("UPDATE runs SET status = 'failed', error = ?, phase = NULL WHERE id = ?", (message, run_id))

    def _save_batch(self, run_id: str, directory: Path, offset: int,
                    before: Snapshot, after: Snapshot, deals: list[dict], *, save_inputs: bool = True) -> None:
        if save_inputs:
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
                record = schedule.to_dict() if schedule else None
                if record is not None and snapshot.npv is not None:
                    record["npv"] = snapshot.npv[deal_id]
                payments[label] = record
            records.append((run_id, int(deal_id), json.dumps(deal), json.dumps(payments)))
        with self.connect() as db:
            db.executemany("INSERT INTO deals VALUES (?, ?, ?, ?)", records)
            db.execute("UPDATE runs SET processed = ? WHERE id = ?", (offset + len(deals), run_id))
