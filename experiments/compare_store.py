"""Campaign directory for `doom compare`: everything a run or a report needs, on disk."""

import json
import os
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, fields
from pathlib import Path

CAMPAIGN_FILE = "campaign.json"
BATCH_DIR = "batches"
RESULTS_FILE = "results.jsonl"


@dataclass(frozen=True)
class Campaign:
    protocol: str
    environment: str
    profile: str
    image: str
    image_digest: str
    experiment_id: int | None = None


def ledger_path(root: Path) -> Path:
    return Path(root) / "ledger.sqlite"


def outbox_path(root: Path) -> Path:
    return Path(root) / "conversions.outbox.jsonl"


def _write_new(path: Path, payload: Mapping[str, object]) -> None:
    """Write atomically and refuse to replace an existing file."""
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    try:
        os.link(tmp, path)  # fails if path exists, unlike os.replace
    finally:
        tmp.unlink()


def read_campaign(root: Path) -> Campaign:
    data = json.loads((Path(root) / CAMPAIGN_FILE).read_text(encoding="utf-8"))
    # Older campaign files remain readable, but cannot resume under a claimed experiment.
    data.setdefault("experiment_id", None)
    return Campaign(**{field.name: data[field.name] for field in fields(Campaign)})


def open_campaign(root: Path, campaign: Campaign) -> Campaign:
    """Create the campaign on first use; on resume every field must match."""
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    if not (root / CAMPAIGN_FILE).exists():
        _write_new(root / CAMPAIGN_FILE, asdict(campaign))
        return campaign
    recorded = read_campaign(root)
    for field in fields(Campaign):
        if getattr(recorded, field.name) != getattr(campaign, field.name):
            raise ValueError(
                f"campaign mismatch: {field.name} is {getattr(recorded, field.name)!r} in {root}, "
                f"not {getattr(campaign, field.name)!r}; start a new campaign directory"
            )
    return recorded


def _batch_files(root: Path) -> list[Path]:
    return sorted((Path(root) / BATCH_DIR).glob("[0-9][0-9][0-9][0-9].json"))


def write_batch(root: Path, protocol_id: str, runs: Sequence[tuple[str, int]]) -> Path:
    """Persist a frozen batch before launch, so its seeds count as used whatever happens next."""
    directory = Path(root) / BATCH_DIR
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{len(_batch_files(root)) + 1:04d}.json"
    _write_new(path, {
        "protocol": protocol_id,
        "runs": [{"run_id": run_id, "seed": seed} for run_id, seed in runs],
    })
    return path


def used_seeds(root: Path) -> frozenset[int]:
    return frozenset(
        int(run["seed"])
        for path in _batch_files(root)
        for run in json.loads(path.read_text(encoding="utf-8"))["runs"]
    )


def _drop_partial_tail(path: Path) -> None:
    """Remove a final line cut short by a crash, so the next append starts on a clean line."""
    if not path.exists():
        return
    data = path.read_bytes()
    if data and not data.endswith(b"\n"):
        with path.open("r+b") as handle:
            handle.truncate(data.rfind(b"\n") + 1)


def append_result(root: Path, row: Mapping[str, object]) -> None:
    line = json.dumps(dict(row), sort_keys=True) + "\n"
    _drop_partial_tail(Path(root) / RESULTS_FILE)
    with (Path(root) / RESULTS_FILE).open("a", encoding="utf-8") as handle:
        handle.write(line)
        handle.flush()
        os.fsync(handle.fileno())


def read_results(root: Path) -> tuple[dict, ...]:
    """A truncated final line (crash mid-write) is ignored; any other bad line is an error."""
    path = Path(root) / RESULTS_FILE
    if not path.exists():
        return ()
    lines = path.read_text(encoding="utf-8").splitlines()
    rows = []
    for number, line in enumerate(lines, start=1):
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            if number == len(lines):
                break
            raise ValueError(f"{RESULTS_FILE} line {number} is not valid JSON") from None
    return tuple(rows)
