"""Read-only v1 API over evidence files. Starting runs is B's job and is not wired yet."""

import json
import logging
import os
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse
from pydantic import ValidationError

from .models import ApiError, Results, RunList, RunRecord, RunSummary

log = logging.getLogger("dr_doom_api")
ROOT = Path(__file__).resolve().parents[2]
DEFAULT_RUNS = ROOT / "runner" / "fixtures"
DEFAULT_RESULTS = ROOT / "contracts" / "fixtures" / "results.synthetic.json"


def _load_runs(runs_dir: Path) -> dict[str, RunRecord]:
    runs = {}
    for path in sorted(runs_dir.glob("run-record*.json")):
        raw = path.read_text()
        run = RunRecord.model_validate_json(raw)
        unknown = _unknown_keys(json.loads(raw), run.model_dump(mode="json"))
        if unknown:
            log.warning("%s: ignored unknown fields %s", path.name, sorted(unknown))
        runs[run.run_id] = run
    return runs


def _unknown_keys(raw, known, prefix="") -> set[str]:
    if isinstance(raw, dict) and isinstance(known, dict):
        out = {prefix + k for k in raw.keys() - known.keys()}
        for k in raw.keys() & known.keys():
            out |= _unknown_keys(raw[k], known[k], f"{prefix}{k}.")
        return out
    if isinstance(raw, list) and isinstance(known, list):
        return set().union(*(_unknown_keys(r, k, prefix) for r, k in zip(raw, known)))
    return set()


def create_app(runs_dir: Path | None = None, results_file: Path | None = None) -> FastAPI:
    runs_dir = runs_dir or Path(os.environ.get("DR_DOOM_RUNS_DIR", DEFAULT_RUNS))
    results_file = results_file or Path(os.environ.get("DR_DOOM_RESULTS_FILE", DEFAULT_RESULTS))
    app = FastAPI(title="Dr Doom API", version="1")

    def error(status: int, code: str, detail: str) -> JSONResponse:
        return JSONResponse(status_code=status, content=ApiError(error=code, detail=detail).model_dump())

    @app.exception_handler(HTTPException)
    async def http_error(_, exc: HTTPException):
        return error(exc.status_code, str(exc.detail), str(exc.detail))

    @app.exception_handler(ValidationError)
    async def bad_evidence(_, exc: ValidationError):
        # Invalid evidence is an error, never an empty or successful result.
        return error(500, "invalid_evidence", str(exc.errors()[:3]))

    @app.get("/health")
    def health() -> dict:
        return {"status": "ok"}

    @app.get("/api/v1/runs", response_model=RunList)
    def list_runs() -> RunList:
        return RunList(runs=[RunSummary.of(r) for r in _load_runs(runs_dir).values()])

    @app.get("/api/v1/runs/{run_id}", response_model=RunRecord)
    def get_run(run_id: str) -> RunRecord:
        run = _load_runs(runs_dir).get(run_id)
        if run is None:
            raise HTTPException(404, "run_not_found")
        return run

    @app.get("/api/v1/results", response_model=Results)
    def get_results() -> Results:
        if not results_file.is_file():
            raise HTTPException(404, "results_unavailable")
        return Results.model_validate(json.loads(results_file.read_text()))

    @app.post("/api/v1/runs")
    def start_run():
        raise HTTPException(501, "start_not_wired")

    return app


app = create_app()
