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
from .ftr_format import _extract_case_hint_from_path, scan_ftr_search_folder
from .policy import PrivacyPolicy
from .roshi_ecosystem import publish_agent_board_event
from .transcription_bridge import transcribe_vault_hearing
from .vault import HearingsVault
from .watch_delta import (
    atomic_write_json,
    build_default_probe_command,
    compute_delta_hash,
    diff_delta_snapshots,
    load_delta_snapshots,
    maybe_register_emissary_cadence,
    maybe_star_conversation,
    save_delta_snapshots,
    should_unstar_for_rule,
)

VALID_EVENTS = ("session_added", "session_updated", "transcript_matched")
VALID_ACTIONS = ("import", "convert", "transcribe", "agent_board_event", "command")


def _now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _atomic_write_json(path: Path, data: Any) -> None:
    atomic_write_json(path, data, indent=2, mode=0o600)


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
        self.state_dir = sdir
        self.rules_path = sdir / "watch_rules.json"
        self.state_path = sdir / "watch_state.json"
        self.delta_snapshot_path = sdir / "delta_probe_snapshots.json"

        self._lock = threading.Lock()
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
        cadence: bool | dict[str, Any] = False,
        auto_star: bool = False,
        conversation_id: str | None = None,
    ) -> dict[str, Any]:
        clean_events = [e.strip() for e in events if e.strip() in VALID_EVENTS]
        clean_actions = [a.strip() for a in actions if a.strip() in VALID_ACTIONS]
        if not clean_events:
            raise ValueError(f"events must contain one or more of {VALID_EVENTS}")
        if not clean_actions:
            raise ValueError(f"actions must contain one or more of {VALID_ACTIONS}")
        eff_name = name.strip() or f"FTR Rule {len(self._load_rules()) + 1}"
        cadence_reg = maybe_register_emissary_cadence(
            cadence,
            channel="ftr",
            label="FTR Search Folders",
            rule_name=eff_name,
            default_probe_command=build_default_probe_command("ftr_mcp.cli"),
        )
        star_meta: dict[str, Any] = {"enabled": False}
        if auto_star:
            s_res = maybe_star_conversation(conversation_id, starred=True)
            star_meta = {
                "enabled": True,
                "conversationId": str(s_res.get("conversation_id") or conversation_id or ""),
                "status": str(s_res.get("status") or ""),
                "wasAlreadyStarred": bool(s_res.get("was_already_starred", False)),
                "autoStarred": bool(s_res.get("changed", False)),
            }

        rule: dict[str, Any] = {
            "rule_id": str(uuid.uuid4())[:8],
            "name": eff_name,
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
        if cadence:
            rule["cadence"] = cadence_reg
        if auto_star:
            rule["autoStar"] = star_meta
        with self._lock:
            rules = self._load_rules()
            rules.append(rule)
            self._save_rules(rules)
        return rule

    def toggle_rule(self, rule_id: str, *, enabled: bool | None = None) -> dict[str, Any]:
        unstar_cid = ""
        restar_cid = ""
        matched: dict[str, Any] | None = None
        new_enabled = False
        with self._lock:
            rules = self._load_rules()
            for r in rules:
                if r.get("rule_id") == rule_id:
                    new_enabled = (not bool(r.get("enabled", True))) if enabled is None else bool(enabled)
                    r["enabled"] = new_enabled
                    matched = r
                    if not new_enabled:
                        unstar_cid = should_unstar_for_rule(rules, r, id_key="rule_id")
                    else:
                        meta = r.get("autoStar") if isinstance(r.get("autoStar"), dict) else {}
                        if meta.get("enabled") and meta.get("conversationId"):
                            restar_cid = str(meta["conversationId"])
                    self._save_rules(rules)
                    break
        if matched is None:
            raise LookupError(f"Watch rule {rule_id!r} not found.")
        if unstar_cid:
            maybe_star_conversation(unstar_cid, starred=False)
            with self._lock:
                rules = self._load_rules()
                for r in rules:
                    if r.get("rule_id") == rule_id and isinstance(r.get("autoStar"), dict):
                        r["autoStar"]["status"] = "unstarred"
                        r["autoStar"]["autoStarred"] = False
                        matched = r
                        self._save_rules(rules)
                        break
        elif restar_cid:
            prior_status = str(
                (matched.get("autoStar") if isinstance(matched.get("autoStar"), dict) else {}).get("status") or ""
            )
            s_res = maybe_star_conversation(restar_cid, starred=True)
            if isinstance(matched.get("autoStar"), dict) and s_res.get("status") == "starred":
                with self._lock:
                    rules = self._load_rules()
                    for r in rules:
                        if r.get("rule_id") == rule_id and isinstance(r.get("autoStar"), dict):
                            r["autoStar"]["status"] = "starred"
                            if prior_status != "starred" or s_res.get("changed"):
                                r["autoStar"]["wasAlreadyStarred"] = bool(s_res.get("was_already_starred", False))
                                r["autoStar"]["autoStarred"] = bool(s_res.get("changed", False))
                            matched = r
                            self._save_rules(rules)
                            break
        return matched

    def delete_rule(self, rule_id: str) -> dict[str, Any]:
        unstar_cid = ""
        removed: dict[str, Any] | None = None
        kept: list[dict[str, Any]] = []
        with self._lock:
            rules = self._load_rules()
            for r in rules:
                if removed is None and r.get("rule_id") == rule_id:
                    removed = r
                else:
                    kept.append(r)
            if removed is None:
                raise LookupError(f"Watch rule {rule_id!r} not found.")
            unstar_cid = should_unstar_for_rule(kept, removed, id_key="rule_id")
            self._save_rules(kept)
        unstar_res = maybe_star_conversation(unstar_cid, starred=False) if unstar_cid else None
        out: dict[str, Any] = {"deleted": True, "rule_id": rule_id}
        if unstar_res is not None:
            out["auto_unstar"] = unstar_res
        return out

    def delta_probe(
        self,
        *,
        folder_path: str | Path | None = None,
        seed_if_empty: bool = False,
        update_snapshots: bool = True,
    ) -> dict[str, Any]:
        """Run a cheap search-folder session signature delta probe (zero ingest or conversion).

        Hashes `folder_path + location_label + date_str + segment_count + total_size_bytes + latest_mtime`
        per non-ignored courtroom session, skips unchanged sessions, preserves prior snapshots on folder
        errors, respects the sealed-case privacy policy, and returns Emissary-compatible JSON.
        """
        t0 = time.monotonic()
        now = _now_iso()
        folders: list[dict[str, Any]]
        if folder_path:
            fpath_resolved = Path(folder_path).expanduser().resolve()
            folders = [{"folder_id": "ad-hoc", "path": str(fpath_resolved), "name": fpath_resolved.name}]
        else:
            folders = [f for f in self.vault.list_search_folders() if f.get("enabled", True)]

        prev_raw = load_delta_snapshots(self.delta_snapshot_path)
        prev_folders: dict[str, dict[str, Any]] = (
            dict(prev_raw.get("folders")) if isinstance(prev_raw.get("folders"), dict) else {}
        )
        next_folders: dict[str, dict[str, Any]] = dict(prev_folders)

        folders_checked: list[str] = []
        checked_items: list[str] = []
        skipped_items: list[str] = []
        changed_items: list[str] = []
        changed_events: list[dict[str, Any]] = []
        unseen_incoming: list[dict[str, Any]] = []
        unseen_ids: list[str] = []
        errors: list[dict[str, Any]] = []

        for f in folders:
            raw_path = str(f.get("path") or "").strip()
            if not raw_path:
                continue
            fpath = Path(raw_path).expanduser().resolve()
            root_key = str(fpath).lower() if os.name == "nt" else str(fpath)
            if not fpath.is_dir():
                errors.append({"folder": str(fpath), "error": "Search folder not found or not a directory."})
                continue
            try:
                scan = scan_ftr_search_folder(fpath)
            except Exception as exc:
                errors.append({"folder": str(fpath), "error": f"{type(exc).__name__}: {str(exc)[:200]}"})
                continue

            folders_checked.append(str(fpath))
            cur_items: dict[str, dict[str, Any]] = {}
            for sess in scan.get("sessions") or []:
                sess_dir = str(sess.get("folder_path") or sess.get("path") or "")
                loc_lbl = str(sess.get("location_label") or sess.get("location") or "")
                date_s = str(sess.get("date_str") or "")
                title_lbl = str(sess.get("title") or f"{loc_lbl} {date_s}".strip())
                case_hint = str(sess.get("case_hint") or "") or _extract_case_hint_from_path(Path(sess_dir))
                if not case_hint and sess.get("first_file"):
                    case_hint = _extract_case_hint_from_path(Path(str(sess["first_file"])))
                if self.policy.is_hearing_ignored(
                    court_location=loc_lbl,
                    title=title_lbl,
                    case_number=case_hint,
                ):
                    continue
                latest_mtime = 0.0
                for seg_p in sess.get("files") or []:
                    try:
                        mt = float(Path(seg_p).stat().st_mtime)
                        if mt > latest_mtime:
                            latest_mtime = mt
                    except OSError:
                        continue
                latest_mtime = round(latest_mtime, 3)
                seg_count = int(sess.get("segment_count") or 0)
                total_bytes = int(sess.get("total_size_bytes") or 0)
                skey = f"{sess_dir}|{loc_lbl}|{date_s}"
                sig_meta = {
                    "folder_path": sess_dir,
                    "location_label": loc_lbl,
                    "date_str": date_s,
                    "segment_count": seg_count,
                    "total_size_bytes": total_bytes,
                    "latest_mtime": latest_mtime,
                }
                cur_items[skey] = {
                    "hash": compute_delta_hash(sig_meta),
                    "folder_path": sess_dir,
                    "location_label": self.policy.redact_text(loc_lbl),
                    "date_str": date_s,
                    "segment_count": seg_count,
                    "total_size_bytes": total_bytes,
                    "latest_mtime": latest_mtime,
                }

            is_first = root_key not in prev_folders
            prev_entry = prev_folders.get(root_key) if isinstance(prev_folders.get(root_key), dict) else {}
            prev_items = prev_entry.get("items") if isinstance(prev_entry.get("items"), dict) else {}
            folder_hash = compute_delta_hash({k: v["hash"] for k, v in sorted(cur_items.items())})

            if is_first and seed_if_empty:
                for skey in sorted(cur_items.keys()):
                    checked_items.append(skey)
                    skipped_items.append(skey)
            else:
                diff = diff_delta_snapshots(prev_items, cur_items)
                checked_items.extend(diff["checked_items"])
                skipped_items.extend(diff["skipped_items"])
                for kind, skeys in (
                    ("session_added", diff["added"]),
                    ("session_updated", diff["updated"]),
                    ("session_removed", diff["removed"]),
                ):
                    for skey in skeys:
                        changed_items.append(skey)
                        meta = cur_items.get(skey) or prev_items.get(skey) or {}
                        safe_loc = self.policy.redact_text(str(meta.get("location_label") or ""))
                        changed_events.append(
                            {
                                "event_type": kind,
                                "folder": str(fpath),
                                "session_key": skey,
                                "location_label": safe_loc,
                                "date_str": str(meta.get("date_str") or ""),
                                "segment_count": int(meta.get("segment_count") or 0),
                                "total_size_bytes": int(meta.get("total_size_bytes") or 0),
                                "latest_mtime": float(meta.get("latest_mtime") or 0.0),
                                "hash": str(meta.get("hash") or ""),
                            }
                        )
                        if kind in ("session_added", "session_updated"):
                            unseen_ids.append(skey)
                            unseen_incoming.append(
                                {
                                    "session_key": skey,
                                    "folder": str(fpath),
                                    "event_type": kind,
                                    "location_label": safe_loc,
                                    "date_str": str(meta.get("date_str") or ""),
                                    "segment_count": int(meta.get("segment_count") or 0),
                                    "total_size_bytes": int(meta.get("total_size_bytes") or 0),
                                    "latest_mtime": float(meta.get("latest_mtime") or 0.0),
                                    "hash": str(meta.get("hash") or ""),
                                }
                            )

            next_folders[root_key] = {
                "folder": str(fpath),
                "folder_hash": folder_hash,
                "updated_at": now,
                "items": cur_items,
            }

        if update_snapshots and folders_checked:
            save_delta_snapshots(
                self.delta_snapshot_path,
                {
                    "version": 1,
                    "updated_at": now,
                    "folders": next_folders,
                },
            )

        elapsed = round(time.monotonic() - t0, 3)
        self._last_poll_at = now
        any_changed = bool(changed_items)
        status = "ok" if not errors else ("partial_error" if folders_checked else "error")
        return {
            "status": status,
            "checked_at": now,
            "elapsed_seconds": elapsed,
            "folders_checked": folders_checked,
            "checked_items": checked_items,
            "skipped_items": skipped_items,
            "changed_items": changed_items,
            "changed_events": changed_events,
            "unseen_incoming": unseen_incoming,
            "unseen_ids": unseen_ids,
            "any_changed": any_changed,
            "new_activity": any_changed,
            "errors": errors,
        }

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
