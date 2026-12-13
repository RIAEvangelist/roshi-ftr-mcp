"""Crash-safe SHA-256 SQLite FTS5 Vault for For The Record (.trm) hearings, channels, log notes & transcripts."""

from __future__ import annotations

from contextlib import contextmanager
import datetime as dt
import json
import re
import sqlite3
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from .audio import compute_sha256
from .config import get_vault_dir
from .converter import prepare_vault_player_media
from .ftr_format import discover_ftr_session, parse_ftr_log_notes
from .policy import PrivacyPolicy


def _now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def sanitize_filename(name: str, max_len: int = 72) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", str(name or "").strip())
    cleaned = re.sub(r"_+", "_", cleaned).strip("._-")
    return (cleaned[:max_len].rstrip("._-")) or "hearing"


def _parse_date_bound(value: str | None, *, end_of_day: bool = False) -> float | None:
    if not value:
        return None
    s = value.strip()
    if not s:
        return None
    m = re.fullmatch(r"(\d+)\s*([dhm])", s.lower())
    if m:
        amt = int(m.group(1))
        unit = m.group(2)
        delta = {"d": dt.timedelta(days=amt), "h": dt.timedelta(hours=amt), "m": dt.timedelta(minutes=amt)}[unit]
        return (dt.datetime.now(dt.timezone.utc) - delta).timestamp()
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
        y, mo, d = map(int, s.split("-"))
        t = (
            dt.datetime(y, mo, d, 23, 59, 59, 999000, tzinfo=dt.timezone.utc)
            if end_of_day
            else dt.datetime(y, mo, d, 0, 0, 0, tzinfo=dt.timezone.utc)
        )
        return t.timestamp()
    parsed = dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=dt.timezone.utc)
    return parsed.timestamp()


class HearingsVault:
    """Local FTR Hearing Vault backed by SQLite WAL + FTS5 and per-hearing folders."""

    def __init__(
        self,
        vault_dir: Path | str | None = None,
        *,
        policy: PrivacyPolicy | None = None,
    ) -> None:
        self.vault_dir = get_vault_dir(vault_dir)
        self.vault_dir.mkdir(parents=True, exist_ok=True)
        self.db_path = self.vault_dir / "vault.db"
        self.clips_dir = self.vault_dir / "_clips"
        self.clips_dir.mkdir(parents=True, exist_ok=True)
        self.policy = policy or PrivacyPolicy()
        self._init_db()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.db_path), timeout=30.0)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute("PRAGMA foreign_keys=ON;")
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS hearings (
                    hearing_id TEXT PRIMARY KEY,
                    source_type TEXT NOT NULL DEFAULT 'ftr_folder',
                    source_path TEXT DEFAULT '',
                    title TEXT DEFAULT '',
                    court_location TEXT DEFAULT '',
                    department TEXT DEFAULT '',
                    case_number TEXT DEFAULT '',
                    judge TEXT DEFAULT '',
                    date_str TEXT DEFAULT '',
                    wall_clock_start TEXT DEFAULT '',
                    wall_clock_end TEXT DEFAULT '',
                    timezone_offset_seconds INTEGER DEFAULT 0,
                    created_epoch REAL DEFAULT 0,
                    duration_seconds REAL DEFAULT 0,
                    segment_count INTEGER DEFAULT 1,
                    channels_count INTEGER DEFAULT 1,
                    channels_json TEXT DEFAULT '[]',
                    channel_stems_json TEXT DEFAULT '{}',
                    segments_json TEXT DEFAULT '[]',
                    session_breaks_json TEXT DEFAULT '[]',
                    log_notes_json TEXT DEFAULT '{}',
                    log_notes_text TEXT DEFAULT '',
                    drm_status TEXT DEFAULT 'clear',
                    drm_reason TEXT DEFAULT '',
                    speakers_json TEXT DEFAULT '{}',
                    labels_json TEXT DEFAULT '[]',
                    notes TEXT DEFAULT '',
                    hearing_dir TEXT DEFAULT '',
                    audio_path TEXT DEFAULT '',
                    audio_sha256 TEXT DEFAULT '',
                    audio_size_bytes INTEGER DEFAULT 0,
                    transcript_dir TEXT DEFAULT '',
                    transcript_text TEXT DEFAULT '',
                    transcript_json_path TEXT DEFAULT '',
                    transcription_job_dir TEXT DEFAULT '',
                    imported_at TEXT DEFAULT '',
                    updated_at TEXT DEFAULT '',
                    deleted_source_at TEXT DEFAULT ''
                );

                CREATE VIRTUAL TABLE IF NOT EXISTS hearings_fts USING fts5(
                    hearing_id UNINDEXED,
                    title,
                    court_location,
                    case_number,
                    transcript_text,
                    log_notes_text,
                    notes,
                    labels,
                    speakers
                );

                CREATE TABLE IF NOT EXISTS search_folders (
                    folder_id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    path TEXT NOT NULL UNIQUE,
                    priority INTEGER DEFAULT 100,
                    auto_import INTEGER DEFAULT 0,
                    last_scanned_at TEXT DEFAULT '',
                    created_at TEXT DEFAULT ''
                );
                """
            )

    def _sync_fts(self, conn: sqlite3.Connection, row: dict[str, Any]) -> None:
        hid = row["hearing_id"]
        conn.execute("DELETE FROM hearings_fts WHERE hearing_id = ?", (hid,))
        labels_str = " ".join(json.loads(row.get("labels_json") or "[]"))
        spk_obj = json.loads(row.get("speakers_json") or "{}")
        speakers_str = " ".join(str(v) for v in spk_obj.values()) if isinstance(spk_obj, dict) else ""
        conn.execute(
            """
            INSERT INTO hearings_fts (
                hearing_id, title, court_location, case_number,
                transcript_text, log_notes_text, notes, labels, speakers
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                hid,
                row.get("title", ""),
                row.get("court_location", ""),
                row.get("case_number", ""),
                row.get("transcript_text", ""),
                row.get("log_notes_text", ""),
                row.get("notes", ""),
                labels_str,
                speakers_str,
            ),
        )

    def _row_to_public(self, row: sqlite3.Row | dict[str, Any]) -> dict[str, Any]:
        d = dict(row)
        for jkey, target, default in (
            ("channels_json", "channels", []),
            ("channel_stems_json", "channel_stems", {}),
            ("segments_json", "segments", []),
            ("session_breaks_json", "session_breaks", []),
            ("log_notes_json", "log_notes", {}),
            ("speakers_json", "speakers", {}),
            ("labels_json", "labels", []),
        ):
            raw_v = d.pop(jkey, None)
            try:
                d[target] = json.loads(raw_v) if raw_v else default
            except Exception:
                d[target] = default
        return d

    def hearing_folder(self, hearing_id: str, title: str, date_str: str = "") -> Path:
        prefix = date_str[:10] if len(date_str) >= 10 else "undated"
        safe = sanitize_filename(title, max_len=50)
        folder = self.vault_dir / "hearings" / f"{prefix}_{safe}_{hearing_id[:10]}"
        folder.mkdir(parents=True, exist_ok=True)
        return folder

    def get_hearing_raw(self, hearing_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM hearings WHERE hearing_id = ?", (hearing_id,)).fetchone()
            return dict(row) if row else None

    def get_hearing(self, hearing_id: str) -> dict[str, Any] | None:
        raw = self.get_hearing_raw(hearing_id)
        if not raw:
            return None
        pub = self._row_to_public(raw)
        self.policy.ensure_hearing_allowed(
            hearing_id=pub.get("hearing_id", ""),
            case_number=pub.get("case_number", ""),
            court_location=pub.get("court_location", ""),
            title=pub.get("title", ""),
            labels=pub.get("labels", []),
            transcript_text=pub.get("transcript_text", ""),
        )
        return self.policy.redact_hearing_dict(pub)

    def list_hearings(
        self,
        *,
        court_location: str | None = None,
        case_number: str | None = None,
        since: str | None = None,
        until: str | None = None,
        include_deleted_source: bool = True,
        limit: int = 200,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        clauses = ["1=1"]
        params: list[Any] = []
        if court_location:
            clauses.append("LOWER(court_location) LIKE ?")
            params.append(f"%{court_location.strip().lower()}%")
        if case_number:
            clauses.append("LOWER(case_number) LIKE ?")
            params.append(f"%{case_number.strip().lower()}%")
        if not include_deleted_source:
            clauses.append("(deleted_source_at IS NULL OR deleted_source_at = '')")
        s_ep = _parse_date_bound(since)
        if s_ep is not None:
            clauses.append("created_epoch >= ?")
            params.append(s_ep)
        u_ep = _parse_date_bound(until, end_of_day=True)
        if u_ep is not None:
            clauses.append("created_epoch <= ?")
            params.append(u_ep)

        sql = (
            f"SELECT * FROM hearings WHERE {' AND '.join(clauses)} "
            "ORDER BY created_epoch DESC, imported_at DESC LIMIT ? OFFSET ?"
        )
        params.extend([max(1, int(limit)), max(0, int(offset))])

        results: list[dict[str, Any]] = []
        with self._connect() as conn:
            for r in conn.execute(sql, params):
                pub = self._row_to_public(r)
                if self.policy.is_hearing_ignored(
                    hearing_id=pub.get("hearing_id", ""),
                    case_number=pub.get("case_number", ""),
                    court_location=pub.get("court_location", ""),
                    title=pub.get("title", ""),
                    labels=pub.get("labels", []),
                    transcript_text=pub.get("transcript_text", ""),
                ):
                    continue
                results.append(self.policy.redact_hearing_dict(pub))
        return results

    def search_vault(
        self,
        query: str,
        *,
        court_location: str | None = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        q = str(query or "").strip()
        if not q:
            return self.list_hearings(court_location=court_location, limit=limit)
        # Safe FTS5 phrase/token query
        tokens = [re.sub(r'["\'*]+', "", tok) for tok in q.split() if tok.strip()]
        fts_query = " AND ".join(f'"{t}"*' for t in tokens if t)
        if not fts_query:
            return self.list_hearings(court_location=court_location, limit=limit)

        results: list[dict[str, Any]] = []
        with self._connect() as conn:
            try:
                rows = conn.execute(
                    """
                    SELECT h.* FROM hearings_fts f
                    JOIN hearings h ON h.hearing_id = f.hearing_id
                    WHERE hearings_fts MATCH ?
                    ORDER BY rank
                    LIMIT ?
                    """,
                    (fts_query, max(1, int(limit))),
                ).fetchall()
            except sqlite3.OperationalError:
                like = f"%{q.lower()}%"
                rows = conn.execute(
                    """
                    SELECT * FROM hearings
                    WHERE LOWER(title) LIKE ? OR LOWER(transcript_text) LIKE ?
                       OR LOWER(log_notes_text) LIKE ? OR LOWER(case_number) LIKE ?
                       OR LOWER(court_location) LIKE ?
                    ORDER BY created_epoch DESC
                    LIMIT ?
                    """,
                    (like, like, like, like, like, max(1, int(limit))),
                ).fetchall()

            for r in rows:
                pub = self._row_to_public(r)
                if court_location and court_location.lower() not in str(pub.get("court_location") or "").lower():
                    continue
                if self.policy.is_hearing_ignored(
                    hearing_id=pub.get("hearing_id", ""),
                    case_number=pub.get("case_number", ""),
                    court_location=pub.get("court_location", ""),
                    title=pub.get("title", ""),
                    labels=pub.get("labels", []),
                    transcript_text=pub.get("transcript_text", ""),
                ):
                    continue
                results.append(self.policy.redact_hearing_dict(pub))
        return results

    def import_ftr_source(
        self,
        source_path: Path | str,
        *,
        title: str | None = None,
        case_number: str | None = None,
        department: str | None = None,
        judge: str | None = None,
        labels: list[str] | None = None,
        notes: str | None = None,
        log_note_paths: list[Path | str] | None = None,
        extract_channels: bool = True,
        resource_profile: str = "balanced",
    ) -> dict[str, Any]:
        """Import a `.trm` file, FTR folder, `.zip` archive of `.trm` files, or audio file into the SHA-256 verified SQLite FTS5 vault."""
        import tempfile
        import zipfile

        src_obj = Path(source_path).expanduser().resolve()
        if src_obj.is_file() and src_obj.suffix.lower() == ".zip":
            with tempfile.TemporaryDirectory(prefix="roshi_ftr_zip_") as td:
                td_path = Path(td).resolve()
                extracted = 0
                with zipfile.ZipFile(src_obj, "r") as zf:
                    for info in zf.infolist():
                        if info.is_dir():
                            continue
                        ext = Path(info.filename).suffix.lower()
                        if ext not in (".trm", ".ftr", ".trs", ".xml", ".log", ".txt", ".wav", ".mp3", ".m4a"):
                            continue
                        dest = (td_path / Path(info.filename).name).resolve()
                        if dest.parent != td_path:
                            continue
                        with zf.open(info, "r") as zsrc, dest.open("wb") as zout:
                            shutil.copyfileobj(zsrc, zout)
                        extracted += 1
                if extracted == 0:
                    raise ValueError(f"ZIP archive contains no readable FTR or audio files: {src_obj}")
                res = self.import_ftr_source(
                    td_path,
                    title=(title or "").strip() or src_obj.stem,
                    case_number=case_number,
                    department=department,
                    judge=judge,
                    labels=labels,
                    notes=notes,
                    log_note_paths=log_note_paths,
                    extract_channels=extract_channels,
                    resource_profile=resource_profile,
                )
                # Preserve original zip source_path in vault metadata for accurate scanner dedup
                hid_z = (res.get("hearing") or {}).get("hearing_id") or res.get("hearing_id")
                if hid_z:
                    with self._connect() as conn:
                        conn.execute("UPDATE hearings SET source_path = ? WHERE hearing_id = ?", (str(src_obj), str(hid_z)))
                        conn.commit()
                return res

        session = discover_ftr_session(
            source_path,
            log_note_paths=log_note_paths,
            measure_channels=True,
            resource_profile=resource_profile,
        )
        resolved_src = session["source_path"]
        segments = session.get("segments") or []
        first_sha = segments[0]["sha256"] if segments else ""

        # Deduplicate by source_path or segment hash signature
        sig_hash = compute_sha256_bytes("|".join(s["sha256"] for s in segments)) if segments else ""
        existing_id: str | None = None
        with self._connect() as conn:
            row = conn.execute(
                "SELECT hearing_id FROM hearings WHERE source_path = ? OR (audio_sha256 != '' AND audio_sha256 = ?)",
                (resolved_src, first_sha),
            ).fetchone()
            if row:
                existing_id = str(row["hearing_id"])

        hid = existing_id or f"ftr_{sig_hash[:12] if sig_hash else uuid.uuid4().hex[:12]}"
        log_notes = session.get("log_notes") or {}
        ln_meta = log_notes.get("case_metadata") or {}

        eff_title = (title or "").strip() or session.get("title") or Path(resolved_src).name
        eff_case = (case_number or "").strip() or str(ln_meta.get("case_number") or "")
        eff_dept = (department or "").strip() or str(ln_meta.get("department") or session.get("location_label") or "")
        eff_judge = (judge or "").strip() or str(ln_meta.get("judge") or "")
        eff_loc = str(session.get("location_label") or eff_dept or "")
        eff_date = str(session.get("date_str") or ln_meta.get("date") or "")

        self.policy.ensure_hearing_allowed(
            hearing_id=hid,
            case_number=eff_case,
            court_location=eff_loc,
            title=eff_title,
            labels=list(labels or []),
        )

        hdir = self.hearing_folder(hid, eff_title, eff_date)
        media = prepare_vault_player_media(
            session,
            hdir,
            extract_active_stems=extract_channels,
            resource_profile=resource_profile,
        )

        # Save immutable provenance manifest
        manifest = {
            "hearing_id": hid,
            "imported_at": _now_iso(),
            "source_path": resolved_src,
            "source_type": session["source_type"],
            "segments": segments,
            "session_breaks": session.get("session_breaks") or [],
            "log_notes": log_notes,
            "drm": session.get("drm") or {},
        }
        (hdir / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

        created_ep = 0.0
        ws = str(session.get("wall_clock_start") or "")
        if ws:
            try:
                parsed = dt.datetime.fromisoformat(ws.replace("Z", "+00:00"))
                if parsed.tzinfo is None:
                    parsed = parsed.replace(tzinfo=dt.timezone.utc)
                created_ep = parsed.timestamp()
            except Exception:
                created_ep = 0.0
        if created_ep <= 0:
            created_ep = dt.datetime.now(dt.timezone.utc).timestamp()

        log_markers = log_notes.get("markers") or []
        log_text = "\n".join(
            f"{m.get('timestamp_raw', '')} {m.get('speaker', '')} {m.get('text', '')}".strip()
            for m in log_markers
        )

        audio_path = str(media.get("audio_path") or "")
        audio_size = Path(audio_path).stat().st_size if audio_path and Path(audio_path).is_file() else 0
        now = _now_iso()

        existing_raw = self.get_hearing_raw(hid)
        merged_labels = sorted(
            {
                *(json.loads(existing_raw["labels_json"]) if existing_raw and existing_raw.get("labels_json") else []),
                *(labels or []),
            }
        )

        record = {
            "hearing_id": hid,
            "source_type": session["source_type"],
            "source_path": resolved_src,
            "title": eff_title,
            "court_location": eff_loc,
            "department": eff_dept,
            "case_number": eff_case,
            "judge": eff_judge,
            "date_str": eff_date,
            "wall_clock_start": ws,
            "wall_clock_end": str(session.get("wall_clock_end") or ""),
            "timezone_offset_seconds": int(session.get("timezone_offset_seconds") or 0),
            "created_epoch": created_ep,
            "duration_seconds": float(session.get("total_duration_seconds") or 0.0),
            "segment_count": int(session.get("segment_count") or 1),
            "channels_count": int(session.get("channels_count") or 1),
            "channels_json": json.dumps(session.get("channels") or [], ensure_ascii=False),
            "channel_stems_json": json.dumps(media.get("channel_stems") or {}, ensure_ascii=False),
            "segments_json": json.dumps(segments, ensure_ascii=False),
            "session_breaks_json": json.dumps(session.get("session_breaks") or [], ensure_ascii=False),
            "log_notes_json": json.dumps(log_notes, ensure_ascii=False),
            "log_notes_text": log_text,
            "drm_status": str((session.get("drm") or {}).get("kind") or "clear"),
            "drm_reason": str((session.get("drm") or {}).get("reason") or ""),
            "speakers_json": existing_raw.get("speakers_json", "{}") if existing_raw else "{}",
            "labels_json": json.dumps(merged_labels, ensure_ascii=False),
            "notes": (notes if notes is not None else (existing_raw.get("notes", "") if existing_raw else "")),
            "hearing_dir": str(hdir),
            "audio_path": audio_path,
            "audio_sha256": str(media.get("audio_sha256") or first_sha),
            "audio_size_bytes": audio_size,
            "transcript_dir": str(hdir),
            "transcript_text": existing_raw.get("transcript_text", "") if existing_raw else "",
            "transcript_json_path": existing_raw.get("transcript_json_path", "") if existing_raw else "",
            "transcription_job_dir": existing_raw.get("transcription_job_dir", "") if existing_raw else "",
            "imported_at": existing_raw.get("imported_at", now) if existing_raw else now,
            "updated_at": now,
            "deleted_source_at": "",
        }

        with self._connect() as conn:
            cols = list(record.keys())
            placeholders = ", ".join("?" for _ in cols)
            updates = ", ".join(f"{c} = excluded.{c}" for c in cols if c != "hearing_id")
            conn.execute(
                f"INSERT INTO hearings ({', '.join(cols)}) VALUES ({placeholders}) "
                f"ON CONFLICT(hearing_id) DO UPDATE SET {updates}",
                [record[c] for c in cols],
            )
            self._sync_fts(conn, record)

        return self.get_hearing(hid) or self._row_to_public(record)

    def save_transcript(
        self,
        hearing_id: str,
        transcript: dict[str, Any],
        *,
        speakers: dict[str, str] | None = None,
        transcription_job_dir: str | None = None,
    ) -> dict[str, Any]:
        raw = self.get_hearing_raw(hearing_id)
        if not raw:
            raise LookupError(f"Hearing {hearing_id!r} not found in vault.")
        tdir = Path(raw.get("transcript_dir") or raw.get("hearing_dir") or self.hearing_folder(hearing_id, raw.get("title", "")))
        tdir.mkdir(parents=True, exist_ok=True)
        tjson_path = tdir / "transcript.json"
        tjson_path.write_text(json.dumps(transcript, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

        plain_text = str(transcript.get("plain_text") or transcript.get("text") or "")
        if not plain_text and isinstance(transcript.get("turns"), list):
            plain_text = "\n".join(
                f"[{t.get('speaker', 'SPEAKER')}] {t.get('text', '')}".strip()
                for t in transcript["turns"]
                if isinstance(t, dict)
            )

        merged_speakers = json.loads(raw.get("speakers_json") or "{}")
        if speakers:
            merged_speakers.update(speakers)

        now = _now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE hearings
                SET transcript_dir = ?, transcript_text = ?, transcript_json_path = ?,
                    transcription_job_dir = COALESCE(?, transcription_job_dir),
                    speakers_json = ?, updated_at = ?
                WHERE hearing_id = ?
                """,
                (
                    str(tdir),
                    plain_text,
                    str(tjson_path),
                    transcription_job_dir,
                    json.dumps(merged_speakers, ensure_ascii=False),
                    now,
                    hearing_id,
                ),
            )
            refreshed = conn.execute("SELECT * FROM hearings WHERE hearing_id = ?", (hearing_id,)).fetchone()
            if refreshed:
                self._sync_fts(conn, dict(refreshed))
        return self.get_hearing(hearing_id) or {}

    def update_hearing_metadata(
        self,
        hearing_id: str,
        *,
        title: str | None = None,
        case_number: str | None = None,
        department: str | None = None,
        judge: str | None = None,
        notes: str | None = None,
        labels: list[str] | None = None,
        channels: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        raw = self.get_hearing_raw(hearing_id)
        if not raw:
            raise LookupError(f"Hearing {hearing_id!r} not found.")
        now = _now_iso()
        sets: list[str] = ["updated_at = ?"]
        vals: list[Any] = [now]
        if title is not None:
            sets.append("title = ?")
            vals.append(title.strip())
        if case_number is not None:
            sets.append("case_number = ?")
            vals.append(case_number.strip())
        if department is not None:
            sets.append("department = ?")
            vals.append(department.strip())
        if judge is not None:
            sets.append("judge = ?")
            vals.append(judge.strip())
        if notes is not None:
            sets.append("notes = ?")
            vals.append(notes)
        if labels is not None:
            sets.append("labels_json = ?")
            vals.append(json.dumps([str(x).strip() for x in labels if str(x).strip()], ensure_ascii=False))
        if channels is not None:
            sets.append("channels_json = ?")
            vals.append(json.dumps(channels, ensure_ascii=False))
        vals.append(hearing_id)
        with self._connect() as conn:
            conn.execute(f"UPDATE hearings SET {', '.join(sets)} WHERE hearing_id = ?", vals)
            refreshed = conn.execute("SELECT * FROM hearings WHERE hearing_id = ?", (hearing_id,)).fetchone()
            if refreshed:
                self._sync_fts(conn, dict(refreshed))
        return self.get_hearing(hearing_id) or {}

    def attach_log_notes(self, hearing_id: str, log_paths: list[Path | str]) -> dict[str, Any]:
        raw = self.get_hearing_raw(hearing_id)
        if not raw:
            raise LookupError(f"Hearing {hearing_id!r} not found.")
        parsed = parse_ftr_log_notes(
            log_paths,
            hearing_start_iso=str(raw.get("wall_clock_start") or ""),
            duration_seconds=float(raw.get("duration_seconds") or 0.0),
        )
        markers = parsed.get("markers") or []
        log_text = "\n".join(
            f"{m.get('timestamp_raw', '')} {m.get('speaker', '')} {m.get('text', '')}".strip()
            for m in markers
        )
        ln_meta = parsed.get("case_metadata") or {}
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE hearings
                SET log_notes_json = ?, log_notes_text = ?,
                    case_number = CASE WHEN case_number = '' THEN ? ELSE case_number END,
                    department = CASE WHEN department = '' THEN ? ELSE department END,
                    judge = CASE WHEN judge = '' THEN ? ELSE judge END,
                    updated_at = ?
                WHERE hearing_id = ?
                """,
                (
                    json.dumps(parsed, ensure_ascii=False),
                    log_text,
                    str(ln_meta.get("case_number") or ""),
                    str(ln_meta.get("department") or ""),
                    str(ln_meta.get("judge") or ""),
                    _now_iso(),
                    hearing_id,
                ),
            )
            refreshed = conn.execute("SELECT * FROM hearings WHERE hearing_id = ?", (hearing_id,)).fetchone()
            if refreshed:
                self._sync_fts(conn, dict(refreshed))
        return self.get_hearing(hearing_id) or {}

    def load_transcript(self, hearing_id: str) -> dict[str, Any] | None:
        raw = self.get_hearing_raw(hearing_id)
        if not raw:
            return None
        tp = Path(str(raw.get("transcript_json_path") or ""))
        if tp.is_file():
            try:
                return json.loads(tp.read_text(encoding="utf-8"))
            except Exception:
                pass
        return None

    def load_waveform(self, hearing_id: str) -> list[float]:
        raw = self.get_hearing_raw(hearing_id)
        if not raw:
            return []
        wf_path = Path(str(raw.get("hearing_dir") or "")) / "waveform.json"
        if wf_path.is_file():
            try:
                data = json.loads(wf_path.read_text(encoding="utf-8"))
                bins = data.get("bins") if isinstance(data, dict) else []
                return [float(x) for x in bins] if isinstance(bins, list) else []
            except Exception:
                pass
        return []

    def mark_deleted_source(self, hearing_id: str) -> dict[str, Any] | None:
        """Non-destructively mark that original external `.trm` files vanished while keeping vaulted media intact."""
        now = _now_iso()
        with self._connect() as conn:
            conn.execute(
                "UPDATE hearings SET deleted_source_at = COALESCE(NULLIF(deleted_source_at, ''), ?), updated_at = ? WHERE hearing_id = ?",
                (now, now, hearing_id),
            )
        return self.get_hearing(hearing_id)

    # ── Search Folders (FTR Player Search Folders parity) ─────────────────

    def list_search_folders(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM search_folders ORDER BY priority ASC, name COLLATE NOCASE ASC"
            ).fetchall()
            return [dict(r) for r in rows]

    def add_search_folder(
        self,
        folder_path: Path | str,
        *,
        name: str | None = None,
        priority: int = 100,
        auto_import: bool = False,
    ) -> dict[str, Any]:
        p = Path(folder_path).expanduser().resolve()
        if not p.is_dir():
            raise FileNotFoundError(f"Search folder directory does not exist: {p}")
        fid = f"sf_{uuid.uuid4().hex[:10]}"
        label = (name or "").strip() or p.name or str(p)
        now = _now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO search_folders (folder_id, name, path, priority, auto_import, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(path) DO UPDATE SET name = excluded.name, priority = excluded.priority, auto_import = excluded.auto_import
                """,
                (fid, label, str(p), int(priority), 1 if auto_import else 0, now),
            )
            row = conn.execute("SELECT * FROM search_folders WHERE path = ?", (str(p),)).fetchone()
            return dict(row) if row else {}

    def remove_search_folder(self, folder_id_or_path: str) -> dict[str, Any]:
        key = str(folder_id_or_path or "").strip()
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM search_folders WHERE folder_id = ? OR path = ?", (key, key))
            return {"removed": cur.rowcount > 0, "key": key}

    def mark_search_folder_scanned(self, folder_id: str) -> None:
        with self._connect() as conn:
            conn.execute("UPDATE search_folders SET last_scanned_at = ? WHERE folder_id = ?", (_now_iso(), folder_id))

    def stats(self) -> dict[str, Any]:
        with self._connect() as conn:
            total = conn.execute("SELECT COUNT(*) FROM hearings").fetchone()[0]
            total_dur = conn.execute("SELECT COALESCE(SUM(duration_seconds), 0) FROM hearings").fetchone()[0]
            with_tx = conn.execute("SELECT COUNT(*) FROM hearings WHERE transcript_text != ''").fetchone()[0]
            sf_count = conn.execute("SELECT COUNT(*) FROM search_folders").fetchone()[0]
        total_bytes = 0
        try:
            for p in self.vault_dir.rglob("*"):
                if p.is_file():
                    total_bytes += p.stat().st_size
        except OSError:
            pass
        return {
            "vault_dir": str(self.vault_dir),
            "db_path": str(self.db_path),
            "total_hearings": int(total),
            "transcribed_hearings": int(with_tx),
            "total_duration_seconds": round(float(total_dur or 0.0), 1),
            "vault_size_mb": round(total_bytes / (1024 * 1024), 2),
            "search_folders_count": int(sf_count),
        }


def compute_sha256_bytes(text: str) -> str:
    import hashlib

    return hashlib.sha256(text.encode("utf-8")).hexdigest()
