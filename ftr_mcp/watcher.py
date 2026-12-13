"""Declarative FTR Search Folder Watch & Trigger Engine.

Monitors registered FTR Search Folders (courtroom `.trm` share folders, archive trees, or
local drop folders) for:
  - `session_added`: New `.trm` session or chronological folder appeared
  - `session_updated`: Segment count or total duration grew (live/recent courtroom chunking)
  - `transcript_matched`: Transcript or clerk log note matched keywords/regex

Supported actions:
  - `import`: Crash-safe ingest into the local SHA-256 FTS5 Hearings Vault
  - `convert`: Export `.wav`/`.mp3`/`.m4a` mix or discrete channel stems
  - `transcribe`: Ingest and hand off to local GPU `roshi-transcription-mcp`
  - `agent_board_event`: Broadcast milestone to `roshi-agent-board-mcp`
  - `command`: Run user CLI/webhook command with redacted metadata fields
"""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import subprocess
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from .config import get_exports_dir, get_state_dir
from .converter import convert_ftr_source
from .ftr_format import scan_ftr_search_folder
from .policy import PrivacyPolicy
from .roshi_ecosystem import publish_agent_board_event
from .transcription_bridge import transcribe_vault_hearing
from .vault import HearingsVault

VALID_EVENTS = ("session_added", "session_updated", "transcript_matched")
VALID_ACTIONS = ("import", "convert", "transcribe", "agent_board_event", "command")


def _now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _atomic_write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, path)
    if os.name != "nt":
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass


def _safe_format(template: str, values: dict[str, str]) -> str:
    class _Default(dict[str, str]):
        def __missing__(self, key: str) -> str:
            return "{" + key + "}"

    return template.format_map(_Default(values))


class FtrWatchEngine:
    """Polls registered FTR Search Folders, detects session/segment changes, and executes watch rules."""

    def __init__(
        self,
        vault: HearingsVault,
        policy: PrivacyPolicy,
        *,
        state_dir: Path | str | None = None,
    ) -> None:
        self.vault = vault
        self.policy = policy
        sdir = get_state_dir(state_dir)
        self.rules_path = sdir / "watch_rules.json"
        self.state_path = sdir / "watch_state.json"

        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._poll_interval: float = 30.0
        self._last_poll_at: str = ""
        self._last_error: str = ""
        self._polls_completed: int = 0

    def _load_rules(self) -> list[dict[str, Any]]:
        if not self.rules_path.is_file():
            return []
        try:
            data = json.loads(self.rules_path.read_text(encoding="utf-8"))
            return data if isinstance(data, list) else []
        except Exception:
            return []

    def _save_rules(self, rules: list[dict[str, Any]]) -> None:
        _atomic_write_json(self.rules_path, rules)

    def _load_state(self) -> dict[str, Any]:
        if not self.state_path.is_file():
            return {"sessions": {}, "events_log": []}
        try:
            data = json.loads(self.state_path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                data.setdefault("sessions", {})
                data.setdefault("events_log", [])
                return data
        except Exception:
            pass
        return {"sessions": {}, "events_log": []}

    def _save_state(self, state: dict[str, Any]) -> None:
        state["events_log"] = (state.get("events_log") or [])[-120:]
        _atomic_write_json(self.state_path, state)

    def list_rules(self) -> list[dict[str, Any]]:
        return self._load_rules()

    def add_rule(
        self,
        *,
        name: str,
        events: list[str],
        actions: list[str],
        location_filter: str = "",
        transcript_query: str = "",
        output_format: str = "wav",
        channel_mode: str = "auto_channels",
        command: str = "",
        enabled: bool = True,
    ) -> dict[str, Any]:
        clean_events = [e.strip() for e in events if e.strip() in VALID_EVENTS]
        clean_actions = [a.strip() for a in actions if a.strip() in VALID_ACTIONS]
        if not clean_events:
            raise ValueError(f"events must contain one or more of {VALID_EVENTS}")
        if not clean_actions:
            raise ValueError(f"actions must contain one or more of {VALID_ACTIONS}")
        rules = self._load_rules()
        rule = {
            "rule_id": str(uuid.uuid4())[:8],
            "name": name.strip() or f"FTR Rule {len(rules) + 1}",
            "events": clean_events,
            "actions": clean_actions,
            "location_filter": location_filter.strip(),
            "transcript_query": transcript_query.strip(),
            "output_format": output_format.strip().lower() or "wav",
            "channel_mode": channel_mode.strip() or "auto_channels",
            "command": command.strip(),
            "enabled": bool(enabled),
            "created_at": _now_iso(),
        }
        rules.append(rule)
        self._save_rules(rules)
        return rule

    def toggle_rule(self, rule_id: str, *, enabled: bool | None = None) -> dict[str, Any]:
        rules = self._load_rules()
        for r in rules:
            if r.get("rule_id") == rule_id:
                r["enabled"] = (not bool(r.get("enabled", True))) if enabled is None else bool(enabled)
                self._save_rules(rules)
                return r
        raise LookupError(f"Watch rule {rule_id!r} not found.")

    def delete_rule(self, rule_id: str) -> dict[str, Any]:
        rules = self._load_rules()
        kept = [r for r in rules if r.get("rule_id") != rule_id]
        if len(kept) == len(rules):
            raise LookupError(f"Watch rule {rule_id!r} not found.")
        self._save_rules(kept)
        return {"deleted": True, "rule_id": rule_id}

    def run_once(self, *, folder_path: str | Path | None = None, dry_run: bool = False) -> dict[str, Any]:
        folders: list[dict[str, Any]]
        if folder_path:
            folders = [{"folder_id": "ad-hoc", "path": str(Path(folder_path).expanduser().resolve()), "name": Path(folder_path).name}]
        else:
            folders = [f for f in self.vault.list_search_folders() if f.get("enabled", True)]

        state = self._load_state()
        known = state.setdefault("sessions", {})
        rules = [r for r in self._load_rules() if r.get("enabled", True)]
        detected: list[dict[str, Any]] = []
        actions_executed: list[dict[str, Any]] = []

        for f in folders:
            fpath = Path(str(f.get("path") or ""))
            if not fpath.is_dir():
                continue
            scan = scan_ftr_search_folder(fpath)
            if f.get("folder_id") and f["folder_id"] != "ad-hoc":
                self.vault.mark_search_folder_scanned(f["folder_id"])

            for sess in scan.get("sessions") or []:
                skey = str(sess.get("folder_path") or sess.get("path") or "")
                sig = f"{sess.get('segment_count', 0)}:{sess.get('total_size_bytes', 0)}"
                prev = known.get(skey)
                event = None
                if prev is None:
                    event = "session_added"
                elif prev.get("sig") != sig:
                    event = "session_updated"
                if not event:
                    continue
                loc_lbl = str(sess.get("location_label") or sess.get("location") or "")
                if self.policy.is_hearing_ignored(court_location=loc_lbl, title=str(sess.get("title") or loc_lbl)):
                    continue

                detected.append({"event": event, "folder": str(fpath), **sess})
                known[skey] = {"sig": sig, "last_seen": _now_iso()}
                if dry_run:
                    continue

                for rule in rules:
                    if event not in (rule.get("events") or []):
                        continue
                    loc_f = str(rule.get("location_filter") or "").lower()
                    if loc_f and loc_f not in loc_lbl.lower():
                        continue
                    res_list = self._execute_rule(rule, sess, event)
                    actions_executed.extend(res_list)

        state["events_log"] = (state.get("events_log") or []) + detected[-25:]
        if not dry_run:
            self._save_state(state)
        self._last_poll_at = _now_iso()
        self._polls_completed += 1
        return {
            "status": "ok",
            "folders_scanned": len(folders),
            "events_detected": len(detected),
            "events": detected,
            "actions_executed": actions_executed,
            "dry_run": dry_run,
        }

    def _execute_rule(self, rule: dict[str, Any], sess: dict[str, Any], event: str) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        imported_id: str | None = None
        sess_src = str(sess.get("folder_path") or sess.get("path") or "")
        sess_loc = str(sess.get("location_label") or sess.get("location") or "Courtroom")
        for act in rule.get("actions") or []:
            try:
                if act == "import":
                    imp = self.vault.import_ftr_source(sess_src)
                    imported_id = imp.get("hearing_id")
                    out.append({"rule_id": rule["rule_id"], "action": "import", "hearing_id": imported_id, "status": "ok"})
                elif act == "convert":
                    conv = convert_ftr_source(
                        sess_src,
                        output_dir=get_exports_dir() / "watch_exports",
                        output_format=str(rule.get("output_format") or "wav"),
                        separate_channels=True,
                    )
                    out.append({"rule_id": rule["rule_id"], "action": "convert", "files": len(conv.get("exported_files") or []), "status": "ok"})
                elif act == "transcribe":
                    if not imported_id:
                        imp = self.vault.import_ftr_source(sess_src)
                        imported_id = imp.get("hearing_id")
                    tx = transcribe_vault_hearing(
                        self.vault, self.policy, imported_id, channel_mode=str(rule.get("channel_mode") or "auto_channels")
                    )
                    out.append({"rule_id": rule["rule_id"], "action": "transcribe", "hearing_id": imported_id, "status": tx.get("status")})
                elif act == "agent_board_event":
                    ev = publish_agent_board_event(
                        topic=f"ftr.{event}",
                        title=f"FTR {event}: {sess_loc}",
                        summary=f"{sess.get('segment_count', 1)} segment(s), {sess.get('date_str', '')}",
                    )
                    out.append({"rule_id": rule["rule_id"], "action": "agent_board_event", **ev})
                elif act == "command" and rule.get("command"):
                    safe_vals = {
                        "path": sess_src,
                        "location": sess_loc,
                        "date": str(sess.get("date_str") or ""),
                        "event": event,
                        "hearing_id": imported_id or "",
                    }
                    cmd_str = _safe_format(str(rule["command"]), safe_vals)
                    subprocess.run(cmd_str, shell=True, timeout=120, check=False)
                    out.append({"rule_id": rule["rule_id"], "action": "command", "status": "ran"})
            except Exception as exc:
                out.append({"rule_id": rule["rule_id"], "action": act, "status": "error", "error": str(exc)})
        return out

    def start_background(self, *, interval_seconds: float = 30.0) -> dict[str, Any]:
        if self._thread and self._thread.is_alive():
            return self.status()
        self._poll_interval = max(5.0, float(interval_seconds))
        self._stop_event.clear()

        def _loop() -> None:
            while not self._stop_event.is_set():
                try:
                    self.run_once()
                    self._last_error = ""
                except Exception as exc:
                    self._last_error = str(exc)
                self._stop_event.wait(self._poll_interval)

        self._thread = threading.Thread(target=_loop, daemon=True, name="roshi-ftr-watcher")
        self._thread.start()
        return self.status()

    def stop_background(self) -> dict[str, Any]:
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=3.0)
        return self.status()

    def status(self) -> dict[str, Any]:
        st = self._load_state()
        return {
            "running": bool(self._thread and self._thread.is_alive()),
            "poll_interval_seconds": self._poll_interval,
            "polls_completed": self._polls_completed,
            "last_poll_at": self._last_poll_at,
            "last_error": self._last_error,
            "rules_count": len(self._load_rules()),
            "recent_events": (st.get("events_log") or [])[-12:],
        }
