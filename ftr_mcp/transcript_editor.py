"""Transcript Workbench & Multi-Version Sync Engine for Roshi's FTR Studio.

Handles:
  - Normalized turn/word loading with both elapsed time (`00:00:00.000`) and courtroom
    wall-clock time (`TUTC`/`TLOC`) per turn.
  - Non-destructive edits (`turn_edits`, Find & Replace, Rename Speaker, AI Modify, Reset to Raw)
    preserving `raw_text`, `raw_transcript.json`, and `correction_history`.
  - Honest uncertified 25-line / 28-line CSR-style court transcript preview + export generation
    (`COURT.txt`, `COURT.md`, `.txt`, `.md`, `.srt`, `.vtt`, `.json`) plus optional re-rendering
    of PDF/DOCX via `roshi-transcription-mcp`.
  - Complete Studio payload (`load_hearing_studio_payload`) for the interactive FTR Player UI.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import subprocess
from collections import Counter
from pathlib import Path
from typing import Any

from .audio import format_duration_hms, format_wall_clock_at
from .config import load_shared_speaker_rosters
from .policy import PrivacyPolicy
from .vault import HearingsVault


def _utc_now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _format_ts_ms(ms: int) -> str:
    ms = max(0, int(ms))
    s, rem = divmod(ms, 1000)
    h, s = divmod(s, 3600)
    m, s = divmod(s, 60)
    return f"{h:02d}:{m:02d}:{s:02d}.{rem:03d}"


def _format_srt_ts(ms: int) -> str:
    return _format_ts_ms(ms).replace(".", ",")


def _format_court_speaker_heading(speaker: str) -> str:
    clean = " ".join(str(speaker or "SPEAKER").strip().split())
    up = clean.upper()
    if up in ("THE COURT", "JUDGE", "THE CLERK", "BAILIFF"):
        return up
    return clean if clean.isupper() else f"{clean.upper()}:"


def render_court_transcript_pages(
    turns: list[dict[str, Any]],
    *,
    title: str,
    created_at: str = "",
    duration_display: str = "",
    court_location: str = "",
    case_number: str = "",
    judge: str = "",
    lines_per_page: int = 28,
    translated_to: str | None = None,
    bilingual_mode: str = "source_only",
    review_label: str | None = None,
) -> dict[str, Any]:
    """Render an honest, line-numbered, UNCERTIFIED automated transcript (25 or 28 lines/page)."""
    import textwrap

    lines_per_page = 25 if int(lines_per_page) == 25 else 28
    b_mode = str(bilingual_mode or "source_only").strip().lower()
    body_lines: list[dict[str, Any]] = []
    wrap_width = 58
    if turns:
        for t in turns:
            heading = _format_court_speaker_heading(str(t.get("speaker") or "SPEAKER"))
            txt = " ".join(str(t.get("text") or "").split())
            tr_txt = " ".join(str(t.get("translated_text") or "").split())
            if not txt and not tr_txt:
                continue
            render_primary = tr_txt if (b_mode == "translated_only" and tr_txt) else txt
            t_idx = t.get("turn_index", 0)
            s_ms = int(t.get("start_ms") or 0)
            if render_primary:
                first_prefix = f"               {heading} "
                wrapped = textwrap.wrap(
                    render_primary,
                    width=max(24, wrap_width - min(22, len(heading) + 1)),
                    break_long_words=True,
                    break_on_hyphens=False,
                ) or [render_primary]
                for idx_line, piece in enumerate(wrapped):
                    line_text = (
                        f"{first_prefix}{piece}" if idx_line == 0 else f"          {piece}"
                    )
                    body_lines.append({"text": line_text, "turn_index": t_idx, "start_ms": s_ms})
            if b_mode == "bilingual" and tr_txt:
                tag = str(t.get("target_language") or translated_to or "TR").strip().upper()[:8]
                tr_wrap = textwrap.wrap(
                    f"[{tag}] {tr_txt}",
                    width=max(24, wrap_width - 10),
                    break_long_words=True,
                    break_on_hyphens=False,
                ) or [f"[{tag}] {tr_txt}"]
                for tr_piece in tr_wrap:
                    body_lines.append({"text": f"          {tr_piece}", "turn_index": t_idx, "start_ms": s_ms})
    else:
        body_lines.append(
            {
                "text": "          [No transcript text attached yet — run Transcribe or Import Transcript.]",
                "turn_index": 0,
                "start_ms": 0,
            }
        )

    pages: list[dict[str, Any]] = []
    total_pages = max(1, (len(body_lines) + lines_per_page - 1) // lines_per_page)
    for p_idx in range(total_pages):
        chunk = body_lines[p_idx * lines_per_page : (p_idx + 1) * lines_per_page]
        numbered = []
        for li in range(lines_per_page):
            row = chunk[li] if li < len(chunk) else {"text": "", "turn_index": None, "start_ms": None}
            numbered.append(
                {
                    "line_no": li + 1,
                    "formatted": f"{li + 1:2d}  {row['text']}",
                    "text": row["text"],
                    "turn_index": row["turn_index"],
                    "start_ms": row["start_ms"],
                }
            )
        pages.append({"page_number": p_idx + 1, "total_pages": total_pages, "lines": numbered})

    header_block = [
        "======================================================================",
        f"HEARING : {title}",
    ]
    if case_number:
        header_block.append(f"CASE NO : {case_number}")
    if court_location:
        header_block.append(f"LOCATION: {court_location}")
    if judge:
        header_block.append(f"JUDICIAL: {judge}")
    if created_at:
        header_block.append(f"RECORDED: {created_at}   DURATION: {duration_display}")
    if translated_to:
        header_block.append(f"LANG    : {translated_to} ({b_mode})")
    if review_label:
        header_block.append(f"STATUS  : {review_label}")
    header_block.append("======================================================================")

    txt_parts = [*header_block, ""]
    for pg in pages:
        txt_parts.append(f"--- Page {pg['page_number']} of {pg['total_pages']} ---")
        txt_parts.extend(ln["formatted"] for ln in pg["lines"])
        txt_parts.append("")
    full_txt = "\n".join(txt_parts)

    md_parts = [
        f"# {title}",
        "",
    ]
    if case_number or court_location:
        md_parts.append(f"- **Case / Location**: {case_number or '—'} | {court_location or '—'}")
    if created_at or duration_display:
        md_parts.append(f"- **Recorded**: {created_at or '—'} | **Duration**: {duration_display or '—'}")
    if translated_to or review_label:
        md_parts.append(f"- **Translation**: {translated_to or '—'} ({b_mode}) | **Notice**: {review_label or 'UNOFFICIAL AUTOMATED DRAFT'}")
    md_parts.append("")
    for pg in pages:
        md_parts.append(f"## Page {pg['page_number']} / {pg['total_pages']}")
        md_parts.append("```text")
        md_parts.extend(ln["formatted"] for ln in pg["lines"])
        md_parts.append("```")
        md_parts.append("")

    return {
        "lines_per_page": lines_per_page,
        "page_count": len(pages),
        "pages": pages,
        "text": full_txt,
        "markdown": "\n".join(md_parts),
    }


def format_transcript(
    transcript: dict[str, Any],
    fmt: str,
    *,
    title: str = "Court Hearing",
    bilingual_mode: str = "source_only",
    target_language: str | None = None,
) -> str:
    turns = transcript.get("turns") or []
    fmt = fmt.strip().lower()
    b_mode = str(bilingual_mode or "source_only").strip().lower()
    tag = str(target_language or "TR").strip().upper()[:8]

    def _turn_texts(t: dict[str, Any]) -> tuple[str, str]:
        orig = str(t.get("text") or "").strip()
        tr = str(t.get("translated_text") or "").strip()
        if b_mode == "translated_only" and tr:
            return tr, ""
        if b_mode == "bilingual" and tr:
            return orig, tr
        return orig, ""

    if fmt == "json":
        return json.dumps(transcript, indent=2, ensure_ascii=False) + "\n"
    if fmt == "srt":
        blocks = []
        for idx, t in enumerate(turns, start=1):
            s = _format_srt_ts(int(t.get("start_ms") or 0))
            e = _format_srt_ts(max(int(t.get("start_ms") or 0) + 500, int(t.get("end_ms") or 0)))
            main_txt, tr_txt = _turn_texts(t)
            body = f"{t.get('speaker', 'Speaker')}: {main_txt}"
            if tr_txt:
                body += f"\n[{tag}] {tr_txt}"
            blocks.append(f"{idx}\n{s} --> {e}\n{body}\n")
        return "\n".join(blocks)
    if fmt == "vtt":
        lines = ["WEBVTT", ""]
        for t in turns:
            s = _format_ts_ms(int(t.get("start_ms") or 0))
            e = _format_ts_ms(max(int(t.get("start_ms") or 0) + 500, int(t.get("end_ms") or 0)))
            main_txt, tr_txt = _turn_texts(t)
            lines.append(f"{s} --> {e}")
            lines.append(f"<v {t.get('speaker', 'Speaker')}>{main_txt}</v>")
            if tr_txt:
                lines.append(f"[{tag}] {tr_txt}")
            lines.append("")
        return "\n".join(lines)
    if fmt == "md":
        out = [f"# {title}", ""]
        for t in turns:
            wc = f" ({t['wall_clock_display']})" if t.get("wall_clock_display") else ""
            ch = f" · Ch {t['channel_index']}" if t.get("channel_index") else ""
            main_txt, tr_txt = _turn_texts(t)
            out.append(f"- **`[{t.get('start_display', '00:00:00.000')}{wc}{ch}]` {t.get('speaker', 'Speaker')}**: {main_txt}")
            if tr_txt:
                out.append(f"  > **[{tag}]** {tr_txt}")
        return "\n".join(out) + "\n"
    blocks_txt: list[str] = []
    for t in turns:
        main_txt, tr_txt = _turn_texts(t)
        blk = f"[{t.get('start_display', '00:00:00.000')}] {t.get('speaker', 'Speaker')}: {main_txt}"
        if tr_txt:
            blk += f"\n  [{tag}] {tr_txt}"
        blocks_txt.append(blk)
    return "\n\n".join(blocks_txt) + ("\n" if blocks_txt else "")


def discover_export_files(raw_row: dict[str, Any]) -> dict[str, str]:
    found: dict[str, str] = {}
    t_dir = Path(str(raw_row.get("transcript_dir") or raw_row.get("hearing_dir") or ""))
    if t_dir.is_dir():
        for k, name in (
            ("court_txt", "transcript_COURT.txt"),
            ("court_md", "transcript_COURT.md"),
            ("txt", "transcript.txt"),
            ("md", "transcript.md"),
            ("srt", "transcript.srt"),
            ("vtt", "transcript.vtt"),
            ("json", "transcript.json"),
        ):
            p = t_dir / name
            if p.is_file():
                found[k] = str(p)

    job_dir = Path(str(raw_row.get("transcription_job_dir") or ""))
    if job_dir.is_dir():
        out_dir = job_dir / "output"
        for sdir in ([out_dir, job_dir] if out_dir.is_dir() else [job_dir]):
            for item in sorted(sdir.iterdir()):
                if not item.is_file():
                    continue
                up = item.name.upper()
                if up.endswith("_COURT.PDF") and "pdf" not in found:
                    found["pdf"] = str(item)
                elif up.endswith("_COURT.DOCX") and "docx" not in found:
                    found["docx"] = str(item)
                elif up.endswith("_COURT.TXT") and "court_txt" not in found:
                    found["court_txt"] = str(item)
                elif up.endswith("_COURT.MD") and "court_md" not in found:
                    found["court_md"] = str(item)
                elif up.endswith("_TIMESTAMPED.MD") and "timestamped_md" not in found:
                    found["timestamped_md"] = str(item)
                elif up.endswith(".SRT") and "srt" not in found:
                    found["srt"] = str(item)
    return found


def load_normalized_transcript(vault: HearingsVault, raw_row: dict[str, Any]) -> dict[str, Any]:
    hid = raw_row["hearing_id"]
    loaded = vault.load_transcript(hid)
    wall_start = str(raw_row.get("wall_clock_start") or "")
    tz_off = int(raw_row.get("timezone_offset_seconds") or 0)

    if isinstance(loaded, dict) and isinstance(loaded.get("turns"), list):
        speakers_map: dict[str, str] = {}
        try:
            sp_obj = json.loads(raw_row.get("speakers_json") or "{}")
            if isinstance(sp_obj, dict):
                speakers_map = {str(k): str(v).strip() for k, v in sp_obj.items() if str(v or "").strip()}
        except Exception:
            pass
        turns: list[dict[str, Any]] = []
        for idx, t in enumerate(loaded["turns"]):
            if not isinstance(t, dict):
                continue
            nt = dict(t)
            nt["turn_index"] = len(turns)
            nt.setdefault("turn_id", f"T{len(turns) + 1:04d}")
            sid = int(nt.get("speaker_id") or 1)
            nt["speaker_id"] = sid
            sp = str(nt.get("speaker") or "").strip()
            if not sp or sp.lower() == "speaker":
                nt["speaker"] = speakers_map.get(str(sid)) or f"Speaker {sid}"
            nt.setdefault("raw_text", nt.get("text", ""))
            nt.setdefault("correction_history", [])
            nt["start_ms"] = int(nt.get("start_ms") or 0)
            nt["end_ms"] = int(nt.get("end_ms") or nt["start_ms"])
            nt["start_display"] = nt.get("start_display") or _format_ts_ms(nt["start_ms"])
            nt["end_display"] = nt.get("end_display") or _format_ts_ms(nt["end_ms"])
            if not nt.get("wall_clock_display") and wall_start:
                nt["wall_clock_display"] = format_wall_clock_at(wall_start, nt["start_ms"] / 1000.0)
            turns.append(nt)
        out = dict(loaded)
        out["turns"] = turns
        out["turn_count"] = len(turns)
        return out

    job_dir = Path(str(raw_row.get("transcription_job_dir") or ""))
    if job_dir.is_dir() and (job_dir / "turns.json").is_file():
        from .transcription_bridge import load_transcription_job_as_vault_transcript

        parsed, _ = load_transcription_job_as_vault_transcript(job_dir)
        if parsed:
            return parsed

    return {
        "source_engine": "None",
        "languages": ["en-US"],
        "word_count": 0,
        "turn_count": 0,
        "turns": [],
        "words": [],
        "text": "",
        "plain_text": "",
    }


def _sync_linked_transcription_job(
    job_dir: Path,
    turns: list[dict[str, Any]],
    *,
    speaker_renames: dict[str, str] | None = None,
    re_render: bool = True,
) -> dict[str, Any]:
    result: dict[str, Any] = {
        "job_dir": str(job_dir),
        "turns_json_updated": False,
        "speaker_map_updated": False,
        "rendered_formats": [],
        "render_error": "",
    }
    if not job_dir.is_dir():
        return result

    turns_path = job_dir / "turns.json"
    if turns_path.is_file():
        job_turns = json.loads(turns_path.read_text(encoding="utf-8"))
        if isinstance(job_turns, list):
            if len(job_turns) != len(turns):
                # Turn boundaries were stitched/repaired: rebuild clean turns.json preserving start/end/raw_text
                rebuilt: list[dict[str, Any]] = []
                for idx, t in enumerate(turns):
                    txt = str(t.get("text") or "").strip()
                    if not txt:
                        continue
                    rebuilt.append(
                        {
                            "turn_id": str(t.get("turn_id") or f"T{idx + 1:04d}"),
                            "start": round(float(t.get("start_ms") or 0) / 1000.0, 3),
                            "end": round(float(t.get("end_ms") or t.get("start_ms") or 0) / 1000.0, 3),
                            "cluster_id": str(t.get("cluster_id") or f"D{int(t.get('speaker_id') or 1)}"),
                            "text": txt,
                            "raw_text": str(t.get("raw_text") or txt),
                            "word_count": len(txt.split()),
                            "uncertain": bool(t.get("uncertain", False)),
                            "overlap_detected": bool(t.get("overlap_detected", False)),
                            "speaker_override": str(t.get("speaker") or "").strip() or None,
                            "correction_history": list(t.get("correction_history") or []),
                        }
                    )
                job_turns = rebuilt
            else:
                by_id = {str(t.get("turn_id") or ""): t for t in turns if t.get("turn_id")}
                for idx, jt in enumerate(job_turns):
                    if not isinstance(jt, dict):
                        continue
                    matched = by_id.get(str(jt.get("turn_id") or "")) or (turns[idx] if idx < len(turns) else None)
                    if not matched:
                        continue
                    jt.setdefault("raw_text", jt.get("text", ""))
                    new_text = str(matched.get("text") or "").strip()
                    new_spk = str(matched.get("speaker") or "").strip()
                    if new_text and jt.get("text") != new_text:
                        jt["text"] = new_text
                        jt["word_count"] = len(new_text.split())
                    if new_spk:
                        jt["speaker_override"] = new_spk
                    if matched.get("correction_history"):
                        jt["correction_history"] = matched["correction_history"]
            tmp = turns_path.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(job_turns, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            os.replace(tmp, turns_path)
            result["turns_json_updated"] = True

    smap_path = job_dir / "speaker_map.json"
    if speaker_renames and smap_path.is_file():
        try:
            smap = json.loads(smap_path.read_text(encoding="utf-8"))
            if isinstance(smap, dict):
                changed = False
                for _cid, info in smap.items():
                    if not isinstance(info, dict):
                        continue
                    cur = {str(info.get("name") or "").strip().lower(), str(info.get("court_label") or "").strip().lower()}
                    for old_s, new_s in speaker_renames.items():
                        if old_s.strip().lower() in cur:
                            info["name"] = new_s
                            info["court_label"] = new_s.upper()
                            info["confidence"] = "confirmed"
                            info["source"] = "manual_user"
                            changed = True
                if changed:
                    tmp = smap_path.with_suffix(".json.tmp")
                    tmp.write_text(json.dumps(smap, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
                    os.replace(tmp, smap_path)
                    result["speaker_map_updated"] = True
        except Exception:
            pass

    if re_render and result["turns_json_updated"]:
        from .transcription_bridge import detect_transcription_mcp

        det = detect_transcription_mcp()
        if det.get("ready"):
            cmd_base = [det["python_executable"], "-m", "diarization_mcp.cli"] if det.get("python_executable") else [det["cli_executable"]]
            cmd = [*cmd_base, "render", str(job_dir), "--formats", "pdf", "docx", "md", "txt", "timestamped_md", "srt"]
            env = dict(os.environ)
            env["PYTHONUTF8"] = "1"
            env["PYTHONIOENCODING"] = "utf-8"
            if det.get("plugin_dir"):
                pp = env.get("PYTHONPATH", "")
                env["PYTHONPATH"] = f"{det['plugin_dir']}{os.pathsep}{pp}" if pp else det["plugin_dir"]
            try:
                proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", env=env, timeout=180, check=False)
                if proc.returncode == 0:
                    result["rendered_formats"] = ["pdf", "docx", "md", "txt", "timestamped_md", "srt"]
                else:
                    result["render_error"] = (proc.stderr or proc.stdout or f"exit {proc.returncode}")[:300]
            except Exception as exc:
                result["render_error"] = str(exc)[:300]
    return result


def _persist_synced_transcript(
    vault: HearingsVault,
    raw: dict[str, Any],
    transcript: dict[str, Any],
    turns: list[dict[str, Any]],
    speakers_map: dict[str, str],
    *,
    speaker_renames: dict[str, str] | None = None,
    re_render_job: bool = True,
) -> tuple[dict[str, Any], list[str], dict[str, Any] | None]:
    transcript["turns"] = turns
    transcript["turn_count"] = len(turns)
    transcript["speakers"] = speakers_map
    transcript["text"] = "\n\n".join(f"[{t['start_display']}] {t['speaker']}: {t['text']}" for t in turns)
    transcript["plain_text"] = " ".join(t["text"] for t in turns)
    transcript["word_count"] = len(transcript["plain_text"].split())

    updated_pub = vault.save_transcript(raw["hearing_id"], transcript, speakers=speakers_map)
    folder = Path(str(updated_pub.get("transcript_dir") or updated_pub.get("hearing_dir") or raw["hearing_dir"]))
    folder.mkdir(parents=True, exist_ok=True)
    for fmt, fname in (("txt", "transcript.txt"), ("md", "transcript.md"), ("srt", "transcript.srt"), ("vtt", "transcript.vtt")):
        (folder / fname).write_text(format_transcript(transcript, fmt, title=updated_pub["title"]), encoding="utf-8")

    court_obj = render_court_transcript_pages(
        turns,
        title=updated_pub["title"],
        created_at=updated_pub.get("wall_clock_start") or updated_pub.get("date_str") or "",
        duration_display=format_duration_hms(float(updated_pub.get("duration_seconds") or 0.0)),
        court_location=updated_pub.get("court_location") or "",
        case_number=updated_pub.get("case_number") or "",
        judge=updated_pub.get("judge") or "",
    )
    (folder / "transcript_COURT.txt").write_text(court_obj["text"], encoding="utf-8")
    (folder / "transcript_COURT.md").write_text(court_obj["markdown"], encoding="utf-8")

    synced_files = [
        "vault.db (SQLite FTS5)",
        "transcript.json",
        "transcript.txt",
        "transcript.md",
        "transcript.srt",
        "transcript.vtt",
        "transcript_COURT.txt",
        "transcript_COURT.md",
    ]
    job_sync = None
    if raw.get("transcription_job_dir"):
        job_sync = _sync_linked_transcription_job(
            Path(str(raw["transcription_job_dir"])),
            turns,
            speaker_renames=speaker_renames,
            re_render=re_render_job,
        )
        if job_sync.get("turns_json_updated"):
            synced_files.append("job/turns.json")
        if job_sync.get("speaker_map_updated"):
            synced_files.append("job/speaker_map.json")
        for fmt in job_sync.get("rendered_formats", []):
            synced_files.append(f"job/output/* ({fmt.upper()})")
    return updated_pub, synced_files, job_sync


def load_hearing_studio_payload(
    vault: HearingsVault,
    policy: PrivacyPolicy,
    hearing_id: str,
    *,
    lines_per_page: int = 28,
) -> dict[str, Any]:
    """Build complete FTR Studio workbench payload (audio stems, breaks, log notes, transcript, exports)."""
    from .transcription_bridge import detect_unsure_speakers

    raw = vault.get_hearing_raw(hearing_id)
    if not raw:
        raise LookupError(f"Hearing {hearing_id!r} not found.")
    pub = vault.get_hearing(hearing_id)
    if not pub:
        raise LookupError(f"Hearing {hearing_id!r} not found.")

    transcript = load_normalized_transcript(vault, raw)
    red_turns: list[dict[str, Any]] = []
    speakers_seen: list[str] = []
    for t in transcript.get("turns", []):
        ct = dict(t)
        fallback = f"Speaker {int(ct.get('speaker_id') or 1)}"
        raw_sp = str(ct.get("speaker") or "").strip()
        ct["speaker"] = policy.redact_text(raw_sp if (raw_sp and raw_sp.lower() != "speaker") else fallback)
        ct["text"] = policy.redact_text(str(ct.get("text") or ""))
        ct["edited"] = bool(ct.get("correction_history"))
        if ct["speaker"] and ct["speaker"] not in speakers_seen:
            speakers_seen.append(ct["speaker"])
        red_turns.append(ct)

    red_words = [
        {**w, "word": policy.redact_text(str(w.get("word") or ""))}
        for w in (transcript.get("words") or [])
        if isinstance(w, dict)
    ]

    dur_display = format_duration_hms(float(pub.get("duration_seconds") or 0.0))
    court_obj = render_court_transcript_pages(
        red_turns,
        title=pub["title"],
        created_at=pub.get("wall_clock_start") or pub.get("date_str") or "",
        duration_display=dur_display,
        court_location=pub.get("court_location") or "",
        case_number=pub.get("case_number") or "",
        judge=pub.get("judge") or "",
        lines_per_page=lines_per_page,
    )

    has_audio = bool(raw.get("audio_path") and Path(str(raw["audio_path"])).is_file())
    mix_url = f"/api/v1/vault/audio/{pub['hearing_id']}" if has_audio else ""
    stems_map = pub.get("channel_stems") or {}
    chans_out: list[dict[str, Any]] = []
    for ch in pub.get("channels") or []:
        cidx = int(ch.get("channel_index") or ch.get("index") or 1)
        is_act = bool(ch.get("active", ch.get("is_active", True)))
        stem_entry = stems_map.get(str(cidx)) or stems_map.get(cidx)
        stem_path = stem_entry.get("path") if isinstance(stem_entry, dict) else stem_entry
        has_stem = bool(stem_path and Path(str(stem_path)).is_file())
        chans_out.append(
            {
                **ch,
                "index": cidx,
                "channel_index": cidx,
                "active": is_act,
                "is_active": is_act,
                "has_stem": has_stem,
                "stream_url": f"/api/v1/vault/audio/{pub['hearing_id']}/channel/{cidx}" if has_stem else "",
            }
        )

    exports = discover_export_files(raw)
    export_items: list[dict[str, Any]] = []
    for kind, label, mime in (
        ("pdf", "Court PDF", "application/pdf"),
        ("docx", "Court DOCX", "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
        ("court_txt", "Court TXT", "text/plain; charset=utf-8"),
        ("court_md", "Court MD", "text/markdown; charset=utf-8"),
        ("timestamped_md", "Timestamped MD", "text/markdown; charset=utf-8"),
        ("md", "Markdown", "text/markdown; charset=utf-8"),
        ("txt", "Plain Text", "text/plain; charset=utf-8"),
        ("srt", "SRT Subtitles", "text/plain; charset=utf-8"),
        ("vtt", "WebVTT", "text/vtt; charset=utf-8"),
        ("json", "JSON", "application/json; charset=utf-8"),
    ):
        ep = exports.get(kind)
        if not ep or not Path(ep).is_file():
            continue
        export_items.append(
            {
                "kind": kind,
                "label": label,
                "filename": Path(ep).name,
                "size_bytes": Path(ep).stat().st_size,
                "mime": mime,
                "url": f"/api/v1/vault/export/{pub['hearing_id']}/{kind}",
            }
        )

    analysis_data: dict[str, Any] = {}
    hdir = Path(str(raw.get("hearing_dir") or ""))
    if (hdir / "analysis.json").is_file():
        try:
            analysis_data = json.loads((hdir / "analysis.json").read_text(encoding="utf-8"))
        except Exception:
            pass

    waveform = vault.load_waveform(pub["hearing_id"])
    unsure = detect_unsure_speakers(red_turns)
    dismissed_q = set(transcript.get("dismissed_questions") or [])
    v_questions = build_verification_questions(red_turns, speakers_seen, dismissed_ids=dismissed_q)

    return {
        "status": "ok",
        "hearing": {**pub, "duration_display": dur_display},
        "has_audio": has_audio,
        "audio_url": mix_url,
        "channels": chans_out,
        "waveform": waveform,
        "speakers": speakers_seen,
        "turns": red_turns,
        "words": red_words,
        "turn_count": len(red_turns),
        "word_count": len(red_words) or int(transcript.get("word_count") or 0),
        "unsure_turns": unsure,
        "verification_questions": v_questions,
        "correction_count": sum(len(t.get("correction_history") or []) for t in red_turns),
        "edited_at": str(transcript.get("edited_at") or ""),
        "transcript": {
            "source_engine": transcript.get("source_engine", "None"),
            "languages": transcript.get("languages", ["en-US"]),
            "edited_at": str(transcript.get("edited_at") or ""),
        },
        "court": {
            "has_job_court_files": bool(exports.get("pdf") or exports.get("docx")),
            "lines_per_page": court_obj["lines_per_page"],
            "page_count": court_obj["page_count"],
            "pages": court_obj["pages"],
        },
        "exports": export_items,
        "translations": sorted(p.stem for p in (Path(str(raw.get("transcript_dir") or raw.get("hearing_dir") or "")) / "translations").glob("*.json"))
        if (Path(str(raw.get("transcript_dir") or raw.get("hearing_dir") or "")) / "translations").is_dir()
        else [],
        "analysis": analysis_data,
    }


def edit_and_sync_transcript(
    vault: HearingsVault,
    policy: PrivacyPolicy,
    hearing_id: str,
    *,
    turn_edits: list[dict[str, Any]] | None = None,
    find_text: str | None = None,
    replace_text: str | None = None,
    case_sensitive: bool = False,
    whole_word: bool = False,
    rename_speaker_from: str | None = None,
    rename_speaker_to: str | None = None,
    reason: str = "FTR Studio transcript edit",
    re_render_job: bool = True,
) -> dict[str, Any]:
    raw = vault.get_hearing_raw(hearing_id)
    if not raw:
        raise LookupError(f"Hearing {hearing_id!r} not found.")
    pub = vault.get_hearing(hearing_id)
    if not pub:
        raise LookupError(f"Hearing {hearing_id!r} not found.")

    transcript = load_normalized_transcript(vault, raw)
    turns: list[dict[str, Any]] = transcript.get("turns", [])
    if not turns:
        raise ValueError("This hearing has no editable transcript turns yet.")

    now = _utc_now_iso()
    edits_applied = 0
    speaker_renames: dict[str, str] = {}

    for edit in turn_edits or []:
        if not isinstance(edit, dict):
            continue
        tid = str(edit.get("turn_id") or "").strip()
        tidx = edit.get("turn_index")
        matched = next(
            (t for t in turns if (tid and t.get("turn_id") == tid) or (tidx is not None and int(t.get("turn_index", -1)) == int(tidx))),
            None,
        )
        if not matched:
            continue
        prev_text, prev_spk = str(matched.get("text") or ""), str(matched.get("speaker") or "")
        changed = False
        if edit.get("text") is not None and str(edit["text"]).strip() != prev_text:
            matched.setdefault("raw_text", prev_text)
            matched["text"] = str(edit["text"]).strip()
            changed = True
        if edit.get("speaker") is not None and str(edit["speaker"]).strip() and str(edit["speaker"]).strip() != prev_spk:
            matched["speaker"] = str(edit["speaker"]).strip()
            changed = True
        if changed:
            matched.setdefault("correction_history", []).append(
                {
                    "at": now,
                    "previous_text": prev_text,
                    "new_text": matched["text"],
                    "previous_speaker": prev_spk,
                    "new_speaker": matched["speaker"],
                    "reason": reason,
                }
            )
            edits_applied += 1

    if find_text:
        pat = rf"\b{re.escape(find_text)}\b" if whole_word else re.escape(find_text)
        rx = re.compile(pat, 0 if case_sensitive else re.IGNORECASE)
        repl = "" if replace_text is None else str(replace_text)
        for t in turns:
            prev_text = str(t.get("text") or "")
            upd = rx.sub(lambda _m: repl, prev_text)
            if upd != prev_text:
                t.setdefault("raw_text", prev_text)
                t["text"] = upd
                t.setdefault("correction_history", []).append(
                    {"at": now, "previous_text": prev_text, "new_text": upd, "reason": f"Find/Replace '{find_text}' -> '{repl}'"}
                )
                edits_applied += 1

    if rename_speaker_from and rename_speaker_to:
        src_low, dst_clean = rename_speaker_from.strip().lower(), rename_speaker_to.strip()
        if src_low and dst_clean:
            speaker_renames[rename_speaker_from.strip()] = dst_clean
            for t in turns:
                cur_sp = str(t.get("speaker") or "").strip()
                if cur_sp.lower() == src_low:
                    t["speaker"] = dst_clean
                    t.setdefault("correction_history", []).append(
                        {"at": now, "previous_speaker": cur_sp, "new_speaker": dst_clean, "reason": f"Rename '{cur_sp}' -> '{dst_clean}'"}
                    )
                    edits_applied += 1

    if edits_applied == 0:
        return {"status": "no_changes", "hearing_id": hearing_id, "edits_applied": 0, "synced_files": []}

    speakers_map: dict[str, str] = {}
    name_to_sid: dict[str, int] = {}
    for t in turns:
        sp = str(t.get("speaker") or "Speaker 1")
        if sp.lower() not in name_to_sid:
            sid = len(name_to_sid) + 1
            name_to_sid[sp.lower()] = sid
            speakers_map[str(sid)] = sp
        t["speaker_id"] = name_to_sid[sp.lower()]

    transcript["edited_at"] = now
    _, synced_files, job_sync = _persist_synced_transcript(
        vault, raw, transcript, turns, speakers_map, speaker_renames=speaker_renames or None, re_render_job=re_render_job
    )
    return {
        "status": "ok",
        "hearing_id": hearing_id,
        "edits_applied": edits_applied,
        "synced_files": synced_files,
        "job_sync": job_sync,
        "studio": load_hearing_studio_payload(vault, policy, hearing_id),
    }


def reset_transcript_to_original(
    vault: HearingsVault,
    policy: PrivacyPolicy,
    hearing_id: str,
    *,
    re_render_job: bool = True,
) -> dict[str, Any]:
    raw = vault.get_hearing_raw(hearing_id)
    if not raw:
        raise LookupError(f"Hearing {hearing_id!r} not found.")
    hdir = Path(str(raw.get("hearing_dir") or ""))
    raw_backup = hdir / "raw_transcript.json"
    restored: dict[str, Any] | None = None
    if raw_backup.is_file():
        try:
            loaded = json.loads(raw_backup.read_text(encoding="utf-8"))
            if isinstance(loaded, dict) and loaded.get("turns"):
                restored = loaded
        except Exception:
            restored = None

    if restored is None:
        cur = load_normalized_transcript(vault, raw)
        for idx, t in enumerate(cur.get("turns") or []):
            if t.get("raw_text"):
                t["text"] = str(t["raw_text"])
            hist = t.get("correction_history") or []
            if hist:
                orig_sp = next((h.get("previous_speaker") for h in hist if h.get("previous_speaker")), None)
                if orig_sp:
                    t["speaker"] = str(orig_sp)
            t["correction_history"] = []
            t["turn_index"] = idx
        cur["edited_at"] = ""
        restored = cur

    turns = restored.get("turns") or []
    speakers_map: dict[str, str] = {}
    name_to_sid: dict[str, int] = {}
    for idx, t in enumerate(turns):
        sp = str(t.get("speaker") or "Speaker 1").strip() or "Speaker 1"
        if sp.lower() not in name_to_sid:
            sid = len(name_to_sid) + 1
            name_to_sid[sp.lower()] = sid
            speakers_map[str(sid)] = sp
        t["speaker_id"] = name_to_sid[sp.lower()]
        t["turn_index"] = idx
        t["correction_history"] = []

    _, synced_files, _ = _persist_synced_transcript(
        vault, raw, restored, turns, speakers_map, speaker_renames=None, re_render_job=re_render_job
    )
    return {
        "status": "ok",
        "hearing_id": hearing_id,
        "synced_files": synced_files,
        "studio": load_hearing_studio_payload(vault, policy, hearing_id),
    }


SPEAKER_INFERENCE_SYSTEM_PROMPT = (
    "You are an objective courtroom & forensic speaker-identification analyst inside Roshi's FTR MCP. "
    "Always do your best to infer the exact name, courtroom title/role, or both for every speaker cluster based on full context: "
    "judicial roll-call / appearances at the start of the hearing, spoken self-introductions, greetings and direct-address reply pairing "
    "across nearby turns, physical FTR microphone channel tags (e.g. 'Mic Ch 8', 'Mic Ch 1', 'Mic Ch 5'), courtroom role cues "
    "(THE COURT / Judge, Counsel for Petitioner/Respondent, Petitioner/Respondent/Litigant, Witness, Courtroom Clerk, Bailiff), "
    "hearing metadata, and confirmed speakers.\n"
    "CRITICAL DIRECTIONALITY RULE: When cluster X addresses someone by name (e.g. Judge says 'Mr. Miller, are you able to do that?' "
    "or 'Ms. Mayberry, if you would like to be heard'), that name belongs to the OTHER cluster replying to X — NEVER to cluster X itself!\n"
    "CRITICAL PARTY-ROLE RULE: NEVER guess whether a named litigant is 'Petitioner' or 'Respondent' unless the transcript EXPLICITLY states "
    "that exact person's party role (e.g. consolidated family/DCSS hearings often have cross-roles!). If a speaker's name is known (e.g. 'Mr. Miller') "
    "but their party role is not 100% explicit, label them simply 'Mr. Miller' without guessing '(Petitioner)' or '(Respondent)'.\n"
    "Never leave a speaker as generic 'Speaker' / 'D2' / 'COUNSEL' when context supports an honest inferred name or role. "
    "Never fabricate a proper name not grounded in speech, direct address, or metadata/roster; when only a role/title is supported, use that title/role."
)

_GENERIC_SPEAKER_RE = re.compile(
    r"^(speaker(\s*\d+)?|d\d+|unknown(\s*speaker)?|unidentified(\s*speaker)?|caller(\s*\d+)?|participant(\s*\d+)?|channel\s*\d+|mic\s*\d+)$",
    re.IGNORECASE,
)

_NON_NAME_WORDS = {
    "the", "and", "that", "this", "what", "when", "where", "there", "here", "sorry", "sure", "okay",
    "fine", "good", "great", "right", "just", "going", "calling", "trying", "looking", "asking",
    "talking", "saying", "working", "waiting", "getting", "having", "making", "doing", "ready",
    "back", "still", "also", "very", "much", "really", "actually", "basically", "obviously",
    "court", "police", "office", "today", "tomorrow", "yesterday", "well", "hey", "hello", "hi",
    "thanks", "thank", "please", "listen", "everyone", "yeah", "yep", "nope", "yes", "no",
    "uh", "um", "sir", "maam", "honor", "counsel", "judge", "clerk", "bailiff",
}


def _is_generic_speaker(label: str | None) -> bool:
    s = str(label or "").strip()
    if not s:
        return True
    if _GENERIC_SPEAKER_RE.match(s):
        return True
    if re.fullmatch(r"[A-Za-z]+'(?:ll|re|ve|m|d|s|t)", s, re.IGNORECASE):
        return True
    return False


def _call_local_llm_json(
    system_prompt: str,
    user_prompt: str,
    *,
    max_tokens: int = 1200,
    temperature: float = 0.1,
    timeout: float = 90.0,
) -> tuple[dict[str, Any] | None, str | None]:
    """Call the active local LLM (e.g. Qwen3.8-27B via Roshi Model Manager) and parse JSON cleanly."""
    import ssl
    import urllib.request

    from .intelligence import _discover_running_local_llm, _extract_llm_json

    llm = _discover_running_local_llm()
    if not llm:
        return None, None
    ep = llm["endpoint"]
    chat_url = ep if ep.endswith("/chat/completions") else (f"{ep}/v1/chat/completions" if not ep.endswith("/v1") else f"{ep}/chat/completions")
    payload = {
        "model": llm["model"],
        "temperature": temperature,
        "max_tokens": max_tokens,
        "chat_template_kwargs": {"enable_thinking": False},
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
    }
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({}),
        urllib.request.HTTPSHandler(context=ssl._create_unverified_context()),
    )
    req = urllib.request.Request(
        chat_url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with opener.open(req, timeout=timeout) as resp:
            body = json.loads(resp.read().decode("utf-8"))
        content = str(body["choices"][0]["message"].get("content") or "").strip()
        return _extract_llm_json(content), llm.get("display_name") or llm.get("model")
    except Exception:
        return None, llm.get("display_name") or llm.get("model")


def _infer_clusters_via_local_llm(
    turns: list[dict[str, Any]],
    target_cks: list[str],
    *,
    cluster_key_fn: Any,
    known_map: dict[str, str],
    title: str = "",
    case_number: str = "",
    judge: str = "",
    reconcile_asr: bool = True,
) -> dict[str, Any]:
    """De-biased LLM-first pass (Qwen3.8-27B): infers speakers, repairs turn boundaries, and reconciles dual-ASR disagreements."""
    if not turns:
        return {"clusters": {}, "turn_fixes": [], "text_fixes": [], "llm_model": None}

    total = len(turns)
    if total <= 150:
        indices = list(range(total))
    else:
        mid_start = max(85, total // 2 - 20)
        indices = (
            list(range(0, 85))
            + list(range(mid_start, min(total - 25, mid_start + 40)))
            + list(range(max(0, total - 25), total))
        )

    lines: list[str] = []
    prev_i = -1
    for i in indices:
        if prev_i >= 0 and i > prev_i + 1:
            lines.append(f"... ({i - prev_i - 1} turns omitted) ...")
        prev_i = i
        t = turns[i]
        ck = cluster_key_fn(t)
        # De-biased: ONLY show manually locked labels; hide stale auto-guesses so Qwen3.8 reasons cleanly
        locked_sp = known_map.get(ck)
        ch_part = f" | Mic Ch {t['channel_index']}" if t.get("channel_index") else ""
        tag = f"{ck} / {locked_sp}{ch_part}" if locked_sp else f"{ck}{ch_part}"
        txt = " ".join(str(t.get("text") or "").split())
        if not txt:
            continue
        tidx = int(t.get("turn_index", i))
        line = f"turn={tidx} [{tag}] {txt[:300]}"
        if reconcile_asr:
            alts = t.get("alternatives") or []
            if alts and isinstance(alts[0], dict) and str(alts[0].get("text") or "").strip():
                alt_txt = " ".join(str(alts[0]["text"]).split())[:220]
                if alt_txt.lower() != txt.lower()[:220]:
                    line += f"\n    [ALT ASR ({alts[0].get('pass_name', 'parakeet')}): {alt_txt}]"
        lines.append(line)

    known_str = ", ".join(f"{k}={v}" for k, v in known_map.items())
    meta_bits = [f"Hearing title: {title or 'Courtroom FTR Hearing'}"]
    if case_number:
        meta_bits.append(f"Case number: {case_number}")
    if judge:
        meta_bits.append(f"Judge metadata: {judge}")

    asr_task = (
        "3. When a turn has an obvious ASR garble or [ALT ASR] shows a clearly more accurate phrasing or proper-name spelling "
        "(e.g. a dropped clause present in ALT ASR, or a name misheard as a homophone when the real name was already spoken in the roll call), "
        "list a conservative fix in text_fixes. NEVER invent new facts or paraphrase clean speech; only fix clear ASR recognition mistakes.\n"
        if reconcile_asr
        else ""
    )

    user_prompt = (
        "\n".join(meta_bits) + "\n"
        f"Locked manual labels: {known_str or 'None'}\n"
        f"Target clusters to identify/verify: {', '.join(target_cks) if target_cks else 'All'}\n\n"
        "Tasks:\n"
        "1. For each target cluster key, infer the most accurate courtroom Name, Title/Role, or Name (Title/Role) from full context "
        "(roll-call appearances, direct address, physical Mic Ch tags, and who replies to whom).\n"
        "   Never fabricate a proper name not grounded in the transcript or metadata.\n"
        "2. Check dialogue turns for OBVIOUS diarization speaker misattributions (using conversational flow AND physical Mic Ch tags). "
        "Only list high-confidence turn_fixes.\n"
        + asr_task
        + "\nReturn ONLY valid JSON with this exact schema:\n"
        '{"reasoning": "2-4 concise sentences tracing roll-call names, physical mics, who addresses whom, and each speaker\'s role", '
        '"clusters": {"<cluster_key>": {"label": "THE COURT or Name (Role)", "evidence": "short quote"}}, '
        '"turn_fixes": [{"turn_index": 2, "speaker": "Exact Speaker Label", "reason": "brief explanation"}], '
        '"text_fixes": [{"turn_index": 14, "text": "Corrected full turn text", "reason": "matched ALT ASR / roll-call name"}]}\n\n'
        "Transcript excerpt:\n" + "\n".join(lines)[:9500]
    )
    parsed, model_name = _call_local_llm_json(SPEAKER_INFERENCE_SYSTEM_PROMPT, user_prompt, max_tokens=1600, temperature=0.1, timeout=110.0)
    if not isinstance(parsed, dict):
        return {"clusters": {}, "turn_fixes": [], "text_fixes": [], "llm_model": model_name}
    if "clusters" in parsed or "turn_fixes" in parsed or "text_fixes" in parsed:
        return {
            "clusters": parsed.get("clusters") if isinstance(parsed.get("clusters"), dict) else {},
            "turn_fixes": parsed.get("turn_fixes") if isinstance(parsed.get("turn_fixes"), list) else [],
            "text_fixes": parsed.get("text_fixes") if isinstance(parsed.get("text_fixes"), list) else [],
            "reasoning": str(parsed.get("reasoning") or ""),
            "llm_model": model_name,
        }
    return {"clusters": parsed, "turn_fixes": [], "text_fixes": [], "llm_model": model_name}


def _plan_ai_modify_with_llm(
    instruction: str,
    turns: list[dict[str, Any]],
    speakers: list[str],
    title: str,
) -> dict[str, Any] | None:
    """Use the running local LLM (e.g. Qwen3.8-27B) to translate a natural-language edit request into a previewable plan."""
    sp_counts = Counter(str(t.get("speaker") or "Speaker 1") for t in turns)
    sp_summary = ", ".join(f'"{sp}" ({cnt} turns)' for sp, cnt in sp_counts.most_common())

    wanted_indices: set[int] = set(range(min(14, len(turns))))
    for m in re.finditer(r"\b(\d{1,4})\b", instruction):
        n = int(m.group(1))
        for cand in (n - 1, n):
            if 0 <= cand < len(turns):
                for j in range(max(0, cand - 2), min(len(turns), cand + 3)):
                    wanted_indices.add(j)
    instr_words = [w.lower() for w in re.findall(r"[A-Za-z]{4,}", instruction) if w.lower() not in _NON_NAME_WORDS]
    if instr_words:
        matches_added = 0
        for i, t in enumerate(turns):
            low_t = str(t.get("text") or "").lower()
            if any(w in low_t for w in instr_words[:10]):
                wanted_indices.add(i)
                matches_added += 1
                if matches_added >= 18:
                    break

    lines: list[str] = []
    for i in sorted(wanted_indices):
        t = turns[i]
        tidx = int(t.get("turn_index", i))
        ts = t.get("start_display") or ""
        sp = str(t.get("speaker") or "Speaker 1")
        ch = f" Ch{t['channel_index']}" if t.get("channel_index") else ""
        txt = " ".join(str(t.get("text") or "").split())
        lines.append(f"turn_index={tidx} (display #{i + 1}) [{ts}{ch}] [{sp}]: {txt[:220]}")

    system_prompt = (
        "You are a precise courtroom transcript & speaker editing assistant inside Roshi's FTR MCP. "
        "Convert the user's natural-language modification request into an exact, non-destructive JSON edit plan.\n"
        "Rules:\n"
        "- Use exact existing speaker names in speaker_renames[].from.\n"
        "- Use exact turn_index values shown in the transcript excerpt for turn_edits.\n"
        "- Only include changes the user explicitly requested or implied; never fabricate unrelated edits.\n"
        "- Return ONLY valid JSON with this exact schema:\n"
        '{"reasoning": "1-2 concise sentences", '
        '"summary": "1 crisp sentence describing the exact edits to apply", '
        '"speaker_renames": [{"from": "Exact Existing Speaker", "to": "New Speaker Name"}], '
        '"find_replaces": [{"find": "exact text to find", "replace": "replacement text", "case_sensitive": false}], '
        '"turn_edits": [{"turn_index": 0, "speaker": "Optional New Speaker", "text": "Optional Updated Text", "reason": "why"}]}'
    )
    user_prompt = (
        f"Hearing title: {title or 'Courtroom Hearing'}\n"
        f"Total turns: {len(turns)}\n"
        f"Current speakers: {sp_summary or 'None'}\n\n"
        f"USER INSTRUCTION:\n{instruction}\n\n"
        f"Relevant transcript turns:\n" + "\n".join(lines)[:4200]
    )
    parsed, model_name = _call_local_llm_json(system_prompt, user_prompt, max_tokens=800, temperature=0.1, timeout=60.0)
    if not isinstance(parsed, dict):
        return None
    parsed["engine"] = f"Local LLM ({model_name or 'local'})"
    return parsed


def _heuristic_parse_ai_modify(instruction: str, speakers: list[str], turns: list[dict[str, Any]]) -> dict[str, Any]:
    text = str(instruction or "").strip()
    speaker_renames: list[dict[str, str]] = []
    find_replaces: list[dict[str, Any]] = []
    turn_edits: list[dict[str, Any]] = []
    sp_by_low = {s.lower(): s for s in speakers}

    for m in re.finditer(
        r"(?:rename|change|label|set|call)\s+(?:speaker\s+)?['\"]?([^'\",;\n]+?)['\"]?\s+(?:to|as)\s+['\"]?([^'\",;\n]+?)['\"]?(?=\s*(?:,|;|and\s+|\.|$))",
        text,
        re.I,
    ):
        src, dst = m.group(1).strip().strip("'\""), m.group(2).strip().strip("'\"")
        matched = sp_by_low.get(src.lower()) or next((s for s in speakers if src.lower() in s.lower()), "")
        if matched and dst:
            speaker_renames.append({"from": matched, "to": dst})

    for m in re.finditer(r"(?:replace|fix|correct)\s+['\"]([^'\"]+)['\"]\s+(?:with|to|as)\s+['\"]([^'\"]+)['\"]", text, re.I):
        find_replaces.append({"find": m.group(1), "replace": m.group(2), "case_sensitive": False})

    for m in re.finditer(r"\bturn\s*#?(\d+)\s+(?:speaker\s+(?:to|is|as)|is|to)\s+['\"]?([A-Za-z][A-Za-z0-9 ()/_.-]{1,40})['\"]?", text, re.I):
        num = int(m.group(1))
        sp_val = m.group(2).strip().rstrip(".,;")
        idx = num - 1 if (1 <= num <= len(turns)) else num
        if 0 <= idx < len(turns):
            turn_edits.append({"turn_index": int(turns[idx].get("turn_index", idx)), "speaker": sp_val, "reason": "Direct user turn instruction"})

    return {
        "summary": "Parsed edit plan locally (start Qwen3.8 in Roshi Model Manager for complex natural-language edits).",
        "speaker_renames": speaker_renames,
        "find_replaces": find_replaces,
        "turn_edits": turn_edits,
        "engine": "Local Rule Parser",
    }


def ai_modify_transcript(
    vault: HearingsVault,
    policy: PrivacyPolicy,
    hearing_id: str,
    *,
    instruction: str = "",
    apply: bool = False,
    provided_plan: dict[str, Any] | None = None,
    re_render_job: bool = True,
) -> dict[str, Any]:
    raw = vault.get_hearing_raw(hearing_id)
    if not raw:
        raise LookupError(f"Hearing {hearing_id!r} not found.")
    pub = vault.get_hearing(hearing_id)
    if not pub:
        raise LookupError(f"Hearing {hearing_id!r} not found.")

    transcript = load_normalized_transcript(vault, raw)
    turns: list[dict[str, Any]] = transcript.get("turns", [])
    if not turns:
        raise ValueError("This hearing has no transcript turns yet.")
    speakers = sorted({str(t.get("speaker") or "Speaker 1") for t in turns})
    clean_instr = str(instruction or "").strip()

    if isinstance(provided_plan, dict) and (
        provided_plan.get("speaker_renames") or provided_plan.get("find_replaces") or provided_plan.get("turn_edits")
    ):
        plan = dict(provided_plan)
    else:
        if not clean_instr:
            raise ValueError("Please describe how you want the transcript or speakers modified.")
        plan = _plan_ai_modify_with_llm(clean_instr, turns, speakers, str(pub.get("title") or ""))
        if not plan:
            plan = _heuristic_parse_ai_modify(clean_instr, speakers, turns)

    turn_by_idx = {int(t.get("turn_index", i)): t for i, t in enumerate(turns)}
    norm_renames: list[dict[str, Any]] = []
    for x in (plan.get("speaker_renames") or []):
        if isinstance(x, dict) and x.get("from") and x.get("to") and x["from"] != x["to"]:
            cnt = sum(1 for t in turns if str(t.get("speaker") or "").strip().lower() == str(x["from"]).strip().lower())
            if cnt > 0:
                norm_renames.append({"from": str(x["from"]).strip(), "to": str(x["to"]).strip(), "affected_turns": cnt})

    norm_replaces: list[dict[str, Any]] = []
    for x in (plan.get("find_replaces") or []):
        if isinstance(x, dict) and x.get("find") and x.get("find") != x.get("replace"):
            cs = bool(x.get("case_sensitive", False))
            rx = re.compile(re.escape(str(x["find"])), 0 if cs else re.IGNORECASE)
            cnt = sum(len(rx.findall(str(t.get("text") or ""))) for t in turns)
            if cnt > 0:
                norm_replaces.append({"find": str(x["find"]), "replace": str(x.get("replace") or ""), "case_sensitive": cs, "matches": cnt})

    norm_turn_edits: list[dict[str, Any]] = []
    for x in (plan.get("turn_edits") or []):
        if not isinstance(x, dict) or "turn_index" not in x:
            continue
        try:
            tidx = int(x["turn_index"])
        except Exception:
            continue
        if tidx not in turn_by_idx:
            continue
        orig = turn_by_idx[tidx]
        ed: dict[str, Any] = {
            "turn_index": tidx,
            "timestamp": orig.get("start_display") or "",
            "previous_speaker": str(orig.get("speaker") or ""),
            "previous_text": str(orig.get("text") or ""),
            "reason": str(x.get("reason") or "AI-directed edit").strip(),
        }
        has_chg = False
        if x.get("speaker") and str(x["speaker"]).strip() != ed["previous_speaker"]:
            ed["speaker"] = str(x["speaker"]).strip()
            has_chg = True
        if x.get("text") is not None and str(x["text"]).strip() and str(x["text"]).strip() != ed["previous_text"]:
            ed["text"] = str(x["text"]).strip()
            has_chg = True
        if has_chg:
            norm_turn_edits.append(ed)

    normalized_plan = {
        "summary": str(plan.get("summary") or "Proposed transcript & speaker modifications."),
        "engine": str(plan.get("engine") or "Local LLM"),
        "speaker_renames": norm_renames,
        "find_replaces": norm_replaces,
        "turn_edits": norm_turn_edits,
        "total_actions": len(norm_renames) + len(norm_replaces) + len(norm_turn_edits),
    }
    if not apply:
        return {"status": "preview", "hearing_id": hearing_id, "instruction": clean_instr, "plan": normalized_plan}

    total_edits = 0
    reason_tag = f"AI Modify: {clean_instr[:80]}" if clean_instr else "AI Modify"
    for rn in norm_renames:
        r = edit_and_sync_transcript(
            vault, policy, hearing_id, rename_speaker_from=rn["from"], rename_speaker_to=rn["to"], reason=reason_tag, re_render_job=False
        )
        total_edits += int(r.get("edits_applied") or 0)
    for fr in norm_replaces:
        r = edit_and_sync_transcript(
            vault, policy, hearing_id, find_text=fr["find"], replace_text=fr.get("replace", ""), case_sensitive=bool(fr.get("case_sensitive", False)), reason=reason_tag, re_render_job=False
        )
        total_edits += int(r.get("edits_applied") or 0)
    if norm_turn_edits:
        r = edit_and_sync_transcript(
            vault, policy, hearing_id, turn_edits=norm_turn_edits, reason=reason_tag, re_render_job=re_render_job
        )
        total_edits += int(r.get("edits_applied") or 0)
    elif total_edits > 0 and re_render_job and raw.get("transcription_job_dir"):
        cur_tr = load_normalized_transcript(vault, vault.get_hearing_raw(hearing_id) or raw)
        _sync_linked_transcription_job(
            Path(str(raw["transcription_job_dir"])),
            cur_tr.get("turns") or [],
            speaker_renames={rn["from"]: rn["to"] for rn in norm_renames} or None,
            re_render=True,
        )

    return {
        "status": "applied" if total_edits > 0 else "no_changes",
        "hearing_id": hearing_id,
        "edits_applied": total_edits,
        "plan": normalized_plan,
        "studio": load_hearing_studio_payload(vault, policy, hearing_id),
    }


def reanalyze_speakers_in_transcript(
    vault: HearingsVault,
    policy: PrivacyPolicy,
    hearing_id: str,
    *,
    re_render_job: bool = True,
    use_local_llm: bool = True,
    reconcile_asr: bool = True,
) -> dict[str, Any]:
    """De-biased LLM-first speaker inference (Qwen3.8-27B), turn-boundary repair, dual-ASR reconciliation & synced re-render."""
    raw = vault.get_hearing_raw(hearing_id)
    if not raw:
        raise LookupError(f"Hearing {hearing_id!r} not found.")
    pub = vault.get_hearing(hearing_id)
    if not pub:
        raise LookupError(f"Hearing {hearing_id!r} not found.")

    transcript = load_normalized_transcript(vault, raw)
    turns = transcript.get("turns") or []
    if not turns:
        raise ValueError("No transcript turns to analyze.")

    # Ensure physical FTR channel tags & shattered mid-sentence fragment stitching are applied first
    try:
        from .transcription_bridge import _stitch_shattered_turns, _tag_dominant_ftr_channels

        if not any(t.get("channel_index") is not None for t in turns):
            _tag_dominant_ftr_channels(turns, pub)
        before_len = len(turns)
        turns = _stitch_shattered_turns(turns)
        stitched_count = max(0, before_len - len(turns))
    except Exception:
        stitched_count = 0

    def _cluster_key(t: dict[str, Any]) -> str:
        cid = str(t.get("cluster_id") or "").strip()
        if cid:
            return f"c:{cid}"
        return f"s:{int(t.get('speaker_id') or 1)}"

    all_clusters: list[str] = []
    for t in turns:
        ck = _cluster_key(t)
        if ck not in all_clusters:
            all_clusters.append(ck)

    # Step 1: Discover ONLY manually user-confirmed speaker names per cluster (user edits always win)
    cluster_manual_votes: dict[str, Counter[str]] = {}
    cluster_prior_auto: dict[str, Counter[str]] = {}
    for t in turns:
        ck = _cluster_key(t)
        sp = str(t.get("speaker") or "").strip()
        if not _is_generic_speaker(sp):
            hist = t.get("correction_history") or []
            has_manual = any("re-analysis" not in str(h.get("reason") or "").lower() for h in hist)
            has_reanalysis = any("re-analysis" in str(h.get("reason") or "").lower() for h in hist)
            if has_manual:
                cluster_manual_votes.setdefault(ck, Counter())[sp] += 4
            elif not has_reanalysis:
                cluster_prior_auto.setdefault(ck, Counter())[sp] += 1

    cluster_resolved: dict[str, tuple[str, str]] = {}
    for ck, votes in cluster_manual_votes.items():
        winner, _ = votes.most_common(1)[0]
        cluster_resolved[ck] = (winner, "user_cluster_propagation")

    # Step 2: De-biased flagship local LLM pass FIRST across all non-manually-locked clusters
    llm_turn_fixes: list[dict[str, Any]] = []
    llm_text_fixes: list[dict[str, Any]] = []
    llm_model_used: str | None = None
    unconfirmed_cks = [ck for ck in all_clusters if ck not in cluster_resolved]
    if use_local_llm and unconfirmed_cks:
        known_simple = {ck: val[0] for ck, val in cluster_resolved.items()}
        llm_pack = _infer_clusters_via_local_llm(
            turns,
            unconfirmed_cks,
            cluster_key_fn=_cluster_key,
            known_map=known_simple,
            title=str(pub.get("title") or ""),
            case_number=str(pub.get("case_number") or ""),
            judge=str(pub.get("judge") or ""),
            reconcile_asr=reconcile_asr,
        )
        llm_model_used = llm_pack.get("llm_model")
        llm_clusters = llm_pack.get("clusters") or {}
        llm_turn_fixes = llm_pack.get("turn_fixes") or []
        llm_text_fixes = llm_pack.get("text_fixes") or []
        for ck in unconfirmed_cks:
            entry = llm_clusters.get(ck)
            if isinstance(entry, dict):
                lbl = str(entry.get("label") or "").strip()
                if lbl and not _is_generic_speaker(lbl):
                    cluster_resolved[ck] = (lbl, "context_llm")

    # Preserve non-generic prior auto labels for clusters the LLM didn't resolve
    for ck, votes in cluster_prior_auto.items():
        if ck not in cluster_resolved:
            winner, _ = votes.most_common(1)[0]
            cluster_resolved[ck] = (winner, "prior_auto")

    # Step 3: Deterministic courtroom heuristic fallback for any still-unresolved clusters
    ch_labels = {
        int(c.get("channel_index") or c.get("index") or 0): str(c.get("label") or "").strip()
        for c in (pub.get("channels") or [])
        if isinstance(c, dict) and str(c.get("label") or "").strip() and not _is_generic_speaker(str(c.get("label") or ""))
    }
    intro_re = re.compile(r"\b(?:this is|my name is|i am|i'm)\s+([A-Z][a-z]{2,18})\b")
    judge_cue = re.compile(r"\b(the\s+court\s+(?:orders|finds|calls)|all\s+rise|case\s+is\s+called|appearances\s+please)\b", re.I)
    clerk_cue = re.compile(r"\b(calling\s+line|raise\s+your\s+right\s+hand|do\s+you\s+solemnly\s+swear)\b", re.I)
    for t in turns:
        ck = _cluster_key(t)
        if ck in cluster_resolved:
            continue
        cidx = t.get("channel_index")
        if cidx and int(cidx) in ch_labels:
            cluster_resolved[ck] = (ch_labels[int(cidx)], "ftr_channel_label")
            continue
        txt = str(t.get("text") or "")
        m_intro = intro_re.search(txt)
        if m_intro and m_intro.group(1).lower() not in _NON_NAME_WORDS:
            cluster_resolved[ck] = (m_intro.group(1), "self_intro")
        elif judge_cue.search(txt):
            lbl = f"THE COURT ({pub['judge']})" if pub.get("judge") else "THE COURT"
            cluster_resolved[ck] = (lbl, "role_heuristic")
        elif clerk_cue.search(txt):
            cluster_resolved[ck] = ("Courtroom Clerk", "role_heuristic")

    # Step 4: Apply resolved cluster labels, LLM turn-boundary repairs & dual-ASR text reconciliations
    now = _utc_now_iso()
    turns_updated = stitched_count
    speaker_renames: dict[str, str] = {}
    inferences: list[dict[str, Any]] = []
    recorded_ck: set[str] = set()

    for t in turns:
        ck = _cluster_key(t)
        cur_sp = str(t.get("speaker") or "").strip()
        hist = t.get("correction_history") or []
        has_manual = any("re-analysis" not in str(h.get("reason") or "").lower() for h in hist)
        is_replaceable = _is_generic_speaker(cur_sp) or (
            not has_manual and ck in cluster_resolved and cluster_resolved[ck][1] == "context_llm"
        )
        if ck in cluster_resolved and is_replaceable:
            new_sp, method = cluster_resolved[ck]
            if new_sp != cur_sp:
                old_disp = cur_sp or f"Speaker {int(t.get('speaker_id') or 1)}"
                t.setdefault("correction_history", []).append(
                    {
                        "at": now,
                        "reason": f"Speaker diarization re-analysis ({method})",
                        "previous_speaker": old_disp,
                        "new_speaker": new_sp,
                    }
                )
                speaker_renames[old_disp] = new_sp
                t["speaker"] = new_sp
                t["speaker_provenance"] = method
                turns_updated += 1
                if ck not in recorded_ck:
                    recorded_ck.add(ck)
                    inferences.append({"cluster": ck, "from": old_disp, "to": new_sp, "method": method})

    turn_by_idx = {int(t.get("turn_index", i)): t for i, t in enumerate(turns)}
    for fix in llm_turn_fixes:
        if not isinstance(fix, dict):
            continue
        try:
            tidx = int(fix.get("turn_index"))
        except Exception:
            continue
        new_sp = str(fix.get("speaker") or "").strip()
        if not new_sp or _is_generic_speaker(new_sp) or tidx not in turn_by_idx:
            continue
        t = turn_by_idx[tidx]
        if any("re-analysis" not in str(h.get("reason") or "").lower() for h in (t.get("correction_history") or [])):
            continue
        cur_sp = str(t.get("speaker") or "").strip()
        if cur_sp.lower() == new_sp.lower():
            continue
        fix_reason = str(fix.get("reason") or "contextual turn-boundary repair").strip()
        t.setdefault("correction_history", []).append(
            {
                "at": now,
                "reason": f"Speaker diarization re-analysis (context_llm_turn_repair: {fix_reason})",
                "previous_speaker": cur_sp,
                "new_speaker": new_sp,
            }
        )
        t["speaker"] = new_sp
        t["speaker_provenance"] = "context_llm_turn_repair"
        turns_updated += 1
        inferences.append({"turn_index": tidx, "from": cur_sp, "to": new_sp, "method": "context_llm_turn_repair", "reason": fix_reason})

    for tfix in llm_text_fixes:
        if not isinstance(tfix, dict):
            continue
        try:
            tidx = int(tfix.get("turn_index"))
        except Exception:
            continue
        new_txt = str(tfix.get("text") or "").strip()
        if not new_txt or tidx not in turn_by_idx:
            continue
        t = turn_by_idx[tidx]
        if any("re-analysis" not in str(h.get("reason") or "").lower() for h in (t.get("correction_history") or [])):
            continue
        cur_txt = str(t.get("text") or "").strip()
        if cur_txt == new_txt:
            continue
        fix_reason = str(tfix.get("reason") or "dual-ASR reconciliation").strip()
        t.setdefault("raw_text", cur_txt)
        t.setdefault("correction_history", []).append(
            {
                "at": now,
                "reason": f"Speaker diarization re-analysis (dual_asr_reconcile: {fix_reason})",
                "previous_text": cur_txt,
                "new_text": new_txt,
            }
        )
        t["text"] = new_txt
        t["word_count"] = len(new_txt.split())
        turns_updated += 1
        inferences.append({"turn_index": tidx, "method": "dual_asr_reconcile", "reason": fix_reason})

    speakers_map: dict[str, str] = {}
    name_to_sid: dict[str, int] = {}
    for idx, t in enumerate(turns):
        t["turn_index"] = idx
        t["turn_id"] = f"T{idx + 1:04d}"
        sp = str(t.get("speaker") or "Speaker 1").strip() or "Speaker 1"
        t["speaker"] = sp
        if sp.lower() not in name_to_sid:
            sid = len(name_to_sid) + 1
            name_to_sid[sp.lower()] = sid
            speakers_map[str(sid)] = sp
        t["speaker_id"] = name_to_sid[sp.lower()]

    if turns_updated > 0:
        transcript["edited_at"] = now

    _, synced_files, job_sync = _persist_synced_transcript(
        vault, raw, transcript, turns, speakers_map, speaker_renames=speaker_renames or None, re_render_job=re_render_job
    )
    return {
        "status": "ok",
        "hearing_id": hearing_id,
        "llm_model": llm_model_used,
        "turns_updated": turns_updated,
        "stitched_fragments": stitched_count,
        "speakers_updated": turns_updated,
        "inferences": inferences,
        "inferred_speakers": {k: v[0] for k, v in cluster_resolved.items()},
        "synced_files": synced_files,
        "job_sync": job_sync,
        "studio": load_hearing_studio_payload(vault, policy, hearing_id),
    }


_HONORIFIC_NAME_RE = re.compile(r"\b(Mr\.?|Mrs\.?|Ms\.?|Miss|Dr\.?|Judge)\s+([A-Z][a-z]{2,20})\b")


def build_verification_questions(
    turns: list[dict[str, Any]],
    speakers: list[str],
    *,
    dismissed_ids: set[str] | None = None,
) -> list[dict[str, Any]]:
    """Generate actionable post-transcription Q&A cards with voice-clip playback for ambiguous speakers, roles, and proper-name spellings."""
    dismissed = set(dismissed_ids or set())
    questions: list[dict[str, Any]] = []
    if not turns:
        return questions

    # Group turns by current speaker label and track whether manually confirmed by user
    by_sp: dict[str, list[dict[str, Any]]] = {}
    sp_manual: dict[str, bool] = {}
    for t in turns:
        sp = str(t.get("speaker") or "Speaker 1").strip()
        by_sp.setdefault(sp, []).append(t)
        hist = t.get("correction_history") or []
        if any(
            ("re-analysis" not in str(h.get("reason") or "").lower())
            and (h.get("new_speaker") or h.get("previous_speaker"))
            for h in hist
        ):
            sp_manual[sp] = True

    def _best_clip(sp_turns: list[dict[str, Any]]) -> tuple[float, float, str, str]:
        # Pick a clear 3-10s sample utterance from this speaker
        best = max(
            sp_turns,
            key=lambda x: min(10000, max(1000, int(x.get("end_ms") or 0) - int(x.get("start_ms") or 0))) + min(40, int(x.get("word_count") or 0)) * 80,
        )
        s_sec = max(0.0, float(best.get("start_ms") or 0) / 1000.0)
        e_sec = min(s_sec + 8.0, max(s_sec + 2.5, float(best.get("end_ms") or 0) / 1000.0))
        quote = " ".join(str(best.get("text") or "").split())[:150]
        ts = str(best.get("start_display") or "")
        return round(s_sec, 2), round(e_sec, 2), quote, ts

    # 1. Speaker identity / party-role confirmation questions (skip manually confirmed speakers and THE COURT)
    for sp, sp_turns in by_sp.items():
        if sp_manual.get(sp):
            continue
        low = sp.lower()
        if low in ("the court", "judge", "the clerk", "bailiff") or low.startswith("the court"):
            continue
        s_sec, e_sec, quote, ts = _best_clip(sp_turns)
        qid = f"spk:{low}"
        if qid in dismissed:
            continue

        if _is_generic_speaker(sp) or low in ("counsel", "attorney", "witness", "litigant"):
            questions.append(
                {
                    "id": qid,
                    "kind": "speaker_identity",
                    "target_speaker": sp,
                    "prompt": f"Who is \"{sp}\" ({len(sp_turns)} turn{'s' if len(sp_turns) != 1 else ''})?",
                    "clip_start_sec": s_sec,
                    "clip_end_sec": e_sec,
                    "timestamp": ts,
                    "quote": quote,
                    "options": ["THE COURT", "Respondent", "Petitioner", "Counsel for Respondent", "Counsel for Petitioner", "Courtroom Clerk", "Witness"],
                    "placeholder": "Type exact name & role (e.g. Ms. Mayberry (Counsel))…",
                }
            )
        else:
            # Named speaker (e.g. "Mr. Miller" or auto-guessed "Mr. Miller (Petitioner)"): ask user to confirm exact role!
            base_name = re.sub(r"\s*\([^)]*\)\s*$", "", sp).strip()
            opts = [
                f"{base_name} (Respondent)",
                f"{base_name} (Petitioner)",
                f"{base_name} (Counsel for Respondent)",
                f"{base_name} (Counsel for Petitioner)",
                f"{base_name} (Witness)",
                base_name,
            ]
            # Put current label last or keep distinct
            opts = list(dict.fromkeys(opts))
            questions.append(
                {
                    "id": qid,
                    "kind": "speaker_role",
                    "target_speaker": sp,
                    "prompt": f"Confirm role for \"{sp}\" ({len(sp_turns)} turn{'s' if len(sp_turns) != 1 else ''}) — is {base_name} the Respondent, Petitioner, or Counsel?",
                    "clip_start_sec": s_sec,
                    "clip_end_sec": e_sec,
                    "timestamp": ts,
                    "quote": quote,
                    "options": opts,
                    "placeholder": f"Or type exact label for {base_name}…",
                }
            )

    # 2. Proper-name ASR spelling conflicts between primary pass and ALT ASR pass (e.g. "Ms. Mozaffi" vs "Ms. Mozaki" / "Nozaki")
    seen_name_conflicts: set[str] = set()
    for t in turns:
        alts = t.get("alternatives") or []
        if not alts or not isinstance(alts[0], dict):
            continue
        txt = str(t.get("text") or "")
        alt_txt = str(alts[0].get("text") or "")
        if not alt_txt:
            continue
        p_names = [(m.group(1), m.group(2)) for m in _HONORIFIC_NAME_RE.finditer(txt)]
        a_names = [(m.group(1), m.group(2)) for m in _HONORIFIC_NAME_RE.finditer(alt_txt)]
        if not p_names or not a_names:
            continue
        from difflib import SequenceMatcher

        for hon1, sur1 in p_names:
            if sur1.lower() in seen_name_conflicts or sur1.lower() in _NON_NAME_WORDS:
                continue
            # Check if ALT ASR has a similar-sounding different surname spelling
            for _hon2, sur2 in a_names:
                if sur1.lower() == sur2.lower():
                    break
                sim = SequenceMatcher(None, sur1.lower(), sur2.lower()).ratio()
                if 0.42 <= sim < 0.99:
                    qid = f"spell:{sur1.lower()}"
                    if qid in dismissed:
                        continue
                    seen_name_conflicts.add(sur1.lower())
                    s_sec = max(0.0, float(t.get("start_ms") or 0) / 1000.0)
                    e_sec = min(s_sec + 8.0, max(s_sec + 3.0, float(t.get("end_ms") or 0) / 1000.0))
                    questions.append(
                        {
                            "id": qid,
                            "kind": "spelling",
                            "find_text": sur1,
                            "prompt": f"Verify surname spelling: ASR heard \"{hon1} {sur1}\" vs \"{sur2}\" — how should \"{sur1}\" be spelled?",
                            "clip_start_sec": round(s_sec, 2),
                            "clip_end_sec": round(e_sec, 2),
                            "timestamp": str(t.get("start_display") or ""),
                            "quote": " ".join(txt.split())[:160],
                            "options": [sur1, sur2],
                            "placeholder": "Type exact spelling (replaces across whole transcript)…",
                        }
                    )
                    break

    return questions[:10]


def answer_verification_question(
    vault: HearingsVault,
    policy: PrivacyPolicy,
    hearing_id: str,
    *,
    question_id: str,
    kind: str = "",
    answer: str = "",
    target_speaker: str = "",
    find_text: str = "",
    dismiss: bool = False,
    re_render_job: bool = True,
) -> dict[str, Any]:
    """Apply a user's answer (or dismissal) to a post-transcription Verification Question and sync all formats."""
    raw = vault.get_hearing_raw(hearing_id)
    if not raw:
        raise LookupError(f"Hearing {hearing_id!r} not found.")
    pub = vault.get_hearing(hearing_id)
    if not pub:
        raise LookupError(f"Hearing {hearing_id!r} not found.")

    clean_ans = str(answer or "").strip()
    qid = str(question_id or "").strip()

    if not dismiss and clean_ans:
        if kind in ("speaker_identity", "speaker_role") and target_speaker:
            if clean_ans != target_speaker:
                edit_and_sync_transcript(
                    vault,
                    policy,
                    hearing_id,
                    rename_speaker_from=target_speaker,
                    rename_speaker_to=clean_ans,
                    reason="User verified speaker identity",
                    re_render_job=re_render_job,
                )
            else:
                # Confirm existing speaker label as manually verified so question doesn't reappear
                tr = load_normalized_transcript(vault, vault.get_hearing_raw(hearing_id) or raw)
                now = _utc_now_iso()
                for t in tr.get("turns") or []:
                    if str(t.get("speaker") or "").strip().lower() == target_speaker.strip().lower():
                        t.setdefault("correction_history", []).append(
                            {"at": now, "previous_speaker": target_speaker, "new_speaker": clean_ans, "reason": "User confirmed speaker identity"}
                        )
                vault.save_transcript(hearing_id, tr, speakers=tr.get("speakers"))
        elif kind == "spelling" and find_text:
            if clean_ans != find_text:
                edit_and_sync_transcript(
                    vault,
                    policy,
                    hearing_id,
                    find_text=find_text,
                    replace_text=clean_ans,
                    case_sensitive=False,
                    whole_word=True,
                    reason=f"User verified spelling '{find_text}' -> '{clean_ans}'",
                    re_render_job=re_render_job,
                )

    # Mark question dismissed/resolved in transcript JSON
    if qid:
        cur_raw = vault.get_hearing_raw(hearing_id) or raw
        tr = load_normalized_transcript(vault, cur_raw)
        dis = list(dict.fromkeys([*(tr.get("dismissed_questions") or []), qid]))
        tr["dismissed_questions"] = dis
        vault.save_transcript(hearing_id, tr, speakers=tr.get("speakers"))

    return {
        "status": "ok",
        "hearing_id": hearing_id,
        "question_id": qid,
        "dismissed": bool(dismiss),
        "answer": clean_ans,
        "studio": load_hearing_studio_payload(vault, policy, hearing_id),
    }


_FTR_TRANSLATION_LANGUAGES: dict[str, dict[str, Any]] = {
    "en": {"name": "English", "rtl": False},
    "es": {"name": "Spanish", "rtl": False},
    "zh": {"name": "Chinese (Simplified)", "rtl": False},
    "hi": {"name": "Hindi", "rtl": False},
    "ar": {"name": "Arabic", "rtl": True},
    "pt": {"name": "Portuguese", "rtl": False},
    "fr": {"name": "French", "rtl": False},
    "ja": {"name": "Japanese", "rtl": False},
    "de": {"name": "German", "rtl": False},
    "ko": {"name": "Korean", "rtl": False},
    "vi": {"name": "Vietnamese", "rtl": False},
    "tl": {"name": "Tagalog", "rtl": False},
}

_FTR_LANGUAGE_ALIASES: dict[str, str] = {
    "english": "en",
    "spanish": "es",
    "espanol": "es",
    "español": "es",
    "chinese": "zh",
    "mandarin": "zh",
    "hindi": "hi",
    "arabic": "ar",
    "portuguese": "pt",
    "french": "fr",
    "francais": "fr",
    "français": "fr",
    "japanese": "ja",
    "german": "de",
    "deutsch": "de",
    "korean": "ko",
    "vietnamese": "vi",
    "tagalog": "tl",
    "filipino": "tl",
    "fil": "tl",
}


def normalize_ftr_language_code(language: str | None) -> tuple[str, str, bool]:
    raw = str(language or "").strip()
    if not raw:
        raise ValueError("target_language is required.")
    low = raw.lower().replace("_", "-")
    if low in _FTR_LANGUAGE_ALIASES:
        code = _FTR_LANGUAGE_ALIASES[low]
    else:
        primary = low.split("-", 1)[0]
        code = _FTR_LANGUAGE_ALIASES.get(primary, primary)
    info = _FTR_TRANSLATION_LANGUAGES.get(code)
    if info:
        return code, str(info["name"]), bool(info["rtl"])
    safe_code = re.sub(r"[^a-z0-9-]+", "-", low).strip("-") or "custom"
    return safe_code, raw, safe_code in {"ar", "he", "fa", "ur"}


def translate_hearing_transcript(
    vault: HearingsVault,
    policy: PrivacyPolicy,
    hearing_id: str,
    *,
    target_language: str,
    bilingual_mode: str = "bilingual",
    translations: dict[str, str] | list[str] | None = None,
    reviewer_name: str | None = None,
    reviewer_license: str | None = None,
    review_status: str | None = None,
    export_formats: list[str] | None = None,
) -> dict[str, Any]:
    """Non-destructively translate a vaulted FTR transcript and export bilingual/translated court files.

    Applies PrivacyPolicy redaction BEFORE any local LLM call, preserves immutable raw_transcript.json
    and correction_history, and fails closed to UNOFFICIAL TRANSLATION DRAFT without `reviewer_name`.
    """
    raw = vault.get_hearing_raw(hearing_id)
    if not raw:
        raise LookupError(f"Hearing {hearing_id!r} not found.")
    pub = vault.get_hearing(hearing_id)
    if not pub:
        raise LookupError(f"Hearing {hearing_id!r} not found.")

    mode = str(bilingual_mode or "bilingual").strip().lower()
    if mode not in ("source_only", "bilingual", "translated_only"):
        raise ValueError("bilingual_mode must be one of: source_only, bilingual, translated_only.")

    code, lang_name, is_rtl = normalize_ftr_language_code(target_language)
    transcript = load_normalized_transcript(vault, raw)
    turns: list[dict[str, Any]] = transcript.get("turns") or []
    if not turns:
        raise ValueError("This hearing has no transcript turns yet.")

    redacted_turns: list[dict[str, Any]] = []
    for idx, t in enumerate(turns):
        rec = dict(t)
        rec["turn_index"] = int(t.get("turn_index", idx))
        rec["turn_id"] = str(t.get("turn_id") or f"T{idx + 1:04d}")
        rec["speaker"] = policy.redact_text(str(t.get("speaker") or f"Speaker {idx + 1}"))
        rec["text"] = policy.redact_text(str(t.get("text") or ""))
        redacted_turns.append(rec)

    tr_map: dict[str, str] = {}
    provider = "supplied"
    model_used: str | None = None

    if translations is not None:
        if isinstance(translations, dict):
            for idx, rt in enumerate(redacted_turns):
                tid = rt["turn_id"]
                val = translations.get(tid)
                if val is None and str(idx) in translations:
                    val = translations[str(idx)]
                if val is not None and str(val).strip():
                    tr_map[tid] = policy.redact_text(str(val).strip())
        elif isinstance(translations, list):
            for idx, rt in enumerate(redacted_turns):
                if idx < len(translations) and str(translations[idx] or "").strip():
                    tr_map[rt["turn_id"]] = policy.redact_text(str(translations[idx]).strip())
        else:
            raise ValueError("translations must be a dict mapping turn_id -> text or a list aligned to turns.")
    else:
        provider = "local_llm"
        sys_prompt = (
            "You are a precise courtroom & legal transcript translator inside Roshi's FTR MCP.\n"
            f"Translate each courtroom turn verbatim into {lang_name} ({code}).\n"
            "Rules:\n"
            "- Preserve names, dates, case numbers, statutory citations, redaction tokens, and legal register.\n"
            "- Never summarize, skip, alter facts, or fabricate testimony.\n"
            '- Return ONLY valid JSON: {"translations": {"T0001": "...", ...}}'
        )
        step = 12
        for start_i in range(0, len(redacted_turns), step):
            chunk = [
                {"turn_id": rt["turn_id"], "text": rt["text"]}
                for rt in redacted_turns[start_i : start_i + step]
                if rt["text"].strip()
            ]
            if not chunk:
                continue
            parsed, model_name = _call_local_llm_json(
                sys_prompt,
                json.dumps({"turns": chunk}, ensure_ascii=False),
                max_tokens=1800,
                temperature=0.1,
                timeout=90.0,
            )
            if model_name:
                model_used = model_name
            if not model_used and not parsed:
                return {
                    "status": "model_unavailable",
                    "hearing_id": hearing_id,
                    "target_language": code,
                    "target_language_name": lang_name,
                    "rtl": is_rtl,
                    "error": (
                        "No running local LLM found in Roshi Environment / Model Manager "
                        "(https://roshi.models.local/), and no explicit translations were supplied."
                    ),
                }
            if isinstance(parsed, dict):
                inner = parsed.get("translations") if isinstance(parsed.get("translations"), dict) else parsed
                if isinstance(inner, dict):
                    for k, v in inner.items():
                        if str(v or "").strip():
                            tr_map[str(k)] = policy.redact_text(str(v).strip())

        if redacted_turns and not tr_map:
            return {
                "status": "translation_error",
                "hearing_id": hearing_id,
                "target_language": code,
                "target_language_name": lang_name,
                "model": model_used,
                "error": "Local LLM returned no valid translations.",
            }

    rev_name = (reviewer_name or "").strip() or None
    rev_lic = (reviewer_license or "").strip() or None
    req_status = (review_status or "draft_unofficial").strip().lower()
    if req_status == "translator_reviewed_official" and rev_name:
        effective_review = f"Translator-Reviewed ({lang_name}): {rev_name}" + (f" — {rev_lic}" if rev_lic else "")
        effective_banner = "TRANSLATOR-REVIEWED TRANSCRIPT"
    else:
        effective_review = "UNOFFICIAL TRANSLATION DRAFT — NOT A CERTIFIED COURT INTERPRETER OR REPORTER RECORD"
        effective_banner = "UNOFFICIAL TRANSLATION DRAFT"

    annotated_turns: list[dict[str, Any]] = []
    for rt in redacted_turns:
        rec = dict(rt)
        rec["target_language"] = code.upper()
        rec["translated_text"] = tr_map.get(rt["turn_id"], "")
        annotated_turns.append(rec)

    t_dir = Path(str(raw.get("transcript_dir") or raw.get("hearing_dir") or ""))
    t_dir.mkdir(parents=True, exist_ok=True)
    tr_dir = t_dir / "translations"
    tr_dir.mkdir(parents=True, exist_ok=True)

    artifact = {
        "hearing_id": hearing_id,
        "target_language": code,
        "target_language_name": lang_name,
        "rtl": is_rtl,
        "bilingual_mode": mode,
        "provider": provider,
        "model": model_used,
        "translated_utc": _utc_now_iso(),
        "effective_status_banner": effective_banner,
        "review_label": effective_review,
        "translations": tr_map,
    }
    art_path = tr_dir / f"{code}.json"
    art_path.write_text(json.dumps(artifact, indent=2, ensure_ascii=False), encoding="utf-8")

    dur_display = format_duration_hms(float(pub.get("duration_seconds") or 0.0))
    court_obj = render_court_transcript_pages(
        annotated_turns,
        title=f"{pub['title']} ({lang_name})",
        created_at=pub.get("wall_clock_start") or pub.get("date_str") or "",
        duration_display=dur_display,
        court_location=pub.get("court_location") or "",
        case_number=pub.get("case_number") or "",
        judge=pub.get("judge") or "",
        translated_to=lang_name,
        bilingual_mode=mode,
        review_label=effective_banner,
    )

    tr_doc = {
        **transcript,
        "target_language": code,
        "target_language_name": lang_name,
        "bilingual_mode": mode,
        "review_label": effective_review,
        "turns": annotated_turns,
    }

    req_fmts = [f.strip().lower() for f in (export_formats or ["court_txt", "court_md", "txt", "md", "srt", "vtt"])]
    files: dict[str, str] = {"translation_json": str(art_path)}
    warnings: list[str] = []

    if "court_txt" in req_fmts:
        p = t_dir / f"transcript_{code}_COURT.txt"
        p.write_text(court_obj["text"], encoding="utf-8")
        files["court_txt"] = str(p)
    if "court_md" in req_fmts:
        p = t_dir / f"transcript_{code}_COURT.md"
        p.write_text(court_obj["markdown"], encoding="utf-8")
        files["court_md"] = str(p)
    for fmt_key in ("txt", "md", "srt", "vtt"):
        if fmt_key in req_fmts:
            p = t_dir / f"transcript_{code}.{fmt_key}"
            p.write_text(
                format_transcript(
                    tr_doc,
                    fmt_key,
                    title=f"{pub['title']} ({lang_name})",
                    bilingual_mode=mode,
                    target_language=code,
                ),
                encoding="utf-8",
            )
            files[fmt_key] = str(p)

    if any(k in req_fmts for k in ("pdf", "docx")):
        try:
            from diarization_mcp.court_formatter import TranscriptMetadata, render_all_formats  # type: ignore[import-not-found]

            tm = TranscriptMetadata(
                title=f"{pub['title']} ({lang_name})",
                court_name=pub.get("court_location") or None,
                case_number=pub.get("case_number") or None,
                judge=pub.get("judge") or None,
                source_kind="ftr_export",
                bilingual_mode=mode,
                translated_to=lang_name,
                translated_by=f"Local LLM ({model_used})" if model_used else "Supplied Translation Draft",
                reviewer_name=rev_name,
                reviewer_license=rev_lic,
                review_status=req_status,
            )
            smap: dict[str, dict[str, Any]] = {}
            diar_turns: list[dict[str, Any]] = []
            for idx, at in enumerate(annotated_turns):
                cid = f"S{int(at.get('speaker_id') or idx + 1)}"
                sp_lbl = str(at.get("speaker") or cid).strip()
                smap.setdefault(cid, {"cluster_id": cid, "court_label": sp_lbl.upper(), "name": sp_lbl, "confidence": "high"})
                dt_item = dict(at)
                dt_item["cluster_id"] = cid
                dt_item["start"] = float(at.get("start_ms") or 0) / 1000.0
                dt_item["end"] = float(at.get("end_ms") or 0) / 1000.0
                if mode == "translated_only" and at.get("translated_text"):
                    dt_item["text"] = at["translated_text"]
                diar_turns.append(dt_item)
            fmt_sub = [f for f in ("pdf", "docx") if f in req_fmts]
            rr = render_all_formats(
                diar_turns,
                smap,
                {"job_id": hearing_id, "probe": {"path": str(raw.get("audio_path") or hearing_id)}},
                tm,
                t_dir,
                stem=f"transcript_{code}",
                formats=fmt_sub,
            )
            files.update(rr.get("files") or {})
            warnings.extend(rr.get("warnings") or [])
        except Exception as exc:
            warnings.append(f"Optional PDF/DOCX render skipped: {exc}")

    return {
        "status": "ok",
        "hearing_id": hearing_id,
        "target_language": code,
        "target_language_name": lang_name,
        "rtl": is_rtl,
        "bilingual_mode": mode,
        "provider": provider,
        "model": model_used,
        "turn_count": len(annotated_turns),
        "translated_count": sum(1 for a in annotated_turns if a.get("translated_text")),
        "effective_status_banner": effective_banner,
        "review_label": effective_review,
        "files": files,
        "warnings": warnings,
    }
