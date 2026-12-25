"""Standalone CLI for Roshi's FTR MCP (`roshi-ftr-cli`) — 100% parity without any IDE required."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from . import CANONICAL_URL, CLI_NAME, DEFAULT_PORT, SERVICE_ID, SERVICE_NAME, __version__
from .audio import extract_clip, resolve_time_or_wallclock
from .config import get_exports_dir
from .converter import convert_ftr_source
from .desktop_app import install_local_desktop_app, open_dashboard_window
from .ftr_format import default_scan_roots, discover_ftr_session, scan_for_ftr_recordings, scan_ftr_search_folder
from .hosting import manage_hosting_action, start_hosting_server
from .intelligence import analyze_hearing
from .policy import PrivacyPolicy
from .process_identity import apply_current_process_identity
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


def _print(obj: Any, *, as_json: bool = False) -> None:
    if as_json or isinstance(obj, (dict, list)):
        print(json.dumps(obj, indent=2, ensure_ascii=False))
    else:
        print(obj)


def main(argv: list[str] | None = None) -> int:
    apply_current_process_identity(SERVICE_ID, SERVICE_NAME)
    parser = argparse.ArgumentParser(
        prog=CLI_NAME,
        description=f"{SERVICE_NAME} v{__version__} — Native FTR Player, Splitter, Converter & Vault ({CANONICAL_URL})",
    )
    parser.add_argument("--json", action="store_true", help="Always output compact JSON")
    sub = parser.add_subparsers(dest="cmd")

    sub.add_parser("doctor", help="Inspect FFmpeg 8.1 FTR decoder, storage, and ecosystem")

    p_insp = sub.add_parser("inspect", help="Inspect a .trm file or sequential FTR folder")
    p_insp.add_argument("source", help="Path to .trm file or folder")
    p_insp.add_argument("--no-measure", action="store_true", help="Skip per-channel dB loudness scan")
    p_insp.add_argument("--profile", default="balanced", choices=("gentle", "balanced", "max"))

    p_conv = sub.add_parser("convert", help="Convert/split .trm file or folder into WAV/MP3/M4A/FLAC/OGG")
    p_conv.add_argument("source", help="Path to .trm file or folder")
    p_conv.add_argument("--out-dir", "-o", default=None)
    p_conv.add_argument("--format", "-f", default="wav", choices=("wav", "mp3", "m4a", "flac", "ogg", "aac"))
    p_conv.add_argument("--separate-channels", "--stems", action="store_true", help="Extract isolated active channel stems")
    p_conv.add_argument("--no-mix", action="store_true", help="Do not write a combined mixdown when splitting channels")
    p_conv.add_argument("--channels", default=None, help="Comma-separated 1-based channel indices (e.g. 1,2,8)")
    p_conv.add_argument("--include-silent", action="store_true")
    p_conv.add_argument("--mono", action="store_true")
    p_conv.add_argument("--no-normalize", action="store_true")
    p_conv.add_argument("--sample-rate", type=int, default=None)
    p_conv.add_argument("--start", default=None, help="Start elapsed (00:05:00) or courtroom wall clock (14:15:00)")
    p_conv.add_argument("--end", default=None, help="End elapsed or courtroom wall clock")
    p_conv.add_argument("--profile", default="balanced", choices=("gentle", "balanced", "max"))

    p_imp = sub.add_parser("import", help="Import FTR file/folder into the local FTS5 vault")
    p_imp.add_argument("source")
    p_imp.add_argument("--title", default=None)
    p_imp.add_argument("--case", default=None)
    p_imp.add_argument("--department", default=None)
    p_imp.add_argument("--judge", default=None)
    p_imp.add_argument("--no-stems", action="store_true")
    p_imp.add_argument("--profile", default="balanced", choices=("gentle", "balanced", "max"))

    p_list = sub.add_parser("list", help="List vaulted hearings")
    p_list.add_argument("--location", default=None)
    p_list.add_argument("--case", default=None)
    p_list.add_argument("--limit", type=int, default=100)

    p_search = sub.add_parser("search", help="FTS5 search across hearings, speakers & clerk notes")
    p_search.add_argument("query")
    p_search.add_argument("--limit", type=int, default=30)

    p_info = sub.add_parser("info", help="Show full studio payload for a vaulted hearing")
    p_info.add_argument("hearing_id")

    p_clip = sub.add_parser("clip", help="Extract an audio clip by elapsed or courtroom wall-clock time")
    p_clip.add_argument("hearing_id")
    p_clip.add_argument("--start", default="0")
    p_clip.add_argument("--end", default="30")
    p_clip.add_argument("--format", default="mp3")
    p_clip.add_argument("--channel", type=int, default=None)
    p_clip.add_argument("--out", default=None)

    p_tx = sub.add_parser("transcribe", help="Transcribe hearing via roshi-transcription-mcp")
    p_tx.add_argument("hearing_id")
    p_tx.add_argument("--channel-mode", default="smart_best", choices=("smart_best", "per_channel", "mix", "fast_mix", "auto_channels"))
    p_tx.add_argument("--profile", default="dual", choices=("fast", "dual", "court"))
    p_tx.add_argument("--whisper", action="store_true")
    p_tx.add_argument("--language", default="en")

    p_imp_tx = sub.add_parser("import-transcript", help="Import external JSON/SRT/VTT/TXT or job dir transcript")
    p_imp_tx.add_argument("hearing_id")
    p_imp_tx.add_argument("source_path")

    p_tr = sub.add_parser("transcript", help="Edit, analyze, translate, or reset transcript")
    p_tr.add_argument("action", choices=("reanalyze", "analyze", "reset", "rename-speaker", "translate"))
    p_tr.add_argument("hearing_id")
    p_tr.add_argument("--from", dest="src_speaker", default="")
    p_tr.add_argument("--to", dest="dst_speaker", default="")
    p_tr.add_argument("--bilingual-mode", choices=("source_only", "bilingual", "translated_only"), default="bilingual")
    p_tr.add_argument("--translations-file", default=None)
    p_tr.add_argument("--reviewer-name", default=None)
    p_tr.add_argument("--reviewer-license", default=None)
    p_tr.add_argument("--review-status", choices=("draft_unofficial", "translator_reviewed_official"), default=None)
    p_tr.add_argument("--formats", nargs="+", default=None)

    p_sf = sub.add_parser("search-folders", help="Manage & scan FTR courtroom Search Folders")
    p_sf.add_argument("action", choices=("list", "add", "remove", "scan"))
    p_sf.add_argument("folder_path", nargs="?", default=None)

    p_scan = sub.add_parser("scan", help="Scan folders and drives for FTR (.trm / .zip) recordings")
    p_scan.add_argument("paths", nargs="*", help="Folder(s) or drive(s) to scan (defaults to Desktop, Documents, Downloads & external drives)")
    p_scan.add_argument("--query", default="", help="Optional case number, department, or keyword filter")
    p_scan.add_argument("--max-depth", type=int, default=8)
    p_scan.add_argument("--no-zips", action="store_true", help="Skip inspecting .zip archives")

    p_watch = sub.add_parser("watch", help="Manage FTR Search Folder watch automation rules")
    p_watch.add_argument("action", choices=("status", "list", "run-once", "probe"))
    p_watch.add_argument("--folder", default=None)
    p_watch.add_argument("--dry-run", action="store_true")
    p_watch.add_argument("--seed", action="store_true", help="Seed baseline snapshot without emitting changes on first probe.")
    p_watch.add_argument("--no-save", action="store_true", help="Do not persist updated delta snapshots during probe.")

    p_pol = sub.add_parser("policy", help="Inspect, lock, or unlock sealed-case & privacy policy")
    p_pol.add_argument("action", choices=("status", "lock", "unlock", "add-ignore", "remove-ignore"))
    p_pol.add_argument("--pin", default="")
    p_pol.add_argument("--kind", default=None)
    p_pol.add_argument("--value", default=None)

    p_host = sub.add_parser("hosting", help="Configure local_only or intranet LAN hosting")
    p_host.add_argument("action", choices=("status", "local-only", "intranet", "rotate-token"))

    p_dash = sub.add_parser("dashboard", help="Run the FTR Player Studio HTTP server (foreground)")
    p_dash.add_argument("--host", default=None)
    p_dash.add_argument("--port", type=int, default=DEFAULT_PORT)

    p_app = sub.add_parser("app", help="Open or install Roshi's FTR Studio local desktop app")
    p_app.add_argument("action", choices=("open", "install"))
    p_app.add_argument("--no-desktop", action="store_true")

    args = parser.parse_args(argv)
    if not args.cmd:
        parser.print_help()
        return 0

    policy = PrivacyPolicy()
    vault = HearingsVault(policy=policy)

    try:
        if args.cmd == "doctor":
            from .server import ftr_doctor

            _print(ftr_doctor(), as_json=True)
        elif args.cmd == "inspect":
            _print(discover_ftr_session(args.source, measure_channels=not args.no_measure, resource_profile=args.profile), as_json=True)
        elif args.cmd == "convert":
            ch_list = [int(x.strip()) for x in args.channels.split(",") if x.strip()] if args.channels else None
            _print(
                convert_ftr_source(
                    args.source,
                    output_dir=args.out_dir,
                    output_format=args.format,
                    separate_channels=args.separate_channels,
                    also_create_mix=not args.no_mix,
                    channels=ch_list,
                    include_silent_channels=args.include_silent,
                    mono=args.mono,
                    normalize=not args.no_normalize,
                    sample_rate=args.sample_rate,
                    start_time=args.start,
                    end_time=args.end,
                    resource_profile=args.profile,
                ),
                as_json=True,
            )
        elif args.cmd == "import":
            _print(
                vault.import_ftr_source(
                    args.source,
                    title=args.title,
                    case_number=args.case,
                    department=args.department,
                    judge=args.judge,
                    extract_channels=not args.no_stems,
                    resource_profile=args.profile,
                ),
                as_json=True,
            )
        elif args.cmd == "list":
            items = vault.list_hearings(court_location=args.location, case_number=args.case, limit=args.limit)
            _print({"count": len(items), "hearings": items}, as_json=True)
        elif args.cmd == "search":
            hits = vault.search_vault(args.query, limit=args.limit)
            _print({"count": len(hits), "results": hits}, as_json=True)
        elif args.cmd == "info":
            _print(load_hearing_studio_payload(vault, policy, args.hearing_id), as_json=True)
        elif args.cmd == "clip":
            raw = vault.get_hearing_raw(args.hearing_id)
            if not raw:
                raise LookupError(f"Hearing {args.hearing_id!r} not found.")
            pub = vault.get_hearing(args.hearing_id) or {}
            stems = pub.get("channel_stems") or {}
            stem_entry = stems.get(str(args.channel)) if args.channel is not None else None
            stem_p = stem_entry.get("path") if isinstance(stem_entry, dict) else stem_entry
            src = stem_p or raw.get("audio_path")
            s_sec = resolve_time_or_wallclock(args.start, hearing_start_iso=str(raw.get("wall_clock_start") or ""), duration_seconds=float(raw.get("duration_seconds") or 0.0))
            e_sec = resolve_time_or_wallclock(args.end, hearing_start_iso=str(raw.get("wall_clock_start") or ""), duration_seconds=float(raw.get("duration_seconds") or 0.0))
            out_p = Path(args.out) if args.out else (get_exports_dir() / "clips" / f"clip_{args.hearing_id[:10]}_{int(s_sec)}s_{int(e_sec)}s.{args.format}")
            clip_res = extract_clip(src, start_seconds=s_sec, end_seconds=e_sec, output_path=out_p, output_format=args.format)
            _print({"status": "ok", **clip_res}, as_json=True)
        elif args.cmd == "transcribe":
            _print(
                transcribe_vault_hearing(
                    vault, policy, args.hearing_id, channel_mode=args.channel_mode, profile=args.profile, enable_whisper=args.whisper, language=args.language
                ),
                as_json=True,
            )
        elif args.cmd == "import-transcript":
            _print(import_external_transcript(vault, policy, args.hearing_id, args.source_path), as_json=True)
        elif args.cmd == "transcript":
            if args.action == "reanalyze":
                _print(reanalyze_speakers_in_transcript(vault, policy, args.hearing_id), as_json=True)
            elif args.action == "analyze":
                _print(analyze_hearing(vault, policy, args.hearing_id), as_json=True)
            elif args.action == "reset":
                _print(reset_transcript_to_original(vault, policy, args.hearing_id), as_json=True)
            elif args.action == "rename-speaker":
                _print(
                    edit_and_sync_transcript(
                        vault, policy, args.hearing_id, rename_speaker_from=args.src_speaker, rename_speaker_to=args.dst_speaker
                    ),
                    as_json=True,
                )
            elif args.action == "translate":
                sup_tr = None
                if args.translations_file:
                    sup_tr = json.loads(Path(args.translations_file).expanduser().read_text(encoding="utf-8"))
                _print(
                    translate_hearing_transcript(
                        vault,
                        policy,
                        args.hearing_id,
                        target_language=args.dst_speaker,
                        bilingual_mode=args.bilingual_mode,
                        translations=sup_tr,
                        reviewer_name=args.reviewer_name,
                        reviewer_license=args.reviewer_license,
                        review_status=args.review_status,
                        export_formats=args.formats,
                    ),
                    as_json=True,
                )
        elif args.cmd == "scan":
            roots = list(args.paths or [])
            if not roots:
                sf = [str(f.get("path") or "") for f in vault.list_search_folders() if f.get("path")]
                roots = [r["path"] for r in default_scan_roots(extra_folders=sf)]
            existing = {str(h.get("source_path") or "") for h in vault.list_hearings(limit=2000) if h.get("source_path")}
            res = scan_for_ftr_recordings(
                roots,
                query=args.query,
                max_depth=args.max_depth,
                include_zips=not args.no_zips,
                existing_source_paths=existing,
            )
            _print(res, as_json=True)
        elif args.cmd == "search-folders":
            if args.action == "list":
                _print({"folders": vault.list_search_folders()}, as_json=True)
            elif args.action == "add":
                _print(vault.add_search_folder(args.folder_path), as_json=True)
            elif args.action == "remove":
                _print(vault.remove_search_folder(args.folder_path), as_json=True)
            elif args.action == "scan":
                if args.folder_path:
                    _print(scan_ftr_search_folder(args.folder_path), as_json=True)
                else:
                    _print({"scans": [scan_ftr_search_folder(f["path"]) for f in vault.list_search_folders() if Path(str(f["path"])).is_dir()]}, as_json=True)
        elif args.cmd == "watch":
            w = FtrWatchEngine(vault, policy)
            if args.action == "status":
                _print({"status": w.status(), "rules": w.list_rules()}, as_json=True)
            elif args.action == "list":
                _print({"rules": w.list_rules()}, as_json=True)
            elif args.action == "run-once":
                _print(w.run_once(folder_path=args.folder, dry_run=args.dry_run), as_json=True)
            elif args.action == "probe":
                res = w.delta_probe(
                    folder_path=args.folder,
                    seed_if_empty=args.seed,
                    update_snapshots=not args.no_save,
                )
                _print(res, as_json=True)
                return 0 if res.get("status") == "ok" else 1
        elif args.cmd == "policy":
            if args.action == "status":
                _print(policy.summary(), as_json=True)
            elif args.action == "lock":
                _print(policy.lock(args.pin), as_json=True)
            elif args.action == "unlock":
                _print(policy.unlock(args.pin), as_json=True)
            elif args.action == "add-ignore":
                _print(policy.add_ignore(args.kind or "case", args.value or ""), as_json=True)
            elif args.action == "remove-ignore":
                _print(policy.remove_ignore(args.kind or "case", args.value or ""), as_json=True)
        elif args.cmd == "hosting":
            act_map = {"local-only": "local_only", "intranet": "intranet", "rotate-token": "rotate_token", "status": "status"}
            _print(manage_hosting_action(act_map[args.action]), as_json=True)
        elif args.cmd == "dashboard":
            start_hosting_server(host=args.host, port=args.port, background=False)
        elif args.cmd == "app":
            if args.action == "install":
                _print(install_local_desktop_app(create_desktop_shortcut=not args.no_desktop), as_json=True)
            else:
                _print(open_dashboard_window(), as_json=True)
        return 0
    except Exception as exc:
        _print({"status": "error", "error": str(exc)}, as_json=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
