"""Native FTR audio converter, multi-channel splitter, sequential folder stitcher & studio media builder.

Capabilities:
- Stitch sequential `.trm` / `.ftr` segments in chronological order into a single continuous output
- Export combined mixes OR separate isolated per-channel files (`ch01_...` .. `ch0N_...`) in one fast FFmpeg pass
- Export custom channel subsets (e.g. `channels=[1, 2, 8]`) or FTR-style spatial stereo vs mono blends
- Support elapsed OR wall-clock time-range trimming (`start_time` / `end_time`)
- Support `.wav`, `.mp3`, `.m4a`, `.flac`, `.ogg`
- Enforce Roshi resource guardrails (`gentle`, `balanced`, `max` CPU thread caps & RAM watermarks)
- Never bypasses DRM — detects and reports protected/sealed sources cleanly
"""

from __future__ import annotations

import json
import re
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from .audio import (
    compute_sha256,
    find_ffmpeg,
    generate_waveform_peaks,
    resolve_time_or_wallclock,
)
from .config import get_exports_dir
from .ftr_format import discover_ftr_session
from .resources import (
    apply_subprocess_limits,
    check_ram_headroom_and_pace,
    compute_resource_budget,
)

SUPPORTED_EXPORT_FORMATS = ("wav", "mp3", "m4a", "flac", "ogg")


def _codec_args_for_format(fmt: str, *, sample_rate: int | None = None) -> list[str]:
    f = fmt.strip().lower()
    args: list[str] = []
    if f == "wav":
        args.extend(["-c:a", "pcm_s16le"])
        if sample_rate:
            args.extend(["-ar", str(int(sample_rate))])
    elif f == "mp3":
        args.extend(["-c:a", "libmp3lame", "-b:a", "192k"])
        if sample_rate:
            args.extend(["-ar", str(int(sample_rate))])
    elif f == "m4a":
        args.extend(["-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart"])
        if sample_rate:
            args.extend(["-ar", str(int(sample_rate))])
    elif f == "flac":
        args.extend(["-c:a", "flac"])
        if sample_rate:
            args.extend(["-ar", str(int(sample_rate))])
    elif f == "ogg":
        args.extend(["-c:a", "libvorbis", "-q:a", "5"])
        if sample_rate:
            args.extend(["-ar", str(int(sample_rate))])
    else:
        raise ValueError(f"Unsupported output format {fmt!r}; choose from {SUPPORTED_EXPORT_FORMATS}.")
    return args


def _safe_stem(text: str, max_len: int = 64) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", str(text or "").strip())
    cleaned = re.sub(r"_+", "_", cleaned).strip("._-")
    return (cleaned[:max_len].rstrip("._-")) or "ftr_hearing"


def _write_concat_list(segments: list[dict[str, Any]], list_path: Path) -> None:
    lines: list[str] = []
    for seg in segments:
        p = str(seg["path"]).replace("'", "'\\''")
        lines.append(f"file '{p}'")
    list_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _build_spatial_stereo_filter(channel_indices_1based: list[int], total_channels: int) -> str:
    """Build an FFmpeg `pan=stereo|...` filter distributing courtroom mics naturally across L/R ears."""
    if not channel_indices_1based:
        return "pan=mono|c0=c0"
    if len(channel_indices_1based) == 1:
        c0 = channel_indices_1based[0] - 1
        return f"pan=stereo|c0=c{c0}|c1=c{c0}"
    left_terms: list[str] = []
    right_terms: list[str] = []
    n = len(channel_indices_1based)
    for pos, ch_1b in enumerate(channel_indices_1based):
        c0 = ch_1b - 1
        if n == 2:
            if pos == 0:
                left_terms.append(f"0.85*c{c0}")
                right_terms.append(f"0.25*c{c0}")
            else:
                left_terms.append(f"0.25*c{c0}")
                right_terms.append(f"0.85*c{c0}")
        else:
            # Spread channels gently L -> C -> R so crosstalk remains intelligible on headphones
            ratio = pos / max(1, n - 1)  # 0.0 (left) .. 1.0 (right)
            w_l = round(max(0.22, 0.85 * (1.0 - ratio * 0.72)) / max(1.0, n * 0.45), 3)
            w_r = round(max(0.22, 0.85 * (0.28 + ratio * 0.72)) / max(1.0, n * 0.45), 3)
            left_terms.append(f"{w_l}*c{c0}")
            right_terms.append(f"{w_r}*c{c0}")
    _ = total_channels
    return f"pan=stereo|c0={'+'.join(left_terms)}|c1={'+'.join(right_terms)}"


def convert_ftr_source(
    source_path: Path | str,
    *,
    output_dir: Path | str | None = None,
    output_format: str = "wav",
    separate_channels: bool = False,
    also_create_mix: bool = True,
    channels: list[int] | None = None,
    include_silent_channels: bool = False,
    mono: bool = False,
    normalize: bool = True,
    sample_rate: int | None = None,
    start_time: str | float | None = None,
    end_time: str | float | None = None,
    stem: str | None = None,
    resource_profile: str = "balanced",
    session_info: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Convert a `.trm` file or sequential FTR folder into standard audio + optional isolated channel stems."""
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        raise FileNotFoundError("FFmpeg not found. Install FFmpeg or `imageio-ffmpeg` to convert FTR recordings.")

    fmt = output_format.strip().lower()
    if fmt not in SUPPORTED_EXPORT_FORMATS:
        raise ValueError(f"Unsupported format {output_format!r}. Choose one of: {', '.join(SUPPORTED_EXPORT_FORMATS)}.")

    session = session_info or discover_ftr_session(
        source_path,
        measure_channels=True,
        resource_profile=resource_profile,
    )
    if (session.get("drm") or {}).get("restricted"):
        return {
            "status": "drm_restricted",
            "source_path": session["source_path"],
            "drm": session["drm"],
            "message": session["drm"]["reason"],
        }

    segments = session.get("segments") or []
    if not segments:
        raise FileNotFoundError(f"No readable FTR segments found at {source_path!r}.")

    total_dur = float(session.get("total_duration_seconds") or 0.0)
    wall_start = str(session.get("wall_clock_start") or "")
    start_s = resolve_time_or_wallclock(start_time, hearing_start_iso=wall_start, duration_seconds=total_dur) if start_time is not None else None
    end_s = resolve_time_or_wallclock(end_time, hearing_start_iso=wall_start, duration_seconds=total_dur) if end_time is not None else None
    if start_s is not None and end_s is not None and end_s <= start_s:
        raise ValueError("end_time must be after start_time.")

    total_ch = max(1, int(session.get("channels_count") or 1))
    all_channels = session.get("channels") or []
    if channels:
        selected_chs = sorted({int(c) for c in channels if 1 <= int(c) <= total_ch})
        if not selected_chs:
            raise ValueError(f"No valid channel numbers in {channels!r}; recording has {total_ch} channel(s).")
    else:
        if include_silent_channels:
            selected_chs = list(range(1, total_ch + 1))
        else:
            active_chs = [int(c["channel_index"]) for c in all_channels if c.get("active")]
            selected_chs = active_chs or list(range(1, total_ch + 1))

    base_stem = _safe_stem(stem or session.get("title") or Path(source_path).stem)
    dest_dir = Path(output_dir).expanduser().resolve() if output_dir else (get_exports_dir() / base_stem)
    dest_dir.mkdir(parents=True, exist_ok=True)

    check_ram_headroom_and_pace(resource_profile)
    budget = compute_resource_budget(resource_profile)
    env, popen_kwargs = apply_subprocess_limits(budget=budget)

    exported_files: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory(prefix="roshi_ftr_conv_") as td:
        td_path = Path(td)
        if len(segments) == 1:
            input_args = ["-i", segments[0]["path"]]
        else:
            list_file = td_path / "segments.txt"
            _write_concat_list(segments, list_file)
            input_args = ["-f", "concat", "-safe", "0", "-i", str(list_file)]

        seek_args: list[str] = []
        if start_s is not None and start_s > 0:
            seek_args.extend(["-ss", f"{start_s:.3f}"])
        if end_s is not None:
            dur_trim = max(0.2, end_s - (start_s or 0.0))
            seek_args.extend(["-t", f"{dur_trim:.3f}"])

        codec_args = _codec_args_for_format(fmt, sample_rate=sample_rate)
        ch_meta_by_idx = {int(c["channel_index"]): c for c in all_channels}

        # Build ONE filter_complex pass when splitting channels + mix so we decode the .trm files only ONCE!
        fc_parts: list[str] = []
        outputs_spec: list[tuple[str, str, Path, int | None]] = []  # (map_label, role, final_path, ch_idx)

        need_mix = also_create_mix or (not separate_channels)
        if separate_channels and len(selected_chs) > 0:
            if need_mix:
                split_count = 2
                fc_parts.append(f"[0:a]asplit={split_count}[amixsrc][achsrc]")
                mix_in = "[amixsrc]"
                ch_in = "[achsrc]"
            else:
                mix_in = "[0:a]"
                ch_in = "[0:a]"
        else:
            mix_in = "[0:a]"
            ch_in = "[0:a]"

        if need_mix:
            if mono or len(selected_chs) == 1:
                terms = "+".join(f"c{c - 1}" for c in selected_chs)
                norm_scale = f"/{len(selected_chs)}" if len(selected_chs) > 1 else ""
                pan_expr = f"pan=mono|c0={terms}{norm_scale}" if len(selected_chs) == 1 else f"pan=mono|c0=({terms}){norm_scale}"
            else:
                pan_expr = _build_spatial_stereo_filter(selected_chs, total_ch)
            norm_chain = ",dynaudnorm" if normalize else ""
            fc_parts.append(f"{mix_in}{pan_expr}{norm_chain}[out_mix]")
            mix_name = f"{base_stem}_mix.{fmt}" if separate_channels else f"{base_stem}.{fmt}"
            outputs_spec.append(("[out_mix]", "mix", dest_dir / mix_name, None))

        if separate_channels:
            split_defs = "".join(f"[c_raw_{i}]" for i in range(total_ch))
            fc_parts.append(f"{ch_in}channelsplit=channel_layout={total_ch}c{split_defs}")
            used_raw = set()
            for ch_idx in selected_chs:
                c0 = ch_idx - 1
                used_raw.add(c0)
                lbl = f"out_ch_{ch_idx}"
                norm_chain = "aformat=channel_layouts=mono,dynaudnorm" if normalize else "aformat=channel_layouts=mono"
                fc_parts.append(f"[c_raw_{c0}]{norm_chain}[{lbl}]")
                ch_obj = ch_meta_by_idx.get(ch_idx) or {}
                role_slug = _safe_stem(ch_obj.get("role") or ch_obj.get("label") or f"ch{ch_idx:02d}", max_len=28)
                out_name = f"{base_stem}_ch{ch_idx:02d}_{role_slug}.{fmt}"
                outputs_spec.append((f"[{lbl}]", f"channel_{ch_idx}", dest_dir / out_name, ch_idx))
            # Sink any unselected channels so FFmpeg filtergraph has zero unconnected pads
            for raw_i in range(total_ch):
                if raw_i not in used_raw:
                    fc_parts.append(f"[c_raw_{raw_i}]anullsink")

        cmd = [
            ffmpeg,
            "-y",
            "-nostdin",
            "-v",
            "error",
            "-threads",
            str(budget.ffmpeg_threads),
            *seek_args,
            *input_args,
            "-filter_complex",
            ";".join(fc_parts),
        ]

        tmp_paths: list[tuple[Path, Path, str, int | None]] = []
        for map_lbl, role, final_p, ch_idx in outputs_spec:
            tmp_p = final_p.with_suffix(f".part.{fmt}")
            tmp_paths.append((tmp_p, final_p, role, ch_idx))
            cmd.extend(["-map", map_lbl, *codec_args, str(tmp_p)])

        proc = subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=1800, check=False, **popen_kwargs)
        if proc.returncode != 0:
            for tmp_p, _, _, _ in tmp_paths:
                tmp_p.unlink(missing_ok=True)
            raise RuntimeError(f"FFmpeg FTR conversion failed: {(proc.stderr or proc.stdout)[:500]}")

        for tmp_p, final_p, role, ch_idx in tmp_paths:
            if tmp_p.is_file():
                tmp_p.replace(final_p)
                exported_files.append(
                    {
                        "role": role,
                        "channel_index": ch_idx,
                        "path": str(final_p),
                        "filename": final_p.name,
                        "format": fmt,
                        "size_bytes": final_p.stat().st_size,
                        "sha256": compute_sha256(final_p),
                    }
                )

    manifest = {
        "source_path": session["source_path"],
        "source_type": session["source_type"],
        "output_dir": str(dest_dir),
        "output_format": fmt,
        "wall_clock_start": wall_start,
        "wall_clock_end": session.get("wall_clock_end") or "",
        "total_duration_seconds": total_dur,
        "segment_count": len(segments),
        "segments": segments,
        "session_breaks": session.get("session_breaks") or [],
        "selected_channels": selected_chs,
        "exported_files": exported_files,
        "resource_profile": budget.profile,
    }
    manifest_path = dest_dir / f"{base_stem}_manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    return {
        "status": "ok",
        "output_dir": str(dest_dir),
        "manifest_path": str(manifest_path),
        "exported_count": len(exported_files),
        "exported_files": exported_files,
        "selected_channels": selected_chs,
        "wall_clock_start": wall_start,
        "total_duration_seconds": total_dur,
        "segment_count": len(segments),
        "resource_profile": budget.profile,
    }


def prepare_vault_player_media(
    session_info: dict[str, Any],
    hearing_folder: Path,
    *,
    extract_active_stems: bool = True,
    resource_profile: str = "balanced",
) -> dict[str, Any]:
    """Build browser-ready stitched `.m4a` preview mix + per-channel isolated `.m4a` stems + waveform peaks."""
    hearing_folder.mkdir(parents=True, exist_ok=True)
    if (session_info.get("drm") or {}).get("restricted"):
        return {
            "status": "drm_restricted",
            "audio_path": "",
            "audio_sha256": "",
            "channel_stems": {},
            "waveform_peaks": [],
        }

    channels = session_info.get("channels") or []
    active_chs = [int(c["channel_index"]) for c in channels if c.get("active")]
    if not active_chs:
        active_chs = list(range(1, max(1, int(session_info.get("channels_count") or 1)) + 1))

    ch_dir = hearing_folder / "media"
    ch_dir.mkdir(parents=True, exist_ok=True)

    # For single-channel files, only build the mix without redundant stem copies
    do_separate = bool(extract_active_stems and int(session_info.get("channels_count") or 1) > 1)
    conv = convert_ftr_source(
        session_info["source_path"],
        output_dir=ch_dir,
        output_format="m4a",
        separate_channels=do_separate,
        also_create_mix=True,
        channels=active_chs,
        normalize=True,
        stem="hearing",
        resource_profile=resource_profile,
        session_info=session_info,
    )
    if conv.get("status") != "ok":
        return {
            "status": conv.get("status", "error"),
            "audio_path": "",
            "audio_sha256": "",
            "channel_stems": {},
            "waveform_peaks": [],
        }

    mix_path = ""
    mix_sha = ""
    stems: dict[str, dict[str, Any]] = {}
    for ef in conv.get("exported_files") or []:
        if ef["role"] == "mix":
            mix_path = ef["path"]
            mix_sha = ef["sha256"]
        elif ef["channel_index"] is not None:
            stems[str(ef["channel_index"])] = {
                "channel_index": int(ef["channel_index"]),
                "path": ef["path"],
                "sha256": ef["sha256"],
                "size_bytes": ef["size_bytes"],
            }

    peaks = generate_waveform_peaks(mix_path, num_bins=240, resource_profile=resource_profile) if mix_path else []
    if peaks:
        (hearing_folder / "waveform.json").write_text(json.dumps({"bins": peaks}) + "\n", encoding="utf-8")

    return {
        "status": "ok",
        "audio_path": mix_path,
        "audio_sha256": mix_sha,
        "channel_stems": stems,
        "waveform_peaks": peaks,
    }
