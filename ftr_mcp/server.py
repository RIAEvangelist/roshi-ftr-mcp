"""Roshi's FTR MCP — MCP Server for For The Record (.trm) Player, Splitter, Converter & Studio.

Supports `stdio` (default for Antigravity/Claude/Codex) and `streamable-http` (Hermes / web MCP clients).
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

from . import CANONICAL_URL, DEFAULT_MCP_HTTP_PORT, DEFAULT_PORT, LICENSE_SPDX, LOCAL_HOSTNAME, OPTIONAL_BUNDLE_SKU_ID, SERVICE_BLURB, SERVICE_ID, SERVICE_NAME, SKU_ID, __version__
from .audio import extract_clip, find_ffmpeg, find_ffprobe, open_in_player, resolve_time_or_wallclock
from .config import get_exports_dir, get_service_root
from .converter import convert_ftr_source
from .desktop_app import open_dashboard_window
from .ftr_format import default_scan_roots, discover_ftr_session, scan_for_ftr_recordings, scan_ftr_search_folder
from .hosting import load_hosting_config, manage_hosting_action
from .intelligence import analyze_hearing
from .policy import PrivacyPolicy
from .process_identity import apply_current_process_identity
from .roshi_ecosystem import ecosystem_status, register_async
from .transcription_bridge import import_external_transcript, transcribe_vault_hearing
from .transcript_editor import (
    ai_modify_transcript,
    edit_and_sync_transcript,
    load_hearing_studio_payload,
    reanalyze_speakers_in_transcript,
    reset_transcript_to_original,
    translate_hearing_transcript,
)
from .vault import HearingsVault
from .watcher import FtrWatchEngine

policy = PrivacyPolicy()
vault = HearingsVault(policy=policy)
watcher = FtrWatchEngine(vault=vault, policy=policy)

mcp = MCPServer(
    name=SERVICE_ID,
    instructions=(
        "Manage, inspect, convert, split, play, search, watch, and transcribe For The Record (.trm) "
        "courtroom audio recordings and multi-segment folders in Roshi's FTR Player Studio "
        f"({CANONICAL_URL}). "
        "SAFETY & LEGAL INTEGRITY: Never bypass DRM/access controls; clearly report DRM-locked .trm or "
        "Justice Cloud-only recordings. Never label automated transcripts as official/certified CSR records. "
        "Infer speaker names and/or courtroom titles/roles from channel labels, clerk log notes, and conversational "
        "context without fabricating unsupported proper names. "
        "If `transcribe_hearing` returns `status='transcription_mcp_not_installed'`, present its "
        "`install_commands` and `agent_instruction` clearly to the user."
    ),
)


@mcp.tool(
    title="FTR Environment & Ecosystem Doctor",
    annotations=ToolAnnotations(title="FTR Doctor", read_only_hint=True, destructive_hint=False, idempotent_hint=True),
)
def ftr_doctor() -> dict[str, Any]:
    """Verify FFmpeg 8.1 native `ftr` decoder readiness, TWiN/Roshi storage paths, vault stats, and ecosystem services."""
    import subprocess

    ffmpeg = find_ffmpeg()
    ffprobe = find_ffprobe()
    has_ftr_dec = False
    ffmpeg_ver = ""
    if ffmpeg:
        try:
            res = subprocess.run([ffmpeg, "-version"], capture_output=True, text=True, timeout=5)
            ffmpeg_ver = (res.stdout or "").splitlines()[0].strip() if res.stdout else ""
            dec = subprocess.run([ffmpeg, "-hide_banner", "-decoders"], capture_output=True, text=True, timeout=5)
            has_ftr_dec = "ftr" in (dec.stdout or "").lower()
        except Exception:
            pass

    return {
        "status": "ok" if (ffmpeg and has_ftr_dec) else "degraded",
        "service_id": SERVICE_ID,
        "sku": SKU_ID,
        "optional_bundle_sku": OPTIONAL_BUNDLE_SKU_ID,
        "standalone_mode": True,
        "requires_transcription_mcp": False,
        "license_spdx": LICENSE_SPDX,
        "version": __version__,
        "canonical_url": CANONICAL_URL,
        "ffmpeg": ffmpeg,
        "ffprobe": ffprobe,
        "ffmpeg_version": ffmpeg_ver,
        "native_ftr_decoder": has_ftr_dec,
        "storage_root": str(get_service_root()),
        "vault_stats": vault.stats(),
        "policy": policy.summary(),
        "hosting": manage_hosting_action("status"),
        "ecosystem": ecosystem_status(),
    }


@mcp.tool(
    title="Inspect FTR (.trm) Recording or Folder",
    annotations=ToolAnnotations(title="Inspect FTR Source", read_only_hint=True, destructive_hint=False, idempotent_hint=True),
)
def inspect_ftr(
    source_path: str,
    measure_channels: bool = True,
    log_note_paths: list[str] | None = None,
    resource_profile: str = "balanced",
) -> dict[str, Any]:
    """Probe a single `.trm` file or chronological courtroom folder, measuring discrete mic dB activity, UTC/Local FILETIME clocks, session breaks, clerk log notes, and DRM status."""
    return discover_ftr_session(
        source_path,
        log_note_paths=log_note_paths,
        measure_channels=measure_channels,
        resource_profile=resource_profile,
    )


@mcp.tool(
    title="Convert & Split FTR (.trm) Audio",
    annotations=ToolAnnotations(title="Convert & Split FTR", read_only_hint=False, destructive_hint=False, idempotent_hint=False),
)
def convert_ftr(
    source_path: str,
    output_dir: str | None = None,
    output_format: str = "wav",
    separate_channels: bool = False,
    also_create_mix: bool = True,
    channels: list[int] | None = None,
    include_silent_channels: bool = False,
    mono: bool = False,
    normalize: bool = True,
    sample_rate: int | None = None,
    start_time: str | None = None,
    end_time: str | None = None,
    resource_profile: str = "balanced",
) -> dict[str, Any]:
    """Convert any `.trm` file or stitched chronological folder to WAV/MP3/M4A/FLAC/OGG, optionally extracting isolated per-channel courtroom mic stems and trimming by elapsed or wall-clock time."""
    return convert_ftr_source(
        source_path,
        output_dir=output_dir,
        output_format=output_format,
        separate_channels=separate_channels,
        also_create_mix=also_create_mix,
        channels=channels,
        include_silent_channels=include_silent_channels,
        mono=mono,
        normalize=normalize,
        sample_rate=sample_rate,
        start_time=start_time,
        end_time=end_time,
        resource_profile=resource_profile,
    )


@mcp.tool(
    title="Import FTR Hearing into Vault",
    annotations=ToolAnnotations(title="Import FTR Hearing", read_only_hint=False, destructive_hint=False, idempotent_hint=True),
)
def import_ftr_hearing(
    source_path: str,
    title: str | None = None,
    case_number: str | None = None,
    department: str | None = None,
    judge: str | None = None,
    labels: list[str] | None = None,
    notes: str | None = None,
    log_note_paths: list[str] | None = None,
    extract_channels: bool = True,
    resource_profile: str = "balanced",
) -> dict[str, Any]:
    """Import an FTR `.trm` file, stitched chronological folder, or courtroom audio file into the local SHA-256 FTS5 vault with per-channel stems for Studio playback."""
    return vault.import_ftr_source(
        source_path,
        title=title,
        case_number=case_number,
        department=department,
        judge=judge,
        labels=labels,
        notes=notes,
        log_note_paths=log_note_paths,
        extract_channels=extract_channels,
        resource_profile=resource_profile,
    )


@mcp.tool(
    title="List FTR Vault Hearings",
    annotations=ToolAnnotations(title="List FTR Hearings", read_only_hint=True, destructive_hint=False, idempotent_hint=True),
)
def list_hearings(
    court_location: str | None = None,
    case_number: str | None = None,
    since: str | None = None,
    until: str | None = None,
    limit: int = 100,
) -> dict[str, Any]:
    """List vaulted hearings filtered by court location, case number, or date range."""
    items = vault.list_hearings(
        court_location=court_location, case_number=case_number, since=since, until=until, limit=limit
    )
    return {"status": "ok", "count": len(items), "hearings": items}


@mcp.tool(
    title="Search FTR Vault (FTS5)",
    annotations=ToolAnnotations(title="Search FTR Vault", read_only_hint=True, destructive_hint=False, idempotent_hint=True),
)
def search_hearings(query: str, limit: int = 30) -> dict[str, Any]:
    """Full-text FTS5 search across hearing titles, case numbers, speakers, clerk log notes, and transcripts."""
    hits = vault.search_vault(query, limit=limit)
    return {"status": "ok", "query": query, "count": len(hits), "results": hits}


@mcp.tool(
    title="Get FTR Hearing Studio Details",
    annotations=ToolAnnotations(title="Get Hearing Details", read_only_hint=True, destructive_hint=False, idempotent_hint=True),
)
def get_hearing_details(hearing_id: str, lines_per_page: int = 28) -> dict[str, Any]:
    """Return full hearing metadata, multi-channel stream URLs, session breaks, clerk log notes, normalized transcript turns, and 25/28-line preview."""
    return load_hearing_studio_payload(vault, policy, hearing_id, lines_per_page=lines_per_page)


@mcp.tool(
    title="Update Hearing Metadata & Mic Channel Labels",
    annotations=ToolAnnotations(title="Update Hearing Metadata", read_only_hint=False, destructive_hint=False, idempotent_hint=True),
)
def update_hearing_metadata(
    hearing_id: str,
    title: str | None = None,
    case_number: str | None = None,
    department: str | None = None,
    judge: str | None = None,
    notes: str | None = None,
    labels: list[str] | None = None,
    channel_labels: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Update title, case number, department, judge, labels, or assign meaningful labels to FTR mic channels (e.g. `{"1": "Judge", "8": "Witness"}`)."""
    chans = None
    if channel_labels:
        pub = vault.get_hearing(hearing_id)
        if pub:
            chans = []
            for c in pub.get("channels") or []:
                cidx = str(c.get("channel_index") or c.get("index"))
                new_lbl = channel_labels.get(cidx)
                chans.append({**c, "label": new_lbl.strip()} if new_lbl else c)
    return vault.update_hearing_metadata(
        hearing_id,
        title=title,
        case_number=case_number,
        department=department,
        judge=judge,
        notes=notes,
        labels=labels,
        channels=chans,
    )


@mcp.tool(
    title="Attach FTR Clerk Log Notes",
    annotations=ToolAnnotations(title="Attach Clerk Log Notes", read_only_hint=False, destructive_hint=False, idempotent_hint=True),
)
def attach_log_notes(hearing_id: str, log_paths: list[str]) -> dict[str, Any]:
    """Parse `.trs`, `.xml`, `.log`, `.csv`, or `.txt` FTR clerk log notes and attach timeline markers & FTS5 search text."""
    return vault.attach_log_notes(hearing_id, log_paths)


@mcp.tool(
    title="Extract Audio Clip or Play Segment",
    annotations=ToolAnnotations(title="Extract FTR Clip", read_only_hint=False, destructive_hint=False, idempotent_hint=False),
)
def extract_ftr_clip(
    hearing_id: str,
    start_time: str = "0",
    end_time: str = "30",
    output_format: str = "mp3",
    channel_index: int | None = None,
    output_path: str | None = None,
    normalize: bool = False,
    open_player: bool = False,
) -> dict[str, Any]:
    """Extract an MP3/WAV/M4A clip by elapsed offset (`00:05:12`) OR courtroom wall clock (`14:15:30`), optionally from one isolated mic channel."""
    raw = vault.get_hearing_raw(hearing_id)
    if not raw:
        raise LookupError(f"Hearing {hearing_id!r} not found.")
    pub = vault.get_hearing(hearing_id) or {}
    stems = pub.get("channel_stems") or {}
    stem_entry = stems.get(str(channel_index)) if channel_index is not None else None
    stem_p = stem_entry.get("path") if isinstance(stem_entry, dict) else stem_entry
    src = stem_p or raw.get("audio_path")
    if not src or not Path(str(src)).is_file():
        raise FileNotFoundError(f"Playable audio not found for hearing {hearing_id}.")
    s_sec = resolve_time_or_wallclock(
        start_time, hearing_start_iso=str(raw.get("wall_clock_start") or ""), duration_seconds=float(raw.get("duration_seconds") or 0.0)
    )
    e_sec = resolve_time_or_wallclock(
        end_time, hearing_start_iso=str(raw.get("wall_clock_start") or ""), duration_seconds=float(raw.get("duration_seconds") or 0.0)
    )
    clip_dir = get_exports_dir() / "clips"
    clip_dir.mkdir(parents=True, exist_ok=True)
    out = Path(output_path) if output_path else (clip_dir / f"clip_{hearing_id[:10]}_{int(s_sec)}s_{int(e_sec)}s.{output_format.lower().lstrip('.')}")
    clip_res = extract_clip(src, start_seconds=s_sec, end_seconds=e_sec, output_path=out, output_format=output_format, normalize=normalize)
    saved = Path(clip_res["output_path"])
    played = open_in_player(saved)[0] if open_player else False
    return {"status": "ok", **clip_res, "opened_player": played}


@mcp.tool(
    title="Transcribe FTR Hearing (Multi-Channel or Mix)",
    annotations=ToolAnnotations(title="Transcribe Hearing", read_only_hint=False, destructive_hint=False, idempotent_hint=False),
)
def transcribe_hearing(
    hearing_id: str,
    channel_mode: str = "auto_channels",
    profile: str = "dual",
    precision: str = "auto",
    device: str = "auto",
    label_style: str = "title_and_name",
    language: str = "en",
    enable_whisper: bool = False,
    roster: list[str] | None = None,
    resource_profile: str = "balanced",
) -> dict[str, Any]:
    """Transcribe a vaulted FTR hearing via `roshi-transcription-mcp` (`per_channel` chronological alignment, `mix`, or `auto_channels`). Returns setup instructions cleanly if Transcription MCP is not installed."""
    return transcribe_vault_hearing(
        vault,
        policy,
        hearing_id,
        channel_mode=channel_mode,
        profile=profile,
        precision=precision,
        device=device,
        label_style=label_style,
        language=language,
        enable_whisper=enable_whisper,
        roster=roster,
        resource_profile=resource_profile,
    )


@mcp.tool(
    title="Import Existing Transcript into FTR Hearing",
    annotations=ToolAnnotations(title="Import Transcript", read_only_hint=False, destructive_hint=False, idempotent_hint=True),
)
def import_transcript(hearing_id: str, source_path: str) -> dict[str, Any]:
    """Import an existing `.json`, `.srt`, `.vtt`, `.txt`, or `roshi-transcription-mcp` job directory into a hearing."""
    return import_external_transcript(vault, policy, hearing_id, source_path)


@mcp.tool(
    title="Edit & Sync FTR Transcript Non-Destructively",
    annotations=ToolAnnotations(title="Edit Transcript", read_only_hint=False, destructive_hint=False, idempotent_hint=False),
)
def edit_transcript(
    hearing_id: str,
    turn_edits: list[dict[str, Any]] | None = None,
    find_text: str | None = None,
    replace_text: str | None = None,
    case_sensitive: bool = False,
    whole_word: bool = False,
    rename_speaker_from: str | None = None,
    rename_speaker_to: str | None = None,
    reason: str = "MCP transcript edit",
) -> dict[str, Any]:
    """Edit turn text, Find/Replace, or Rename Speaker across all transcript formats, FTS5, and linked PDF/DOCX jobs while keeping `raw_transcript.json` intact."""
    return edit_and_sync_transcript(
        vault,
        policy,
        hearing_id,
        turn_edits=turn_edits,
        find_text=find_text,
        replace_text=replace_text,
        case_sensitive=case_sensitive,
        whole_word=whole_word,
        rename_speaker_from=rename_speaker_from,
        rename_speaker_to=rename_speaker_to,
        reason=reason,
    )


@mcp.tool(
    title="Re-Analyze Speakers, AI Modify, Analyze, or Reset Transcript",
    annotations=ToolAnnotations(title="Transcript Intelligence Action", read_only_hint=False, destructive_hint=False, idempotent_hint=False),
)
def transcript_action(
    hearing_id: str,
    action: str,
    instruction: str = "",
    apply: bool = False,
    target_language: str | None = None,
    bilingual_mode: str = "bilingual",
    translations: dict[str, str] | list[str] | None = None,
    reviewer_name: str | None = None,
    reviewer_license: str | None = None,
    review_status: str | None = None,
    formats: list[str] | None = None,
) -> dict[str, Any]:
    """Run `reanalyze_speakers`, `analyze_hearing`, `ai_modify`, `reset_raw`, or `translate` on a vaulted hearing."""
    act = (action or "").strip().lower()
    if act == "reanalyze_speakers":
        return reanalyze_speakers_in_transcript(vault, policy, hearing_id)
    if act == "analyze_hearing":
        return analyze_hearing(vault, policy, hearing_id)
    if act == "ai_modify":
        return ai_modify_transcript(vault, policy, hearing_id, instruction=instruction, apply=apply)
    if act == "reset_raw":
        return reset_transcript_to_original(vault, policy, hearing_id)
    if act == "translate":
        if not target_language:
            raise ValueError("target_language is required for action='translate'.")
        return translate_hearing_transcript(
            vault,
            policy,
            hearing_id,
            target_language=target_language,
            bilingual_mode=bilingual_mode,
            translations=translations,
            reviewer_name=reviewer_name,
            reviewer_license=reviewer_license,
            review_status=review_status,
            export_formats=formats,
        )
    raise ValueError("action must be one of: reanalyze_speakers, analyze_hearing, ai_modify, reset_raw, translate.")


@mcp.tool(
    title="Manage FTR Search Folders",
    annotations=ToolAnnotations(title="Manage Search Folders", read_only_hint=False, destructive_hint=False, idempotent_hint=False),
)
def manage_search_folders(
    action: str = "list",
    folder_path: str | None = None,
    name: str | None = None,
    priority: int = 10,
    roots: list[str] | None = None,
    query: str = "",
    include_zips: bool = True,
    max_depth: int = 8,
) -> dict[str, Any]:
    """Add, list, remove, or scan FTR courtroom Search Folders (`list`, `add`, `remove`, `scan`, `scan_system`, `roots`)."""
    act = (action or "list").strip().lower()
    if act == "list":
        folders = vault.list_search_folders()
        return {"status": "ok", "count": len(folders), "folders": folders}
    if act == "roots":
        sf = [str(f.get("path") or "") for f in vault.list_search_folders() if f.get("path")]
        return {"status": "ok", "roots": default_scan_roots(extra_folders=sf)}
    if act == "add":
        if not folder_path:
            raise ValueError("folder_path is required for action='add'.")
        return {"status": "ok", "folder": vault.add_search_folder(folder_path, name=name, priority=priority)}
    if act == "remove":
        if not folder_path:
            raise ValueError("folder_path is required for action='remove'.")
        return {"status": "ok", **vault.remove_search_folder(folder_path)}
    if act == "scan":
        if folder_path:
            return scan_ftr_search_folder(folder_path)
        all_f = vault.list_search_folders()
        scans = [scan_ftr_search_folder(f["path"]) for f in all_f if Path(str(f["path"])).is_dir()]
        return {"status": "ok", "folders_scanned": len(scans), "scans": scans}
    if act in ("scan_system", "discover", "find"):
        scan_roots = [r for r in (roots or []) if r]
        if folder_path:
            scan_roots.append(folder_path)
        if not scan_roots:
            sf = [str(f.get("path") or "") for f in vault.list_search_folders() if f.get("path")]
            scan_roots = [r["path"] for r in default_scan_roots(extra_folders=sf)]
        existing = {str(h.get("source_path") or "") for h in vault.list_hearings(limit=2000) if h.get("source_path")}
        return scan_for_ftr_recordings(
            scan_roots,
            query=query,
            max_depth=max(1, min(14, int(max_depth))),
            include_zips=include_zips,
            existing_source_paths=existing,
        )
    raise ValueError("action must be one of: list, add, remove, scan, scan_system, roots.")


@mcp.tool(
    title="Manage FTR Watch Automation Rules",
    annotations=ToolAnnotations(title="Manage Watch Rules", read_only_hint=False, destructive_hint=False, idempotent_hint=False),
)
def manage_watch_rules(
    action: str = "status",
    name: str = "",
    events: list[str] | None = None,
    actions: list[str] | None = None,
    location_filter: str = "",
    output_format: str = "wav",
    command: str = "",
    rule_id: str | None = None,
    folder_path: str | None = None,
    dry_run: bool = False,
    enabled: bool | None = None,
    cadence: bool | dict[str, Any] = False,
    auto_star: bool = False,
    conversation_id: str | None = None,
    seed_if_empty: bool = False,
    update_snapshots: bool = True,
) -> dict[str, Any]:
    """Manage background FTR folder watcher (`status`, `list`, `add`, `toggle`, `delete`, `run_once`, `delta_probe`, `start`, `stop`)."""
    act = (action or "status").strip().lower()
    if act == "status":
        return {"status": "ok", **watcher.status(), "rules": watcher.list_rules()}
    if act == "list":
        rules = watcher.list_rules()
        return {"status": "ok", "count": len(rules), "rules": rules}
    if act == "delta_probe":
        return watcher.delta_probe(
            folder_path=folder_path,
            seed_if_empty=seed_if_empty,
            update_snapshots=update_snapshots and not dry_run,
        )
    if act == "add":
        return {
            "status": "ok",
            "rule": watcher.add_rule(
                name=name or "FTR Rule",
                events=events or ["session_added"],
                actions=actions or ["import"],
                location_filter=location_filter,
                output_format=output_format,
                command=command,
                enabled=True if enabled is None else bool(enabled),
                cadence=cadence,
                auto_star=auto_star,
                conversation_id=conversation_id,
            ),
        }
    if act == "toggle":
        if not rule_id:
            raise ValueError("rule_id is required.")
        return {"status": "ok", "rule": watcher.toggle_rule(rule_id, enabled=enabled)}
    if act == "delete":
        if not rule_id:
            raise ValueError("rule_id is required.")
        return {"status": "ok", **watcher.delete_rule(rule_id)}
    if act == "run_once":
        return watcher.run_once(folder_path=folder_path, dry_run=dry_run)
    if act == "start":
        return {"status": "ok", **watcher.start_background()}
    if act == "stop":
        return {"status": "ok", **watcher.stop_background()}
    raise ValueError(
        "action must be one of: status, list, add, toggle, delete, run_once, delta_probe, start, stop."
    )


@mcp.tool(
    title="Manage Sealed-Case & Privacy Policy",
    annotations=ToolAnnotations(title="Privacy Policy", read_only_hint=False, destructive_hint=False, idempotent_hint=False),
)
def manage_privacy_policy(
    action: str = "status",
    kind: str | None = None,
    value: str | None = None,
    enabled: bool | None = None,
    add_term: str | None = None,
) -> dict[str, Any]:
    """Inspect or tighten local sealed-case ignore lists & PII redaction rules (locking/unlocking is CLI-only)."""
    act = (action or "status").strip().lower()
    if act == "status":
        return policy.summary()
    if act == "add_ignore":
        if not kind or not value:
            raise ValueError("kind and value are required.")
        return policy.add_ignore(kind, value)
    if act == "remove_ignore":
        if not kind or not value:
            raise ValueError("kind and value are required.")
        return policy.remove_ignore(kind, value)
    if act == "set_redaction":
        return policy.set_redaction(enabled=enabled, add_term=add_term)
    raise ValueError("action must be one of: status, add_ignore, remove_ignore, set_redaction.")


@mcp.tool(
    title="Manage FTR Studio Hosting (Local-Only / Intranet LAN)",
    annotations=ToolAnnotations(title="Manage Hosting", read_only_hint=False, destructive_hint=False, idempotent_hint=False),
)
def manage_hosting(
    action: str = "status",
    mode: str | None = None,
    rotate_token: bool = False,
    require_auth: bool = True,
) -> dict[str, Any]:
    """Configure Local-Only (`127.0.0.1`) vs Intranet LAN (`0.0.0.0` + Bearer token) hosting."""
    return manage_hosting_action(action=action, mode=mode, rotate_token=rotate_token, require_auth=require_auth)


@mcp.tool(
    title="Open Roshi's FTR Player Studio",
    annotations=ToolAnnotations(title="Open FTR Studio", read_only_hint=False, destructive_hint=False, idempotent_hint=True),
)
def open_dashboard(port: int | None = None) -> dict[str, Any]:
    """Ensure `https://roshi.ftr.local/` is running and open the native chromeless FTR Player Studio window."""
    return open_dashboard_window(port=port)


def _register_roshi_ecosystem() -> None:
    try:
        hcfg = load_hosting_config()
        mode = hcfg.get("mode", "local_only")
        port = int(hcfg.get("port", DEFAULT_PORT))
        register_async(
            server_id=SERVICE_ID,
            name=SERVICE_NAME,
            blurb=SERVICE_BLURB,
            local_hostname=LOCAL_HOSTNAME,
            port=port,
            bind_host="0.0.0.0" if mode == "intranet" else "127.0.0.1",
            expected_exposure=mode,
            category="media",
            avatar_preset="media-wave",
        )
    except Exception:
        pass


def main() -> None:
    parser = argparse.ArgumentParser(description=f"{SERVICE_NAME} MCP Server")
    parser.add_argument("--transport", choices=("stdio", "streamable-http", "sse"), default="stdio")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=DEFAULT_MCP_HTTP_PORT)
    args, _ = parser.parse_known_args()

    try:
        apply_current_process_identity(SERVICE_ID, SERVICE_NAME)
    except Exception:
        pass
    _register_roshi_ecosystem()

    if args.transport == "stdio":
        mcp.run()
    else:
        mcp.settings.host = args.host
        mcp.settings.port = int(args.port)
        mcp.run(transport=args.transport)


if __name__ == "__main__":
    main()
