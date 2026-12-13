"""FFmpeg/FFprobe audio helpers, SHA-256 hashing, waveform extraction, clipping, and wall-clock time resolution."""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import re
import shutil
import struct
import subprocess
import sys
from pathlib import Path
from typing import Any

from .resources import apply_subprocess_limits, compute_resource_budget


def find_ffmpeg() -> str | None:
    """Locate ffmpeg binary on PATH, common Windows locations, or via imageio-ffmpeg."""
    env_bin = os.environ.get("ROSHI_FFMPEG_BIN", "").strip()
    if env_bin and Path(env_bin).is_file():
        return env_bin
    which = shutil.which("ffmpeg")
    if which:
        return which
    for cand in (
        r"C:\ProgramData\chocolatey\bin\ffmpeg.exe",
        r"C:\ffmpeg\bin\ffmpeg.exe",
        "/opt/homebrew/bin/ffmpeg",
        "/usr/local/bin/ffmpeg",
        "/opt/local/bin/ffmpeg",
        "/usr/bin/ffmpeg",
        "/snap/bin/ffmpeg",
    ):
        if Path(cand).is_file():
            return cand
    try:
        import imageio_ffmpeg  # type: ignore

        exe = imageio_ffmpeg.get_ffmpeg_exe()
        if exe and Path(exe).is_file():
            return exe
    except Exception:
        pass
    return None


def find_ffprobe() -> str | None:
    """Locate ffprobe binary on PATH or alongside ffmpeg."""
    env_bin = os.environ.get("ROSHI_FFPROBE_BIN", "").strip()
    if env_bin and Path(env_bin).is_file():
        return env_bin
    which = shutil.which("ffprobe")
    if which:
        return which
    ff = find_ffmpeg()
    if ff:
        sibling = Path(ff).with_name("ffprobe.exe" if sys.platform == "win32" else "ffprobe")
        if sibling.is_file():
            return str(sibling)
    for cand in (
        r"C:\ProgramData\chocolatey\bin\ffprobe.exe",
        r"C:\ffmpeg\bin\ffprobe.exe",
        "/opt/homebrew/bin/ffprobe",
        "/usr/local/bin/ffprobe",
        "/opt/local/bin/ffprobe",
        "/usr/bin/ffprobe",
        "/snap/bin/ffprobe",
    ):
        if Path(cand).is_file():
            return cand
    return None


def compute_sha256(file_path: Path | str) -> str:
    h = hashlib.sha256()
    with open(file_path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def parse_elapsed_seconds(value: str | int | float | None) -> float | None:
    """Parse elapsed timestamp ('HH:MM:SS(.ms)', 'MM:SS(.ms)', or float seconds)."""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return max(0.0, float(value))
    s = str(value).strip()
    if not s:
        return None
    if ":" not in s:
        return max(0.0, float(s))
    parts = s.split(":")
    if len(parts) == 2:
        return max(0.0, float(parts[0]) * 60.0 + float(parts[1]))
    if len(parts) == 3:
        return max(0.0, float(parts[0]) * 3600.0 + float(parts[1]) * 60.0 + float(parts[2]))
    raise ValueError(f"Unsupported elapsed timestamp: {value!r}")


def parse_wall_clock_to_elapsed(
    wall_clock_spec: str | None,
    *,
    hearing_start_iso: str = "",
    duration_seconds: float = 0.0,
) -> float | None:
    """Convert a wall-clock courtroom time ('09:04:15 AM', '14:32:10', or ISO datetime) to elapsed seconds."""
    if not wall_clock_spec or not hearing_start_iso:
        return None
    raw = str(wall_clock_spec).strip()
    if not raw:
        return None

    try:
        base = dt.datetime.fromisoformat(hearing_start_iso.replace("Z", "+00:00"))
    except ValueError:
        return None
    base_naive = base.replace(tzinfo=None)

    # Full ISO datetime
    if "T" in raw or re.match(r"^\d{4}-\d{2}-\d{2}", raw):
        try:
            target = dt.datetime.fromisoformat(raw.replace("Z", "+00:00")).replace(tzinfo=None)
            delta = (target - base_naive).total_seconds()
            if delta < 0:
                return None
            return min(duration_seconds, delta) if duration_seconds > 0 else delta
        except ValueError:
            pass

    # Time of day: HH:MM(:SS(.ms)) [AM|PM]
    m = re.fullmatch(
        r"(\d{1,2}):(\d{2})(?::(\d{2}(?:\.\d+)?))?\s*(AM|PM)?",
        raw,
        re.IGNORECASE,
    )
    if not m:
        return None
    hh = int(m.group(1))
    mm = int(m.group(2))
    ss_float = float(m.group(3) or "0")
    ampm = (m.group(4) or "").upper()
    if ampm == "PM" and hh < 12:
        hh += 12
    elif ampm == "AM" and hh == 12:
        hh = 0
    sec_int = int(ss_float)
    usec = int(round((ss_float - sec_int) * 1_000_000))
    candidate = base_naive.replace(hour=hh % 24, minute=mm % 60, second=sec_int % 60, microsecond=usec)
    delta = (candidate - base_naive).total_seconds()
    # Handle recordings that cross midnight
    if delta < -3600:
        candidate_next = candidate + dt.timedelta(days=1)
        delta_next = (candidate_next - base_naive).total_seconds()
        if 0 <= delta_next <= max(duration_seconds + 60, 86400):
            delta = delta_next
    if delta < 0:
        return None
    return min(duration_seconds, delta) if duration_seconds > 0 else delta


def resolve_time_or_wallclock(
    value: str | int | float | None,
    *,
    hearing_start_iso: str = "",
    duration_seconds: float = 0.0,
) -> float | None:
    """Resolve either an AM/PM or ISO wall-clock timestamp OR an elapsed MM:SS / seconds offset."""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return max(0.0, float(value))
    s = str(value).strip()
    if not s:
        return None
    if re.search(r"(?:AM|PM)$", s, re.IGNORECASE) or "T" in s or re.match(r"^\d{4}-\d{2}-\d{2}", s):
        wc = parse_wall_clock_to_elapsed(
            s, hearing_start_iso=hearing_start_iso, duration_seconds=duration_seconds
        )
        if wc is not None:
            return wc
    # Also if hearing_start_iso is present and HH:MM:SS falls cleanly inside [start, end] wall clock while outside duration?
    elapsed = parse_elapsed_seconds(s)
    if elapsed is not None and duration_seconds > 0 and elapsed > duration_seconds + 5 and hearing_start_iso:
        wc = parse_wall_clock_to_elapsed(
            s, hearing_start_iso=hearing_start_iso, duration_seconds=duration_seconds
        )
        if wc is not None:
            return wc
    return elapsed


def format_duration_hms(seconds: float) -> str:
    total = max(0, int(round(seconds)))
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    if h > 0:
        return f"{h:02d}:{m:02d}:{s:02d}"
    return f"{m:02d}:{s:02d}"


def format_wall_clock_at(hearing_start_iso: str, elapsed_seconds: float) -> str:
    """Return local courtroom wall-clock display string for an elapsed offset."""
    if not hearing_start_iso:
        return ""
    try:
        base = dt.datetime.fromisoformat(hearing_start_iso.replace("Z", "+00:00"))
        target = base + dt.timedelta(seconds=max(0.0, float(elapsed_seconds)))
        return target.strftime("%Y-%m-%d %I:%M:%S %p").lstrip("0")
    except Exception:
        return ""


def probe_media(path: Path | str) -> dict[str, Any]:
    """Run ffprobe to extract duration, format, codec, channel count, sample rate, and video streams."""
    p = Path(path)
    out: dict[str, Any] = {
        "path": str(p),
        "size_bytes": p.stat().st_size if p.is_file() else 0,
        "duration_seconds": 0.0,
        "sample_rate": None,
        "channels": None,
        "codec_name": "",
        "codec_long_name": "",
        "format_name": "",
        "creation_time": "",
        "audio_streams": [],
        "video_streams": [],
        "has_video": False,
        "ffprobe_available": False,
        "raw": {},
    }
    ffprobe = find_ffprobe()
    if not ffprobe or not p.is_file():
        return out
    out["ffprobe_available"] = True
    try:
        proc = subprocess.run(
            [
                ffprobe,
                "-v",
                "quiet",
                "-print_format",
                "json",
                "-show_format",
                "-show_streams",
                str(p),
            ],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        if proc.returncode != 0 or not proc.stdout.strip():
            out["probe_error"] = (proc.stderr or "").strip()[:300]
            return out
        data = json.loads(proc.stdout)
        out["raw"] = data
        fmt = data.get("format") or {}
        tags = fmt.get("tags") or {}
        out["format_name"] = str(fmt.get("format_name") or "")
        out["creation_time"] = str(tags.get("creation_time") or "")
        if fmt.get("duration"):
            try:
                out["duration_seconds"] = round(float(fmt["duration"]), 3)
            except (TypeError, ValueError):
                pass
        for st in data.get("streams") or []:
            stype = str(st.get("codec_type") or "").lower()
            if stype == "audio":
                info = {
                    "index": int(st.get("index", 0)),
                    "codec_name": str(st.get("codec_name") or ""),
                    "codec_long_name": str(st.get("codec_long_name") or ""),
                    "codec_tag_string": str(st.get("codec_tag_string") or ""),
                    "channels": int(st.get("channels") or 0),
                    "sample_rate": int(st.get("sample_rate") or 0) if st.get("sample_rate") else None,
                    "bit_rate": int(st.get("bit_rate") or 0) if st.get("bit_rate") else None,
                    "duration": float(st.get("duration") or 0.0) if st.get("duration") else None,
                }
                out["audio_streams"].append(info)
                if not out["codec_name"]:
                    out["codec_name"] = info["codec_name"]
                    out["codec_long_name"] = info["codec_long_name"]
                    out["channels"] = info["channels"]
                    out["sample_rate"] = info["sample_rate"]
                if out["duration_seconds"] <= 0 and info["duration"]:
                    out["duration_seconds"] = round(float(info["duration"]), 3)
            elif stype == "video":
                out["video_streams"].append(
                    {
                        "index": int(st.get("index", 0)),
                        "codec_name": str(st.get("codec_name") or ""),
                        "width": int(st.get("width") or 0),
                        "height": int(st.get("height") or 0),
                    }
                )
        out["has_video"] = bool(out["video_streams"])
    except Exception as exc:
        out["probe_error"] = str(exc)
    return out


def generate_waveform_peaks(
    audio_path: Path | str,
    *,
    num_bins: int = 240,
    resource_profile: str = "balanced",
) -> list[float]:
    """Compute normalized [0.0..1.0] amplitude envelope bins quickly via FFmpeg PCM pipe."""
    ffmpeg = find_ffmpeg()
    p = Path(audio_path)
    if not ffmpeg or not p.is_file():
        return []
    bins = max(40, min(1000, int(num_bins or 240)))
    budget = compute_resource_budget(resource_profile)
    env, popen_kwargs = apply_subprocess_limits(budget=budget)
    cmd = [
        ffmpeg,
        "-nostdin",
        "-v",
        "error",
        "-threads",
        str(budget.ffmpeg_threads),
        "-i",
        str(p),
        "-ac",
        "1",
        "-ar",
        "1000",
        "-f",
        "s16le",
        "-",
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, env=env, timeout=45, check=False, **popen_kwargs)
        raw = proc.stdout
        if proc.returncode != 0 or len(raw) < 4:
            return []
        sample_count = len(raw) // 2
        samples = struct.unpack(f"<{sample_count}h", raw[: sample_count * 2])
        if not samples:
            return []
        step = max(1, len(samples) / bins)
        peaks: list[float] = []
        max_val = 1
        for i in range(bins):
            s_idx = int(i * step)
            e_idx = max(s_idx + 1, min(len(samples), int((i + 1) * step)))
            seg_max = max(abs(x) for x in samples[s_idx:e_idx])
            peaks.append(float(seg_max))
            if seg_max > max_val:
                max_val = seg_max
        return [round(v / max_val, 3) for v in peaks]
    except Exception:
        return []


def extract_clip(
    source_path: Path | str,
    *,
    start_seconds: float,
    end_seconds: float,
    output_path: Path | str,
    output_format: str = "mp3",
    channel_index: int | None = None,
    normalize: bool = False,
    resource_profile: str = "balanced",
) -> dict[str, Any]:
    """Extract a clean playable clip (full mix or specific 1-based courtroom channel)."""
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        raise FileNotFoundError("FFmpeg not found. Install FFmpeg or `imageio-ffmpeg` to extract audio clips.")
    src = Path(source_path)
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    dur = max(0.2, float(end_seconds) - max(0.0, float(start_seconds)))
    fmt = output_format.strip().lower()
    if fmt not in ("mp3", "wav", "m4a", "flac"):
        raise ValueError(f"Unsupported clip format: {output_format!r}")

    budget = compute_resource_budget(resource_profile)
    env, popen_kwargs = apply_subprocess_limits(budget=budget)
    filters: list[str] = []
    if channel_index is not None and int(channel_index) >= 1:
        ch0 = int(channel_index) - 1
        filters.append(f"pan=mono|c0=c{ch0}")
    if normalize:
        filters.append("dynaudnorm")

    tmp_out = out.with_suffix(f".part.{fmt}")
    cmd = [
        ffmpeg,
        "-y",
        "-nostdin",
        "-v",
        "error",
        "-threads",
        str(budget.ffmpeg_threads),
        "-ss",
        f"{max(0.0, float(start_seconds)):.3f}",
        "-t",
        f"{dur:.3f}",
        "-i",
        str(src),
    ]
    if filters:
        cmd.extend(["-af", ",".join(filters)])
    if fmt == "mp3":
        cmd.extend(["-c:a", "libmp3lame", "-b:a", "192k"])
    elif fmt == "wav":
        cmd.extend(["-c:a", "pcm_s16le", "-ar", "24000"])
    elif fmt == "m4a":
        cmd.extend(["-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart"])
    elif fmt == "flac":
        cmd.extend(["-c:a", "flac"])
    cmd.append(str(tmp_out))

    proc = subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=180, check=False, **popen_kwargs)
    if proc.returncode != 0 or not tmp_out.is_file():
        tmp_out.unlink(missing_ok=True)
        raise RuntimeError(f"FFmpeg clip extraction failed: {(proc.stderr or proc.stdout)[:400]}")
    tmp_out.replace(out)
    return {
        "output_path": str(out),
        "format": fmt,
        "start_seconds": round(max(0.0, float(start_seconds)), 3),
        "end_seconds": round(max(0.0, float(start_seconds)) + dur, 3),
        "duration_seconds": round(dur, 3),
        "channel_index": channel_index,
        "size_bytes": out.stat().st_size,
        "sha256": compute_sha256(out),
    }


def open_in_player(file_path: Path | str) -> tuple[bool, str | None]:
    p = Path(file_path)
    if not p.exists():
        return False, f"File does not exist: {p}"
    try:
        if sys.platform == "win32":
            os.startfile(str(p))  # type: ignore[attr-defined]
            return True, None
        if sys.platform == "darwin":
            subprocess.Popen(["open", str(p)])
            return True, None
        subprocess.Popen(["xdg-open", str(p)])
        return True, None
    except Exception as exc:
        return False, str(exc)
