"""listings.json: every listing the plugin has seen, with its status history.

Writes are atomic (temp file + rename) so an interrupted run never corrupts the store.
"""
from __future__ import annotations

import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

SCHEMA_VERSION = 1

STATUSES = {
    "candidate",         # seen on a result page, passed the result-page filter, not opened yet
    "plus_only",         # only MieterPlus members can contact it for now; retried when the window ends
    "rejected",          # hard filter or triage said no (see history reason)
    "filtered",          # passed the hard filter, waiting for triage
    "triaged",           # passed Haiku triage
    "unsure",            # triage could not decide; goes to scoring with a flag
    "scored",            # phase 3
    "ready_for_review",  # phase 3
    "liked", "disliked", "waiting_exclusive",  # phase 4
    "applied", "apply_failed",                 # phase 5
    "inactive",          # removed / deactivated
    "error",             # page could not be read
}
# Once a listing reaches one of these, a new search run must not reset it.
FINAL = {"liked", "disliked", "waiting_exclusive", "applied", "apply_failed"}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Store:
    def __init__(self, path: Path | str):
        self.path = Path(path)
        if self.path.exists():
            self.data = json.loads(self.path.read_text(encoding="utf-8"))
        else:
            self.data = {"schema_version": SCHEMA_VERSION, "listings": {}}
        if self.data.get("schema_version") != SCHEMA_VERSION:
            raise ValueError(f"unsupported listings.json schema {self.data.get('schema_version')}")

    @property
    def listings(self) -> dict:
        return self.data["listings"]

    def seen(self, listing_id: str) -> bool:
        return str(listing_id) in self.listings

    def get(self, listing_id: str) -> Optional[dict]:
        return self.listings.get(str(listing_id))

    def upsert(self, record: dict) -> dict:
        """Insert or refresh listing data, keeping status and history."""
        lid = str(record["id"])
        existing = self.listings.get(lid)
        if existing:
            keep = {k: existing[k] for k in ("status", "history", "first_seen", "triage", "filter") if k in existing}
            # Coordinates only appear on result pages; an expose record must not erase them.
            keep.update({k: existing[k] for k in ("lat", "lon", "address", "prerank")
                         if record.get(k) is None and existing.get(k) is not None})
            existing.clear()
            existing.update(record, **keep)
            return existing
        record = dict(record, first_seen=_now(), history=[])
        self.listings[lid] = record
        return record

    def set_status(self, listing_id: str, status: str, reason: Optional[str] = None, force: bool = False) -> bool:
        if status not in STATUSES:
            raise ValueError(f"unknown status {status!r}")
        entry = self.listings[str(listing_id)]
        if not force and entry.get("status") in FINAL and status not in FINAL:
            return False
        entry["status"] = status
        entry.setdefault("history", []).append({"status": status, "at": _now(), "reason": reason})
        return True

    def by_status(self, *statuses: str) -> list[dict]:
        return [l for l in self.listings.values() if l.get("status") in statuses]

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self.path.parent, prefix=".listings-", suffix=".json")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(self.data, fh, ensure_ascii=False, indent=1)
            os.replace(tmp, self.path)
        except BaseException:
            if os.path.exists(tmp):
                os.unlink(tmp)
            raise
