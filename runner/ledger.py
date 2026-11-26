"""Local SQLite storage for rehearsal plans and terminal request evidence."""

from collections.abc import Iterable
from contextlib import closing
from pathlib import Path
import sqlite3

from runner.evidence import RequestObservation, RequestOutcome, reconcile_requests
from runner.profiles import ClientSettings
from runner.workload import WorkloadPlan


SCHEMA_VERSION = 1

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
                connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
            elif version != SCHEMA_VERSION:
                raise ValueError(f"unsupported evidence ledger version: {version}")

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

    def finish_run(self, run_id: str, observations: Iterable[RequestObservation]) -> None:
        """Finalize request evidence atomically, retaining missing observations."""
        with closing(self._connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            run = connection.execute("SELECT state FROM runs WHERE run_id = ?", (run_id,)).fetchone()
            if run is None:
                raise KeyError(run_id)
            rows = connection.execute(
                """SELECT request_id, outcome, http_status, error_kind FROM requests
                   WHERE run_id = ? ORDER BY position""",
                (run_id,),
            ).fetchall()
            resolved = reconcile_requests((row["request_id"] for row in rows), observations)
            if run["state"] == "completed":
                stored = tuple(
                    RequestObservation(
                        row["request_id"], RequestOutcome(row["outcome"]),
                        row["http_status"], row["error_kind"],
                    )
                    for row in rows
                )
                if stored != resolved:
                    raise ValueError(f"run already finalized with different evidence: {run_id}")
                return

            connection.executemany(
                """UPDATE requests SET outcome = ?, http_status = ?, error_kind = ?
                   WHERE run_id = ? AND request_id = ?""",
                (
                    (observation.outcome.value, observation.http_status, observation.error_kind,
                     run_id, observation.request_id)
                    for observation in resolved
                ),
            )
            connection.execute("UPDATE runs SET state = 'completed' WHERE run_id = ?", (run_id,))

    def read_run(self, run_id: str) -> dict:
        """Read a consistent internal snapshot for evidence consumers."""
        with closing(self._connect()) as connection, connection:
            connection.execute("BEGIN")
            run = connection.execute("SELECT * FROM runs WHERE run_id = ?", (run_id,)).fetchone()
            if run is None:
                raise KeyError(run_id)
            requests = connection.execute(
                """SELECT request_id, offered_offset_ms, planned_duration_ms, outcome,
                          http_status, error_kind FROM requests
                   WHERE run_id = ? ORDER BY position""",
                (run_id,),
            ).fetchall()
            return dict(run) | {"seed": int(run["seed"]), "requests": [dict(row) for row in requests]}
