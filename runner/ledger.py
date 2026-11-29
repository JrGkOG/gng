"""Local SQLite storage for rehearsal plans and terminal request evidence."""

from collections.abc import Iterable
from contextlib import closing
from dataclasses import asdict, dataclass
import json
from pathlib import Path
import sqlite3

from runner.evidence import PodObservation, RequestObservation, RequestOutcome, reconcile_requests
from runner.profiles import ClientSettings
from runner.rollout import RolloutTiming
from runner.workload import WorkloadPlan


SCHEMA_VERSION = 5
RECEIPT_COLUMNS = {
    "zero_dropped_requests": "conversion_receipt",
    "handoff_within_60_seconds": "handoff_receipt",
}

CREATE_RUNS = """
CREATE TABLE runs (
    run_id TEXT PRIMARY KEY NOT NULL,
    profile TEXT NOT NULL,
    seed TEXT NOT NULL,
    concurrency INTEGER NOT NULL,
    max_connections INTEGER NOT NULL,
    max_keepalive_connections INTEGER NOT NULL,
    timeout_ms INTEGER NOT NULL,
    planned_rollout_offset_ms INTEGER NOT NULL,
    state TEXT NOT NULL CHECK (state IN ('running', 'completed'))
)
"""

CREATE_REQUESTS = """
CREATE TABLE requests (
    run_id TEXT NOT NULL REFERENCES runs(run_id),
    position INTEGER NOT NULL,
    request_id TEXT NOT NULL,
    offered_offset_ms INTEGER NOT NULL,
    planned_duration_ms INTEGER NOT NULL,
    outcome TEXT CHECK (outcome IN ('completed', 'failed', 'unobserved')),
    http_status INTEGER,
    error_kind TEXT,
    PRIMARY KEY (run_id, request_id),
    UNIQUE (run_id, position)
)
"""


CREATE_EVENTS = """
CREATE TABLE pod_events (
    run_id TEXT NOT NULL REFERENCES runs(run_id),
    position INTEGER NOT NULL,
    pod_uid TEXT NOT NULL,
    kind TEXT NOT NULL,
    offset_ms INTEGER NOT NULL CHECK (offset_ms >= 0),
    applied_mode TEXT,
    PRIMARY KEY (run_id, position)
)
"""

CREATE_TIMINGS = """
CREATE TABLE rollout_timings (
    run_id TEXT PRIMARY KEY NOT NULL REFERENCES runs(run_id),
    patch_ack_offset_ms INTEGER NOT NULL CHECK (patch_ack_offset_ms >= 0),
    deployment_complete_offset_ms INTEGER CHECK (deployment_complete_offset_ms >= patch_ack_offset_ms),
    guardrail_complete_offset_ms INTEGER CHECK (guardrail_complete_offset_ms >= patch_ack_offset_ms)
)
"""


@dataclass(frozen=True)
class ConversionReceipt:
    event_id: str
    status: str
    attempts: int
    last_error: str | None


class EvidenceLedger:
    """Open short-lived connections so independent lanes can share one file."""

    def __init__(self, path: Path) -> None:
        if str(path) == ":memory:":
            raise ValueError("the evidence ledger requires a persistent file")
        self.path = path
        with closing(self._connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            version = connection.execute("PRAGMA user_version").fetchone()[0]
            if version == 0:
                connection.execute(CREATE_RUNS)
                connection.execute(CREATE_REQUESTS)
            if version not in range(SCHEMA_VERSION + 1):
                raise ValueError(f"unsupported evidence ledger version: {version}")
            if version in (0, 1):
                connection.execute(CREATE_EVENTS)
                connection.execute(CREATE_TIMINGS)
            if version < 3:
                connection.execute("ALTER TABLE requests ADD COLUMN sent_offset_ms INTEGER")
                connection.execute("ALTER TABLE requests ADD COLUMN finished_offset_ms INTEGER")
            if version < 4:
                connection.execute("ALTER TABLE runs ADD COLUMN conversion_receipt TEXT")
            if version < 5:
                connection.execute("ALTER TABLE runs ADD COLUMN handoff_receipt TEXT")
                connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path, timeout=5.0)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    def start_run(self, run_id: str, plan: WorkloadPlan, client: ClientSettings) -> None:
        """Store the run and all intended requests in one transaction."""
        if not isinstance(run_id, str) or not run_id:
            raise ValueError("run_id must be nonempty")
        if not plan.requests:
            raise ValueError("a run must offer at least one request")
        with closing(self._connect()) as connection, connection:
            connection.execute(
                """INSERT INTO runs (
                    run_id, profile, seed, concurrency, max_connections,
                    max_keepalive_connections, timeout_ms, planned_rollout_offset_ms, state
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'running')""",
                (
                    run_id, plan.profile.value, str(plan.seed), client.concurrency,
                    client.max_connections, client.max_keepalive_connections,
                    client.timeout_ms, plan.rollout_offset_ms,
                ),
            )
            connection.executemany(
                """INSERT INTO requests (
                    run_id, position, request_id, offered_offset_ms, planned_duration_ms
                ) VALUES (?, ?, ?, ?, ?)""",
                (
                    (run_id, position, request.request_id, request.offered_offset_ms, request.duration_ms)
                    for position, request in enumerate(plan.requests)
                ),
            )

    def finish_run(
        self,
        run_id: str,
        observations: Iterable[RequestObservation],
        *,
        pod_events: Iterable[PodObservation] = (),
        timing: RolloutTiming | None = None,
    ) -> None:
        """Finalize request, pod, and rollout evidence in the same transaction."""
        event_rows = tuple(
            (event.pod_uid, event.kind, event.offset_ms, event.applied_mode)
            for event in pod_events
        )
        timing_row = (
            (timing.patch_ack_offset_ms, timing.deployment_complete_offset_ms,
             timing.guardrail_complete_offset_ms)
            if timing is not None else None
        )
        with closing(self._connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            run = connection.execute("SELECT state FROM runs WHERE run_id = ?", (run_id,)).fetchone()
            if run is None:
                raise KeyError(run_id)
            rows = connection.execute(
                """SELECT request_id, outcome, http_status, error_kind,
                          sent_offset_ms, finished_offset_ms FROM requests
                   WHERE run_id = ? ORDER BY position""",
                (run_id,),
            ).fetchall()
            resolved = reconcile_requests((row["request_id"] for row in rows), observations)
            if run["state"] == "completed":
                stored = tuple(
                    RequestObservation(
                        row["request_id"], RequestOutcome(row["outcome"]),
                        row["http_status"], row["error_kind"],
                        row["sent_offset_ms"], row["finished_offset_ms"],
                    )
                    for row in rows
                )
                saved_events = connection.execute(
                    """SELECT pod_uid, kind, offset_ms, applied_mode FROM pod_events
                       WHERE run_id = ? ORDER BY position""",
                    (run_id,),
                ).fetchall()
                saved_timing = connection.execute(
                    """SELECT patch_ack_offset_ms, deployment_complete_offset_ms,
                              guardrail_complete_offset_ms FROM rollout_timings WHERE run_id = ?""",
                    (run_id,),
                ).fetchone()
                if (
                    stored != resolved
                    or tuple(map(tuple, saved_events)) != event_rows
                    or (tuple(saved_timing) if saved_timing is not None else None) != timing_row
                ):
                    raise ValueError(f"run already finalized with different evidence: {run_id}")
                return

            connection.executemany(
                """UPDATE requests SET outcome = ?, http_status = ?, error_kind = ?,
                       sent_offset_ms = ?, finished_offset_ms = ?
                   WHERE run_id = ? AND request_id = ?""",
                (
                    (observation.outcome.value, observation.http_status, observation.error_kind,
                     observation.sent_offset_ms, observation.finished_offset_ms,
                     run_id, observation.request_id)
                    for observation in resolved
                ),
            )
            connection.executemany(
                """INSERT INTO pod_events (run_id, position, pod_uid, kind, offset_ms, applied_mode)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                ((run_id, position, *row) for position, row in enumerate(event_rows)),
            )
            if timing_row is not None:
                connection.execute(
                    """INSERT INTO rollout_timings (
                           run_id, patch_ack_offset_ms, deployment_complete_offset_ms,
                           guardrail_complete_offset_ms
                       ) VALUES (?, ?, ?, ?)""",
                    (run_id, *timing_row),
                )
            connection.execute("UPDATE runs SET state = 'completed' WHERE run_id = ?", (run_id,))

    def record_conversion(
        self, run_id: str, receipt: ConversionReceipt, event: str = "zero_dropped_requests",
    ) -> None:
        """Save the last observed publisher disposition for one event of a completed run."""
        column = RECEIPT_COLUMNS.get(event)
        if column is None:
            raise ValueError(f"no receipt column for event: {event}")
        with closing(self._connect()) as connection, connection:
            updated = connection.execute(
                f"UPDATE runs SET {column} = ? WHERE run_id = ? AND state = 'completed'",
                (json.dumps(asdict(receipt), sort_keys=True), run_id),
            )
            if updated.rowcount != 1:
                raise ValueError(f"cannot record a conversion for an unfinished or unknown run: {run_id}")

    def read_run(self, run_id: str) -> dict:
        """Read a consistent internal snapshot for evidence consumers."""
        with closing(self._connect()) as connection, connection:
            connection.execute("BEGIN")
            run = connection.execute("SELECT * FROM runs WHERE run_id = ?", (run_id,)).fetchone()
            if run is None:
                raise KeyError(run_id)
            requests = connection.execute(
                """SELECT request_id, offered_offset_ms, planned_duration_ms, outcome,
                          http_status, error_kind, sent_offset_ms, finished_offset_ms FROM requests
                   WHERE run_id = ? ORDER BY position""",
                (run_id,),
            ).fetchall()
            pod_events = connection.execute(
                """SELECT pod_uid, kind, offset_ms, applied_mode FROM pod_events
                   WHERE run_id = ? ORDER BY position""",
                (run_id,),
            ).fetchall()
            timing = connection.execute(
                """SELECT patch_ack_offset_ms, deployment_complete_offset_ms,
                          guardrail_complete_offset_ms FROM rollout_timings WHERE run_id = ?""",
                (run_id,),
            ).fetchone()
            return dict(run) | {
                "seed": int(run["seed"]),
                "conversion_receipt": (
                    json.loads(run["conversion_receipt"]) if run["conversion_receipt"] else None
                ),
                "handoff_receipt": (
                    json.loads(run["handoff_receipt"]) if run["handoff_receipt"] else None
                ),
                "requests": [dict(row) for row in requests],
                "pod_events": [dict(row) for row in pod_events],
                "rollout_timing": dict(timing) if timing is not None else None,
            }
