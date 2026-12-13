"""Native FTR (For The Record) parser, RIFF chunk metadata reader, channel profiler, DRM detector,
sequential `.trm` folder stitching planner, and sidecar clerk log-note parser.

Supports:
- Native `.trm` RIFF/AVI containers (`ftr` FTR Voice, `aac`, `wmapro`/`wmav2`) plus `.wav`/`.mp3`/`.m4a`/`.mp4`
- Decoding FTR RIFF header chunks (`TUTC`, `TLOC`, `USER`, `FILE`, `UDAT`, `FTRA`, `strf`, `LIST:INFO`)
- Decoding FTR filename conventions (`<Label>_YYYYMMDD-HHMM_<FILETIME_HEX>.trm`)
- Multi-channel courtroom mic activity analysis (1..8+ channels, active vs silent floor detection)
- Sequential `.trm` session grouping with exact courtroom wall-clock timestamps and gap/break ticks
- Sidecar clerk log notes (`.trs`, `.xml`, `.log`, `.txt`, `.csv`) into jump markers, case info & roster hints
- Honest DRM / sealed-recording / Justice Cloud web-only detection (never bypasses DRM or access controls)
"""

from __future__ import annotations

import csv
import datetime as dt
import io
import json
import re
import struct
import subprocess
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from .audio import compute_sha256, find_ffmpeg, probe_media
from .resources import apply_subprocess_limits, compute_resource_budget

SUPPORTED_FTR_EXTS = {".trm", ".ftr"}
SUPPORTED_AUDIO_EXTS = {".trm", ".ftr", ".wav", ".mp3", ".m4a", ".mp4", ".flac", ".ogg", ".opus", ".aac", ".wma", ".asf", ".avi"}
LOG_NOTE_EXTS = {".trs", ".xml", ".log", ".txt", ".csv"}

_FILETIME_EPOCH = dt.datetime(1601, 1, 1, tzinfo=dt.timezone.utc)
_FTR_FILENAME_RE = re.compile(
    r"^(?P<label>.+?)_(?P<date>\d{8})-(?P<hhmm>\d{4})_(?P<hex>[0-9a-fA-F]{16})\.(?P<ext>trm|ftr)$"
)
_GENERIC_DT_RE = re.compile(r"(?P<date>\d{4}[-_]?\d{2}[-_]?\d{2})[-_T ](?P<time>\d{2}[:_]?\d{2}(?:[:_]?\d{2})?)")


def filetime_to_datetime(filetime_val: int) -> dt.datetime | None:
    """Convert a 64-bit Windows FILETIME (100ns ticks since 1601-01-01) to a UTC-tagged datetime."""
    if not filetime_val or filetime_val < 116444736000000000:
        # Ignore values before 1970-01-01
        return None
    try:
        return _FILETIME_EPOCH + dt.timedelta(microseconds=filetime_val / 10.0)
    except OverflowError:
        return None


def _decode_ftr_text_payload(raw: bytes) -> str:
    """Decode UTF-16LE or UTF-8/Latin-1 padded header chunk payloads cleanly."""
    trimmed = raw.rstrip(b"\x00")
    if not trimmed:
        return ""
    # UTF-16LE heuristic: every second byte is often 0x00 for ASCII text
    if len(raw) >= 4 and raw[1] == 0 and raw[0] != 0:
        try:
            # Ensure even byte count up to double-null terminator
            even_end = len(raw) - (len(raw) % 2)
            txt = raw[:even_end].decode("utf-16le", errors="ignore").split("\x00", 1)[0].strip()
            if txt and sum(1 for ch in txt if ch.isprintable()) >= len(txt) * 0.8:
                return txt
        except Exception:
            pass
    txt_utf8 = trimmed.decode("utf-8", errors="replace").replace("\x00", " ").strip()
    return " ".join(txt_utf8.split())


def parse_ftr_riff_metadata(file_path: Path | str) -> dict[str, Any]:
    """Parse FTR-specific RIFF/AVI header chunks (`TUTC`, `TLOC`, `USER`, `FILE`, `UDAT`, `FTRA`, `strf`)."""
    p = Path(file_path)
    meta: dict[str, Any] = {
        "is_riff": False,
        "riff_form": "",
        "is_asf": False,
        "tutc_iso": "",
        "tloc_iso": "",
        "timezone_offset_seconds": None,
        "original_filename": "",
        "user_chunk": "",
        "udat_chunk": "",
        "ftra_frames": None,
        "wave_format_tag": "",
        "channels": None,
        "sample_rate": None,
        "info_tags": {},
        "drm_markers_found": [],
    }
    if not p.is_file():
        return meta

    try:
        with open(p, "rb") as fh:
            head = fh.read(min(p.stat().st_size, 131072))
    except OSError:
        return meta

    # ASF GUID magic check (30 26 B2 75 8E 66 CF 11 ...) + ASF Content Encryption Object GUID check
    if head.startswith(b"\x30\x26\xb2\x75\x8e\x66\xcf\x11"):
        meta["is_asf"] = True
        # ASF Content Encryption Object GUID: 22 11 B3 FB BD 23 11 D2 B4 B7 00 A0 C9 55 FC 6E
        enc_guid = bytes.fromhex("fb b3 11 22 23 bd d2 11 b4 b7 00 a0 c9 55 fc 6e")
        ext_enc_guid = bytes.fromhex("14 e6 8a 29 22 26 17 4c b9 35 da e0 7e e9 28 9c")
        if enc_guid in head or ext_enc_guid in head:
            meta["drm_markers_found"].append("asf_content_encryption_object")
        return meta

    if len(head) < 12 or head[:4] != b"RIFF":
        return meta

    meta["is_riff"] = True
    meta["riff_form"] = head[8:12].decode("latin1", errors="replace").strip()

    def _walk(off: int, end: int, depth: int = 0) -> None:
        while off + 8 <= end and depth <= 4:
            fcc = head[off : off + 4].decode("latin1", errors="replace")
            sz = struct.unpack_from("<I", head, off + 4)[0]
            payload_start = off + 8
            payload_end = min(end, payload_start + sz)
            payload = head[payload_start:payload_end]

            if fcc in ("RIFF", "LIST") and off + 12 <= end:
                ltype = head[off + 8 : off + 12].decode("latin1", errors="replace")
                if ltype != "movi":
                    _walk(off + 12, payload_end, depth + 1)
            else:
                if fcc == "TUTC" and len(payload) == 8:
                    val = struct.unpack_from("<Q", payload)[0]
                    parsed = filetime_to_datetime(val)
                    if parsed:
                        meta["tutc_iso"] = parsed.isoformat().replace("+00:00", "Z")
                elif fcc == "TLOC" and len(payload) == 8:
                    val = struct.unpack_from("<Q", payload)[0]
                    parsed = filetime_to_datetime(val)
                    if parsed:
                        meta["tloc_iso"] = parsed.replace(tzinfo=None).isoformat()
                elif fcc == "FILE":
                    txt = _decode_ftr_text_payload(payload)
                    if txt:
                        meta["original_filename"] = txt
                elif fcc == "USER":
                    txt = _decode_ftr_text_payload(payload)
                    if txt:
                        meta["user_chunk"] = txt
                elif fcc == "UDAT":
                    txt = _decode_ftr_text_payload(payload)
                    if txt:
                        meta["udat_chunk"] = txt
                elif fcc == "FTRA" and len(payload) >= 16:
                    vals = struct.unpack_from("<4I", payload)
                    meta["ftra_frames"] = int(vals[3])
                elif fcc == "strf" and len(payload) >= 16:
                    wfmt, nch, nsr = struct.unpack_from("<HHI", payload)
                    meta["wave_format_tag"] = hex(wfmt)
                    meta["channels"] = int(nch)
                    meta["sample_rate"] = int(nsr)
                elif fcc in ("INAM", "ICMT", "ICRD", "ISFT", "IART", "IGNR"):
                    txt = _decode_ftr_text_payload(payload)
                    if txt:
                        meta["info_tags"][fcc] = txt

            step = 8 + sz + (sz & 1)
            if step <= 8:
                break
            off += step

    _walk(12, len(head), 0)

    if meta["tloc_iso"] and meta["tutc_iso"]:
        try:
            t_loc = dt.datetime.fromisoformat(meta["tloc_iso"])
            t_utc = dt.datetime.fromisoformat(meta["tutc_iso"].replace("Z", "+00:00")).replace(tzinfo=None)
            offset_sec = int(round((t_loc - t_utc).total_seconds() / 60.0) * 60)
            meta["timezone_offset_seconds"] = offset_sec
            sign = "+" if offset_sec >= 0 else "-"
            abs_m = abs(offset_sec) // 60
            tz_suffix = f"{sign}{abs_m // 60:02d}:{abs_m % 60:02d}"
            meta["tloc_iso"] = f"{meta['tloc_iso']}{tz_suffix}"
        except Exception:
            pass
    return meta


def parse_ftr_filename(name: str) -> dict[str, Any]:
    """Parse `<Location>_YYYYMMDD-HHMM_<FILETIME_HEX>.trm` or fallback timestamp patterns."""
    m = _FTR_FILENAME_RE.match(name.strip())
    if m:
        label = m.group("label").strip()
        date_s = m.group("date")
        hhmm = m.group("hhmm")
        ft_val = int(m.group("hex"), 16)
        ft_dt = filetime_to_datetime(ft_val)
        return {
            "matched_ftr_pattern": True,
            "location_label": label,
            "date_str": f"{date_s[:4]}-{date_s[4:6]}-{date_s[6:8]}",
            "hhmm": f"{hhmm[:2]}:{hhmm[2:]}",
            "filetime_hex": m.group("hex").lower(),
            "filetime_iso_naive": ft_dt.replace(tzinfo=None).isoformat() if ft_dt else "",
        }

    stem = Path(name).stem
    m2 = _GENERIC_DT_RE.search(stem)
    date_str = ""
    if m2:
        raw_d = re.sub(r"[-_]", "", m2.group("date"))
        if len(raw_d) == 8:
            date_str = f"{raw_d[:4]}-{raw_d[4:6]}-{raw_d[6:8]}"
    return {
        "matched_ftr_pattern": False,
        "location_label": stem,
        "date_str": date_str,
        "hhmm": "",
        "filetime_hex": "",
        "filetime_iso_naive": "",
    }


def analyze_channel_levels(
    file_path: Path | str,
    *,
    channels_hint: int | None = None,
    sample_seconds: float | None = 60.0,
    resource_profile: str = "balanced",
) -> list[dict[str, Any]]:
    """Measure per-channel RMS/Peak dB levels using FFmpeg `astats` to distinguish active courtroom mics."""
    ffmpeg = find_ffmpeg()
    p = Path(file_path)
    if not ffmpeg or not p.is_file():
        return []

    budget = compute_resource_budget(resource_profile)
    env, popen_kwargs = apply_subprocess_limits(budget=budget)
    cmd = [ffmpeg, "-nostdin", "-v", "info", "-threads", str(budget.ffmpeg_threads)]
    if sample_seconds and float(sample_seconds) > 0:
        cmd.extend(["-t", f"{float(sample_seconds):.1f}"])
    cmd.extend([
        "-i",
        str(p),
        "-af",
        "astats=measure_perchannel=RMS_level+Peak_level:measure_overall=none",
        "-f",
        "null",
        "-",
    ])
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=90, check=False, **popen_kwargs)
    except Exception:
        return []

    parsed: dict[int, dict[str, Any]] = {}
    cur_ch: int | None = None
    for line in proc.stderr.splitlines():
        m_ch = re.search(r"Channel:\s*(\d+)", line)
        if m_ch:
            cur_ch = int(m_ch.group(1))
            parsed.setdefault(cur_ch, {"channel_index": cur_ch})
            continue
        if cur_ch is not None:
            if "RMS level dB:" in line:
                val_s = line.split("RMS level dB:", 1)[1].strip()
                try:
                    parsed[cur_ch]["rms_db"] = -120.0 if val_s == "-inf" else round(float(val_s), 2)
                except ValueError:
                    pass
            elif "Peak level dB:" in line:
                val_s = line.split("Peak level dB:", 1)[1].strip()
                try:
                    parsed[cur_ch]["peak_db"] = -120.0 if val_s == "-inf" else round(float(val_s), 2)
                except ValueError:
                    pass

    total = max(int(channels_hint or 0), max(parsed.keys(), default=0))
    out: list[dict[str, Any]] = []
    for idx in range(1, total + 1):
        row = parsed.get(idx) or {"channel_index": idx}
        rms = row.get("rms_db")
        peak = row.get("peak_db")
        # Anything above -84 dB RMS or -60 dB Peak likely carries mic/room signal rather than pure 16/24-bit floor
        active = bool(
            (rms is not None and rms > -84.0)
            or (peak is not None and peak > -60.0)
        )
        out.append(
            {
                "channel_index": idx,
                "label": f"Channel {idx}",
                "role": "",
                "rms_db": rms,
                "peak_db": peak,
                "active": active,
                "muted": False,
                "solo": False,
                "gain": 1.0,
            }
        )
    return out


def detect_drm_or_cloud_restriction(
    file_path_or_url: str,
    *,
    riff_meta: dict[str, Any] | None = None,
    probe: dict[str, Any] | None = None,
    test_decode: bool = True,
) -> dict[str, Any]:
    """Honestly detect DRM-protected `.trm` / sealed containers or Justice Cloud web-only links."""
    s = str(file_path_or_url or "").strip()
    if re.match(r"^https?://", s, re.IGNORECASE) and ("fortherecord" in s.lower() or "justicecloud" in s.lower()):
        return {
            "restricted": True,
            "kind": "justice_cloud_web_only",
            "reason": (
                "This appears to be an FTR Justice Cloud / web-player URL rather than a local downloadable `.trm` file. "
                "Roshi's FTR MCP never bypasses cloud authentication or web DRM."
            ),
            "guidance": (
                "Download an authorized recording copy (MP4/TRM/WAV) from your court/clerk portal or Justice Cloud export, "
                "then open or import that local file into Roshi's FTR MCP."
            ),
        }

    markers = list((riff_meta or {}).get("drm_markers_found") or [])
    if markers:
        return {
            "restricted": True,
            "kind": "drm_encrypted",
            "reason": f"Encrypted / DRM-protected container detected ({', '.join(markers)}). FFmpeg cannot decrypt proprietary DRM.",
            "guidance": (
                "Obtain an unencrypted `.trm`/`.wav`/`.mp4` court delivery or play authorized sealed audio inside the official "
                "For The Record Player with your valid court permissions."
            ),
        }

    p = Path(s)
    if probe and probe.get("ffprobe_available") and not probe.get("audio_streams") and not probe.get("video_streams"):
        err = str(probe.get("probe_error") or "")
        return {
            "restricted": True,
            "kind": "unreadable_or_encrypted",
            "reason": f"No readable audio/video streams found by ffprobe ({err or 'proprietary/encrypted payload'}).",
            "guidance": "Verify the `.trm` file is unencrypted and uncorrupted, or request an unsealed export from the court.",
        }

    if test_decode and p.is_file():
        ffmpeg = find_ffmpeg()
        if ffmpeg:
            budget = compute_resource_budget("gentle")
            env, popen_kwargs = apply_subprocess_limits(budget=budget)
            proc = subprocess.run(
                [ffmpeg, "-nostdin", "-v", "error", "-t", "1.0", "-i", str(p), "-f", "null", "-"],
                capture_output=True,
                text=True,
                env=env,
                timeout=20,
                check=False,
                **popen_kwargs,
            )
            stderr_low = (proc.stderr or "").lower()
            if proc.returncode != 0 or any(k in stderr_low for k in ("drm", "encrypted", "decryption", "cipher")):
                return {
                    "restricted": True,
                    "kind": "decode_restricted",
                    "reason": f"FFmpeg decoder reported an error or encryption restriction: {(proc.stderr or '').strip()[:300]}",
                    "guidance": (
                        "If this is a sealed or DRM-locked FTR recording, Roshi's FTR MCP will not attempt to bypass DRM. "
                        "Use official court-authorized exports or an unencrypted `.trm` file."
                    ),
                }
    return {"restricted": False, "kind": "clear", "reason": "", "guidance": ""}


def inspect_ftr_file(
    file_path: Path | str,
    *,
    measure_channels: bool = True,
    channel_sample_seconds: float | None = 45.0,
    resource_profile: str = "balanced",
) -> dict[str, Any]:
    """Perform full non-destructive technical inspection of one `.trm`/audio file."""
    p = Path(file_path).expanduser().resolve()
    if not p.is_file():
        raise FileNotFoundError(f"Recording file not found: {p}")

    probe = probe_media(p)
    riff_meta = parse_ftr_riff_metadata(p)
    fn_meta = parse_ftr_filename(p.name)
    drm = detect_drm_or_cloud_restriction(str(p), riff_meta=riff_meta, probe=probe, test_decode=True)

    channels_count = int(probe.get("channels") or riff_meta.get("channels") or 1)
    channels_info: list[dict[str, Any]] = []
    if measure_channels and not drm["restricted"] and channels_count >= 1:
        channels_info = analyze_channel_levels(
            p,
            channels_hint=channels_count,
            sample_seconds=channel_sample_seconds,
            resource_profile=resource_profile,
        )
    if not channels_info:
        default_active = None if not measure_channels else True
        channels_info = [
            {
                "channel_index": i + 1,
                "label": f"Channel {i + 1}",
                "role": "",
                "rms_db": None,
                "peak_db": None,
                "active": default_active,
                "muted": False,
                "solo": False,
                "gain": 1.0,
            }
            for i in range(max(1, channels_count))
        ]

    wall_start = riff_meta.get("tloc_iso") or fn_meta.get("filetime_iso_naive") or probe.get("creation_time") or ""
    dur = float(probe.get("duration_seconds") or 0.0)
    wall_end = ""
    if wall_start and dur > 0:
        try:
            dt_s = dt.datetime.fromisoformat(wall_start.replace("Z", "+00:00"))
            wall_end = (dt_s + dt.timedelta(seconds=dur)).isoformat()
        except Exception:
            pass

    return {
        "path": str(p),
        "filename": p.name,
        "sha256": compute_sha256(p),
        "size_bytes": p.stat().st_size,
        "format_name": probe.get("format_name") or ("avi" if riff_meta["is_riff"] else p.suffix.lstrip(".")),
        "codec_name": probe.get("codec_name") or "",
        "codec_long_name": probe.get("codec_long_name") or "",
        "duration_seconds": dur,
        "sample_rate": probe.get("sample_rate") or riff_meta.get("sample_rate"),
        "channels_count": channels_count,
        "channels": channels_info,
        "has_video": bool(probe.get("has_video")),
        "video_streams": probe.get("video_streams") or [],
        "location_label": fn_meta.get("location_label") or p.parent.name,
        "date_str": (wall_start[:10] if len(wall_start) >= 10 else fn_meta.get("date_str") or ""),
        "wall_clock_start": wall_start,
        "wall_clock_end": wall_end,
        "tutc_iso": riff_meta.get("tutc_iso") or "",
        "timezone_offset_seconds": riff_meta.get("timezone_offset_seconds"),
        "riff_metadata": riff_meta,
        "filename_metadata": fn_meta,
        "drm": drm,
    }


def _parse_xml_log_notes(path: Path) -> dict[str, Any]:
    """Parse FTR `.trs` / `.xml` clerk log notes into structured metadata, appearances, and markers."""
    tree = ET.parse(str(path))
    root = tree.getroot()
    case_meta: dict[str, Any] = {}
    speakers: list[str] = []
    markers: list[dict[str, Any]] = []

    def _text_of(el: ET.Element, *names: str) -> str:
        for nm in names:
            for child in el.iter():
                tag_low = child.tag.split("}")[-1].lower()
                if tag_low == nm.lower() and child.text and child.text.strip():
                    return child.text.strip()
        for nm in names:
            if el.attrib.get(nm):
                return str(el.attrib[nm]).strip()
        return ""

    # Top-level case metadata
    for key, cands in (
        ("case_number", ("CaseNumber", "CaseNo", "DocketNumber", "CaseId")),
        ("case_name", ("CaseName", "CaseTitle", "Caption", "Title")),
        ("court_name", ("CourtName", "Court")),
        ("department", ("Department", "Courtroom", "Location", "Room")),
        ("judge", ("Judge", "JudicialOfficer", "PresidingJudge")),
        ("date", ("Date", "HearingDate", "SessionDate")),
    ):
        val = _text_of(root, *cands)
        if val:
            case_meta[key] = val

    # Speaker / Participant / Appearance nodes
    for elem in root.iter():
        tag_low = elem.tag.split("}")[-1].lower()
        if tag_low in ("speaker", "participant", "appearance", "party", "channel"):
            name = (elem.attrib.get("name") or elem.attrib.get("Name") or elem.attrib.get("label") or _text_of(elem, "Name", "FullName", "Label")).strip()
            role = (elem.attrib.get("role") or elem.attrib.get("Role") or elem.attrib.get("title") or _text_of(elem, "Role", "Title", "PartyType")).strip()
            if name or role:
                entry = f"{name} ({role})" if (name and role and role.lower() not in name.lower()) else (name or role)
                if entry and entry not in speakers:
                    speakers.append(entry)
        elif tag_low in ("note", "lognote", "event", "marker", "entry", "logentry", "bookmark"):
            ts = (
                elem.attrib.get("time")
                or elem.attrib.get("Time")
                or elem.attrib.get("timestamp")
                or elem.attrib.get("Timestamp")
                or _text_of(elem, "Time", "Timestamp", "Timecode", "WallTime", "StartTime")
            )
            spk = (elem.attrib.get("speaker") or elem.attrib.get("Speaker") or _text_of(elem, "Speaker", "Author", "Party"))
            note_txt = (
                elem.attrib.get("text")
                or elem.attrib.get("Text")
                or _text_of(elem, "Text", "Note", "Description", "Comment", "Body", "Summary")
                or (elem.text or "").strip()
            )
            if note_txt or ts:
                markers.append(
                    {
                        "source_file": path.name,
                        "timestamp_raw": ts,
                        "speaker": spk,
                        "text": " ".join(note_txt.split()),
                    }
                )
    return {"case_metadata": case_meta, "speakers": speakers, "markers": markers}


def _parse_text_log_notes(path: Path) -> dict[str, Any]:
    """Parse plain-text / CSV FTR clerk log sheets (timestamps + speaker/action notes + case headers)."""
    raw = path.read_text(encoding="utf-8", errors="replace")
    case_meta: dict[str, Any] = {}
    speakers: list[str] = []
    markers: list[dict[str, Any]] = []

    if path.suffix.lower() == ".csv":
        try:
            reader = csv.DictReader(io.StringIO(raw))
            for row in reader:
                norm = {str(k).strip().lower(): str(v or "").strip() for k, v in row.items() if k}
                ts = norm.get("time") or norm.get("timestamp") or norm.get("wall_time") or norm.get("elapsed") or ""
                spk = norm.get("speaker") or norm.get("party") or ""
                txt = norm.get("note") or norm.get("notes") or norm.get("description") or norm.get("text") or ""
                if txt or ts:
                    markers.append({"source_file": path.name, "timestamp_raw": ts, "speaker": spk, "text": txt})
                if spk and spk not in speakers:
                    speakers.append(spk)
            return {"case_metadata": case_meta, "speakers": speakers, "markers": markers}
        except Exception:
            pass

    ts_line_re = re.compile(
        r"^(?:\[)?(\d{1,2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:\s*(?:AM|PM))?|\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2})(?:\])?\s*[-:|]?\s*(.+)$",
        re.IGNORECASE,
    )
    kv_re = re.compile(r"^(Case\s*(?:No|Number|#)?|Case\s*Name|Department|Courtroom|Judge|Date)\s*[:\-]\s*(.+)$", re.IGNORECASE)

    for raw_line in raw.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        mkv = kv_re.match(line)
        if mkv:
            k_low = mkv.group(1).lower()
            v = mkv.group(2).strip()
            if "name" in k_low:
                case_meta.setdefault("case_name", v)
            elif "number" in k_low or "no" in k_low or "#" in k_low or k_low.startswith("case"):
                case_meta.setdefault("case_number", v)
            elif "judge" in k_low:
                case_meta.setdefault("judge", v)
            elif "department" in k_low or "courtroom" in k_low:
                case_meta.setdefault("department", v)
            elif "date" in k_low:
                case_meta.setdefault("date", v)
            continue

        mts = ts_line_re.match(line)
        if mts:
            ts_str = mts.group(1).strip()
            body = mts.group(2).strip()
            spk = ""
            if ":" in body and len(body.split(":", 1)[0]) <= 40:
                cand_spk, rest = body.split(":", 1)
                if rest.strip():
                    spk = cand_spk.strip()
                    body = rest.strip()
                    if spk not in speakers and not spk.lower().startswith(("http", "note", "case")):
                        speakers.append(spk)
            markers.append(
                {
                    "source_file": path.name,
                    "timestamp_raw": ts_str,
                    "speaker": spk,
                    "text": body,
                }
            )
    return {"case_metadata": case_meta, "speakers": speakers, "markers": markers}


def parse_ftr_log_notes(paths: list[Path | str], *, hearing_start_iso: str = "", duration_seconds: float = 0.0) -> dict[str, Any]:
    """Parse one or more sidecar `.trs`/`.xml`/`.log`/`.txt`/`.csv` clerk log-note files."""
    from .audio import resolve_time_or_wallclock

    merged_meta: dict[str, Any] = {}
    speakers: list[str] = []
    markers: list[dict[str, Any]] = []
    parsed_files: list[str] = []

    for raw_p in paths:
        p = Path(raw_p).expanduser().resolve()
        if not p.is_file():
            continue
        parsed_files.append(str(p))
        try:
            text_head = p.read_text(encoding="utf-8", errors="replace")[:300].lstrip()
            if p.suffix.lower() in (".trs", ".xml") and text_head.startswith("<"):
                res = _parse_xml_log_notes(p)
            else:
                res = _parse_text_log_notes(p)
        except Exception:
            continue

        for k, v in (res.get("case_metadata") or {}).items():
            if v and k not in merged_meta:
                merged_meta[k] = v
        for spk in res.get("speakers") or []:
            if spk and spk not in speakers:
                speakers.append(spk)
        for mk in res.get("markers") or []:
            item = dict(mk)
            ts_raw = str(item.get("timestamp_raw") or "")
            offset_s = None
            if ts_raw:
                try:
                    offset_s = resolve_time_or_wallclock(
                        ts_raw,
                        hearing_start_iso=hearing_start_iso,
                        duration_seconds=duration_seconds,
                    )
                except Exception:
                    offset_s = None
            item["offset_seconds"] = round(offset_s, 3) if offset_s is not None else None
            markers.append(item)

    markers.sort(key=lambda m: (m["offset_seconds"] is None, m["offset_seconds"] or 0.0, str(m.get("timestamp_raw") or "")))
    return {
        "files": parsed_files,
        "case_metadata": merged_meta,
        "speakers": speakers,
        "markers": markers,
    }


def _segment_sort_key(info: dict[str, Any]) -> tuple[str, str]:
    ws = str(info.get("wall_clock_start") or "")
    fn_hex = str((info.get("filename_metadata") or {}).get("filetime_hex") or "")
    return (ws or "9999", fn_hex or info.get("filename") or "")


def discover_ftr_session(
    source_path: Path | str,
    *,
    log_note_paths: list[Path | str] | None = None,
    measure_channels: bool = True,
    resource_profile: str = "balanced",
) -> dict[str, Any]:
    """Inspect a single `.trm`/audio file OR chronologically stitch a folder of `.trm` courtroom segments."""
    src = Path(source_path).expanduser().resolve()
    if not src.exists():
        raise FileNotFoundError(f"FTR source path not found: {src}")

    if src.is_file():
        files = [src]
        sidecar_dir = src.parent
    else:
        trms = sorted(p for p in src.iterdir() if p.is_file() and p.suffix.lower() in SUPPORTED_FTR_EXTS)
        if not trms:
            trms = sorted(p for p in src.rglob("*") if p.is_file() and p.suffix.lower() in SUPPORTED_FTR_EXTS)
        if not trms:
            # Allow folders of wav/mp3/m4a if explicitly passed
            trms = sorted(p for p in src.iterdir() if p.is_file() and p.suffix.lower() in SUPPORTED_AUDIO_EXTS)
        if not trms:
            raise FileNotFoundError(f"No `.trm` or supported audio recordings found in: {src}")
        files = trms
        sidecar_dir = src

    inspected: list[dict[str, Any]] = []
    for idx, fpath in enumerate(files):
        # Measure channel activity on up to first 2 segments to keep probing fast on large folders
        do_measure = measure_channels and idx < 2
        inspected.append(
            inspect_ftr_file(
                fpath,
                measure_channels=do_measure,
                channel_sample_seconds=35.0,
                resource_profile=resource_profile,
            )
        )

    inspected.sort(key=_segment_sort_key)

    segments: list[dict[str, Any]] = []
    session_breaks: list[dict[str, Any]] = []
    cumulative_elapsed = 0.0
    prev_end_dt: dt.datetime | None = None

    for idx, seg in enumerate(inspected):
        dur = float(seg.get("duration_seconds") or 0.0)
        ws_str = str(seg.get("wall_clock_start") or "")
        we_str = str(seg.get("wall_clock_end") or "")
        gap_seconds = 0.0
        if ws_str:
            try:
                cur_start_dt = dt.datetime.fromisoformat(ws_str.replace("Z", "+00:00"))
                if prev_end_dt is not None:
                    delta_s = (cur_start_dt - prev_end_dt).total_seconds()
                    if delta_s > 2.0:
                        gap_seconds = round(delta_s, 3)
                        session_breaks.append(
                            {
                                "at_elapsed_seconds": round(cumulative_elapsed, 3),
                                "gap_seconds": gap_seconds,
                                "wall_clock_before": prev_end_dt.isoformat(),
                                "wall_clock_after": cur_start_dt.isoformat(),
                                "segment_index": idx,
                            }
                        )
                prev_end_dt = (
                    dt.datetime.fromisoformat(we_str.replace("Z", "+00:00"))
                    if we_str
                    else (cur_start_dt + dt.timedelta(seconds=dur))
                )
            except Exception:
                prev_end_dt = None

        segments.append(
            {
                "segment_index": idx,
                "path": seg["path"],
                "filename": seg["filename"],
                "sha256": seg["sha256"],
                "size_bytes": seg["size_bytes"],
                "duration_seconds": dur,
                "elapsed_start": round(cumulative_elapsed, 3),
                "elapsed_end": round(cumulative_elapsed + dur, 3),
                "wall_clock_start": ws_str,
                "wall_clock_end": we_str,
                "gap_before_seconds": gap_seconds,
                "channels_count": seg["channels_count"],
                "codec_name": seg["codec_name"],
                "drm": seg["drm"],
            }
        )
        cumulative_elapsed += dur

    first = inspected[0]
    last = inspected[-1]
    hearing_start = first.get("wall_clock_start") or ""
    hearing_end = last.get("wall_clock_end") or ""

    # Discover sidecar clerk log notes
    cand_logs: list[Path | str] = list(log_note_paths or [])
    if not cand_logs and sidecar_dir.is_dir():
        for ext_p in sorted(sidecar_dir.iterdir()):
            if ext_p.is_file() and ext_p.suffix.lower() in LOG_NOTE_EXTS:
                # Filter to relevant log notes if probing a single file
                if src.is_file() and len(files) == 1:
                    if ext_p.stem.lower() == src.stem.lower() or ext_p.suffix.lower() in (".trs", ".xml"):
                        cand_logs.append(ext_p)
                else:
                    cand_logs.append(ext_p)

    log_notes = parse_ftr_log_notes(
        cand_logs,
        hearing_start_iso=hearing_start,
        duration_seconds=cumulative_elapsed,
    )

    # Aggregate channel telemetry across measured segments (max RMS/Peak wins!)
    max_ch = max(int(s.get("channels_count") or 1) for s in inspected)
    agg_channels: list[dict[str, Any]] = []
    for ch_idx in range(1, max_ch + 1):
        best_rms: float | None = None
        best_peak: float | None = None
        any_measured = False
        any_active = False
        for seg in inspected:
            for ch in seg.get("channels") or []:
                if int(ch.get("channel_index") or 0) == ch_idx:
                    act_val = ch.get("active")
                    if act_val is not None:
                        any_measured = True
                        if act_val:
                            any_active = True
                    rms = ch.get("rms_db")
                    peak = ch.get("peak_db")
                    if rms is not None and (best_rms is None or rms > best_rms):
                        best_rms = rms
                    if peak is not None and (best_peak is None or peak > best_peak):
                        best_peak = peak
        agg_channels.append(
            {
                "channel_index": ch_idx,
                "label": f"Channel {ch_idx}",
                "role": "",
                "rms_db": best_rms,
                "peak_db": best_peak,
                "active": (any_active if any_measured else True) if measure_channels else True,
                "muted": False,
                "solo": False,
                "gain": 1.0,
            }
        )

    restricted_segs = [s for s in segments if (s.get("drm") or {}).get("restricted")]
    drm_summary = (
        restricted_segs[0]["drm"]
        if restricted_segs
        else {"restricted": False, "kind": "clear", "reason": "", "guidance": ""}
    )

    loc = str(first.get("location_label") or src.name)
    date_str = str(first.get("date_str") or "")
    default_title = f"{loc} — {date_str}" if date_str and date_str not in loc else loc

    return {
        "status": "ok",
        "source_path": str(src),
        "source_type": "ftr_folder" if src.is_dir() else ("trm_file" if src.suffix.lower() in SUPPORTED_FTR_EXTS else "local_audio"),
        "title": default_title,
        "location_label": loc,
        "date_str": date_str,
        "wall_clock_start": hearing_start,
        "wall_clock_end": hearing_end,
        "timezone_offset_seconds": first.get("timezone_offset_seconds"),
        "total_duration_seconds": round(cumulative_elapsed, 3),
        "segment_count": len(segments),
        "segments": segments,
        "session_breaks": session_breaks,
        "channels_count": max_ch,
        "channels": agg_channels,
        "active_channel_indices": [c["channel_index"] for c in agg_channels if c.get("active")],
        "has_video": any(s.get("has_video") for s in inspected),
        "log_notes": log_notes,
        "drm": drm_summary,
    }


def scan_ftr_search_folder(folder_path: Path | str) -> dict[str, Any]:
    """Scan an FTR Search Folder recursively for `.trm` sessions grouped by Date + Location/Label."""
    root = Path(folder_path).expanduser().resolve()
    if not root.is_dir():
        raise FileNotFoundError(f"Search folder not found: {root}")

    trm_files = sorted(p for p in root.rglob("*") if p.is_file() and p.suffix.lower() in SUPPORTED_FTR_EXTS)
    grouped: dict[tuple[str, str, str], list[Path]] = {}
    for p in trm_files:
        fn_meta = parse_ftr_filename(p.name)
        loc = str(fn_meta.get("location_label") or p.parent.name)
        date_s = str(fn_meta.get("date_str") or "undated")
        key = (str(p.parent), loc, date_s)
        grouped.setdefault(key, []).append(p)

    sessions: list[dict[str, Any]] = []
    for (parent_dir, loc, date_s), seg_files in grouped.items():
        seg_files.sort(key=lambda x: parse_ftr_filename(x.name).get("filetime_hex") or x.name)
        sessions.append(
            {
                "folder_path": parent_dir,
                "location_label": loc,
                "date_str": date_s,
                "segment_count": len(seg_files),
                "total_size_bytes": sum(f.stat().st_size for f in seg_files),
                "first_file": seg_files[0].name,
                "last_file": seg_files[-1].name,
                "files": [str(f) for f in seg_files],
            }
        )
    sessions.sort(key=lambda s: (s["date_str"], s["location_label"]), reverse=True)
    return {
        "search_folder": str(root),
        "session_count": len(sessions),
        "total_trm_files": len(trm_files),
        "sessions": sessions,
    }


_SCAN_SKIP_DIRS = frozenset(
    {
        "windows", "program files", "program files (x86)", "programdata", "$recycle.bin",
        "system volume information", "recovery", "perflogs", "msocache",
        "node_modules", ".git", ".hg", ".svn", ".venv", "venv", "__pycache__",
        ".cache", ".npm", ".cargo", ".rustup", ".conda", "miniconda3", "anaconda3",
        "appdata", "library", "applications", "system", "usr", "var", "proc", "sys", "dev",
        "roshimodels", "site-packages",
    }
)

_CASE_NUM_RE = re.compile(r"(?<![A-Za-z0-9])(\d{2,4}[A-Z]{1,4}\d{4,8})(?![A-Za-z0-9])", re.I)


def default_scan_roots(extra_folders: list[str] | None = None) -> list[dict[str, Any]]:
    """Return cross-platform suggested folders & external drives to scan for FTR recordings."""
    import os
    import string
    import sys

    roots: list[dict[str, Any]] = []
    seen: set[str] = set()

    def _add(path_obj: Path, label: str, kind: str, *, default_checked: bool = True) -> None:
        try:
            res = path_obj.expanduser().resolve()
            if not res.is_dir():
                return
            key = str(res).lower() if sys.platform == "win32" else str(res)
            if key in seen:
                return
            seen.add(key)
            roots.append({"path": str(res), "label": label, "kind": kind, "default_checked": default_checked})
        except OSError:
            return

    for ef in extra_folders or []:
        if ef:
            p = Path(ef)
            _add(p, f"Search Folder: {p.name or str(p)}", "search_folder", default_checked=True)

    home = Path.home()
    for name in ("Desktop", "Documents", "Downloads", "OneDrive", "Dropbox", "Google Drive"):
        _add(home / name, name, "user_folder", default_checked=(name in ("Desktop", "Documents", "Downloads")))

    if sys.platform == "win32":
        for letter in string.ascii_uppercase:
            if letter in ("A", "B", "C"):
                continue
            drv = Path(f"{letter}:\\")
            if drv.exists():
                _add(drv, f"Drive {letter}:\\", "drive", default_checked=True)
    elif sys.platform == "darwin":
        vols = Path("/Volumes")
        if vols.is_dir():
            for child in sorted(vols.iterdir()):
                if child.name.lower() not in ("macintosh hd", "preboot", "vm"):
                    _add(child, f"Volume: {child.name}", "drive", default_checked=True)
    else:
        for base in (Path("/media"), Path("/mnt"), Path("/run/media")):
            if base.is_dir():
                for child in sorted(base.iterdir()):
                    if child.is_dir():
                        _add(child, f"Mount: {child.name}", "drive", default_checked=True)

    return roots


def _zip_contains_trm(zip_path: Path) -> list[str]:
    """Inspect a .zip central directory in <1ms without extracting and return any contained .trm filenames."""
    import zipfile

    try:
        if zip_path.stat().st_size > 8 * 1024 * 1024 * 1024:
            return []
        with zipfile.ZipFile(zip_path, "r") as zf:
            return [nm for nm in zf.namelist() if Path(nm).suffix.lower() in SUPPORTED_FTR_EXTS]
    except Exception:
        return []


def _extract_case_hint_from_path(p: Path) -> str:
    m = _CASE_NUM_RE.search(str(p))
    return m.group(1).upper() if m else ""


_FTR_AUDIO_NAME_RE = re.compile(r"(?:^|[^a-z0-9])(ftr|for[\s_-]*the[\s_-]*record)(?:[^a-z0-9]|$)", re.I)
_FTR_AUDIO_EXTS = frozenset({".wav", ".mp3", ".m4a", ".wma", ".flac", ".ogg"})


def scan_for_ftr_recordings(
    roots: list[str | Path],
    *,
    query: str = "",
    max_depth: int = 8,
    max_dirs: int = 60000,
    include_zips: bool = True,
    include_ftr_audio: bool = True,
    existing_source_paths: set[str] | None = None,
    progress_cb: Any | None = None,
    cancel_event: Any | None = None,
) -> dict[str, Any]:
    """Recursively scan folders/drives for FTR `.trm` sessions and `.zip` archives containing `.trm` files.

    Uses fast breadth-first `os.scandir` with OS/cache directory exclusions so all selected roots are
    searched evenly at shallow depths first, grouping chained `.trm` segments into hearing sessions.
    """
    from collections import deque
    import os
    import sys
    import time as _time

    t0 = _time.monotonic()
    q_low = " ".join(str(query or "").strip().lower().split())
    existing_norm = {
        (str(Path(ep).expanduser().resolve()).lower() if sys.platform == "win32" else str(Path(ep).expanduser().resolve()))
        for ep in (existing_source_paths or set())
        if ep
    }

    # Skip our own vault directory so internal copies aren't reported as external FTR sources
    skip_abs: set[str] = set()
    try:
        from .config import get_vault_dir

        vdir = str(get_vault_dir().resolve())
        skip_abs.add(vdir.lower() if sys.platform == "win32" else vdir)
    except Exception:
        pass

    trm_by_group: dict[tuple[str, str], list[tuple[Path, str]]] = {}
    sidecars_by_dir: dict[str, list[Path]] = {}
    zip_hits: list[dict[str, Any]] = []
    audio_hits: list[dict[str, Any]] = []
    dirs_scanned = 0
    files_checked = 0
    cancelled = False
    truncated = False

    stack: deque[tuple[Path, int]] = deque()
    seen_roots: set[str] = set()
    for r in roots:
        if not r:
            continue
        try:
            rp = Path(r).expanduser().resolve()
            if not rp.exists():
                continue
            rkey = str(rp).lower() if sys.platform == "win32" else str(rp)
            if rkey in seen_roots:
                continue
            seen_roots.add(rkey)
            if rp.is_file():
                if rp.suffix.lower() in SUPPORTED_FTR_EXTS:
                    fn = parse_ftr_filename(rp.name)
                    loc = str(fn.get("location_label") or "")
                    if not loc or loc == rp.stem:
                        loc = rp.parent.name
                    trm_by_group.setdefault((str(rp.parent), str(fn.get("date_str") or "")), []).append((rp, loc))
                elif include_zips and rp.suffix.lower() == ".zip":
                    trms = _zip_contains_trm(rp)
                    if trms:
                        zip_hits.append({"path": str(rp), "trm_entries": trms, "size_bytes": rp.stat().st_size})
            elif rp.is_dir():
                stack.append((rp, 0))
        except OSError:
            continue

    last_cb = 0.0
    while stack:
        if cancel_event is not None and cancel_event.is_set():
            cancelled = True
            break
        if dirs_scanned >= max_dirs:
            truncated = True
            break
        cur_dir, depth = stack.popleft()
        cur_key = str(cur_dir).lower() if sys.platform == "win32" else str(cur_dir)
        if cur_key in skip_abs:
            continue
        dirs_scanned += 1
        try:
            with os.scandir(cur_dir) as it:
                entries = list(it)
        except (PermissionError, OSError):
            continue

        for entry in entries:
            if cancel_event is not None and cancel_event.is_set():
                cancelled = True
                break
            name = entry.name
            try:
                if entry.is_dir(follow_symlinks=False):
                    if depth < max_depth and name.lower() not in _SCAN_SKIP_DIRS and not name.startswith("."):
                        stack.append((Path(entry.path), depth + 1))
                elif entry.is_file(follow_symlinks=False):
                    files_checked += 1
                    low_name = name.lower()
                    ext = Path(low_name).suffix
                    if ext in SUPPORTED_FTR_EXTS:
                        fp = Path(entry.path)
                        fn = parse_ftr_filename(name)
                        dstr = str(fn.get("date_str") or "")
                        loc = str(fn.get("location_label") or "")
                        if not loc or loc == fp.stem:
                            loc = cur_dir.name
                        trm_by_group.setdefault((str(cur_dir), dstr), []).append((fp, loc))
                    elif ext in LOG_NOTE_EXTS:
                        sidecars_by_dir.setdefault(str(cur_dir), []).append(Path(entry.path))
                    elif include_zips and ext == ".zip":
                        fp = Path(entry.path)
                        trms = _zip_contains_trm(fp)
                        if trms:
                            zip_hits.append({"path": str(fp), "trm_entries": trms, "size_bytes": entry.stat(follow_symlinks=False).st_size})
                    elif include_ftr_audio and ext in _FTR_AUDIO_EXTS and _FTR_AUDIO_NAME_RE.search(name):
                        st_size = entry.stat(follow_symlinks=False).st_size
                        if st_size >= 1_000_000:
                            audio_hits.append({"path": Path(entry.path), "size_bytes": st_size})
            except OSError:
                continue

        now = _time.monotonic()
        if progress_cb and (now - last_cb >= 0.35):
            last_cb = now
            try:
                progress_cb(
                    {
                        "dirs_scanned": dirs_scanned,
                        "files_checked": files_checked,
                        "sessions_found": len(trm_by_group) + len(zip_hits),
                        "current_dir": str(cur_dir),
                    }
                )
            except Exception:
                pass

    sessions: list[dict[str, Any]] = []
    for (parent_dir, date_s), seg_entries in trm_by_group.items():
        seg_entries.sort(key=lambda pair: parse_ftr_filename(pair[0].name).get("filetime_hex") or pair[0].name)
        seg_files = [pair[0] for pair in seg_entries]
        loc = next((pair[1] for pair in seg_entries if pair[1]), Path(parent_dir).name)
        first_file = seg_files[0]
        # Fast <1ms RIFF header peek on first segment for accurate courtroom date/clock
        eff_date = date_s
        wall_start = ""
        try:
            riff = parse_ftr_riff_metadata(first_file)
            if riff.get("tloc_iso"):
                wall_start = str(riff["tloc_iso"])
                if not eff_date and len(wall_start) >= 10:
                    eff_date = wall_start[:10]
        except Exception:
            pass

        pdir_path = Path(parent_dir)
        case_hint = _extract_case_hint_from_path(pdir_path) or _extract_case_hint_from_path(first_file)
        sidecars = sidecars_by_dir.get(parent_dir) or []
        norm_parent = parent_dir.lower() if sys.platform == "win32" else parent_dir
        norm_first = str(first_file).lower() if sys.platform == "win32" else str(first_file)
        already = (norm_parent in existing_norm) or (norm_first in existing_norm)
        total_bytes = 0
        for sf in seg_files:
            try:
                total_bytes += sf.stat().st_size
            except OSError:
                pass

        # Decide import target: if directory has multiple groups/dates, pass first file or folder
        same_dir_groups = sum(1 for k in trm_by_group if k[0] == parent_dir)
        import_path = parent_dir if (same_dir_groups == 1 and len(seg_files) > 1) else (parent_dir if same_dir_groups == 1 else str(first_file))

        title = f"{loc} — {eff_date}" if eff_date and eff_date not in loc else loc
        item = {
            "kind": "ftr_session",
            "title": title,
            "import_path": import_path,
            "folder_path": parent_dir,
            "location_label": loc,
            "date_str": eff_date,
            "wall_clock_start": wall_start,
            "case_hint": case_hint,
            "segment_count": len(seg_files),
            "total_size_bytes": total_bytes,
            "size_mb": round(total_bytes / (1024 * 1024), 2),
            "has_log_notes": bool(sidecars),
            "log_note_files": [str(s) for s in sidecars[:5]],
            "first_file": first_file.name,
            "last_file": seg_files[-1].name,
            "files": [str(f) for f in seg_files],
            "already_in_vault": already,
        }
        if q_low:
            haystack = " ".join(
                [parent_dir, loc, eff_date, case_hint, first_file.name, " ".join(s.name for s in sidecars)]
            ).lower()
            if not all(tok in haystack for tok in q_low.split()):
                continue
        sessions.append(item)

    for zh in zip_hits:
        zp = Path(zh["path"])
        case_hint = _extract_case_hint_from_path(zp)
        trms = zh["trm_entries"]
        item = {
            "kind": "ftr_zip",
            "title": f"{zp.stem} (ZIP · {len(trms)} .trm)",
            "import_path": str(zp),
            "folder_path": str(zp.parent),
            "location_label": zp.parent.name,
            "date_str": "",
            "wall_clock_start": "",
            "case_hint": case_hint,
            "segment_count": len(trms),
            "total_size_bytes": int(zh["size_bytes"]),
            "size_mb": round(int(zh["size_bytes"]) / (1024 * 1024), 2),
            "has_log_notes": False,
            "log_note_files": [],
            "first_file": trms[0],
            "last_file": trms[-1],
            "files": trms[:30],
            "already_in_vault": False,
        }
        if q_low:
            haystack = " ".join([str(zp), case_hint, " ".join(trms[:10])]).lower()
            if not all(tok in haystack for tok in q_low.split()):
                continue
        sessions.append(item)

    # Deduplicate same-stem converted FTR audio captures (prefer lossless .wav/.flac over .mp3/.m4a)
    ext_rank = {".wav": 0, ".flac": 1, ".m4a": 2, ".wma": 3, ".mp3": 4, ".ogg": 5}
    best_audio_by_stem: dict[tuple[str, str], dict[str, Any]] = {}
    for ah in audio_hits:
        ap: Path = ah["path"]
        skey = (str(ap.parent).lower() if sys.platform == "win32" else str(ap.parent), ap.stem.lower())
        prev = best_audio_by_stem.get(skey)
        if prev is None or ext_rank.get(ap.suffix.lower(), 9) < ext_rank.get(prev["path"].suffix.lower(), 9):
            best_audio_by_stem[skey] = ah

    for ah in best_audio_by_stem.values():
        ap = ah["path"]
        case_hint = _extract_case_hint_from_path(ap)
        fn_meta = parse_ftr_filename(ap.name)
        d_m = re.search(r"(20\d{2}-\d{2}-\d{2})", ap.name)
        eff_date = str(fn_meta.get("date_str") or (d_m.group(1) if d_m else ""))
        norm_ap = str(ap).lower() if sys.platform == "win32" else str(ap)
        already = norm_ap in existing_norm
        item = {
            "kind": "ftr_audio",
            "title": f"{ap.stem.replace('_', ' ')} ({ap.suffix.lstrip('.').upper()} FTR capture)",
            "import_path": str(ap),
            "folder_path": str(ap.parent),
            "location_label": ap.parent.name,
            "date_str": eff_date,
            "wall_clock_start": "",
            "case_hint": case_hint,
            "segment_count": 1,
            "total_size_bytes": int(ah["size_bytes"]),
            "size_mb": round(int(ah["size_bytes"]) / (1024 * 1024), 2),
            "has_log_notes": False,
            "log_note_files": [],
            "first_file": ap.name,
            "last_file": ap.name,
            "files": [str(ap)],
            "already_in_vault": already,
        }
        if q_low:
            haystack = " ".join([str(ap), case_hint, eff_date]).lower()
            if not all(tok in haystack for tok in q_low.split()):
                continue
        sessions.append(item)

    sessions.sort(key=lambda s: (not s["already_in_vault"], s["date_str"] or "", s["segment_count"]), reverse=True)
    return {
        "status": "cancelled" if cancelled else "ok",
        "roots_scanned": [str(Path(r).expanduser()) for r in roots if r],
        "query": query,
        "dirs_scanned": dirs_scanned,
        "files_checked": files_checked,
        "truncated": truncated,
        "elapsed_seconds": round(_time.monotonic() - t0, 2),
        "session_count": len(sessions),
        "new_count": sum(1 for s in sessions if not s["already_in_vault"]),
        "total_trm_files": sum(int(s["segment_count"]) for s in sessions),
        "sessions": sessions,
    }
