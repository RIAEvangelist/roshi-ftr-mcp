"""Bridge between Roshi's FTR Vault and Roshi's Transcription MCP (Nemotron-3 + Parakeet/Whisper).

Supports:
  - Honest detection of `roshi-transcription-mcp` (returning actionable install commands when absent).
  - Both full-mix transcription (`mix`) and isolated per-channel courtroom transcription (`per_channel`)
    with chronological turn interleaving for multi-channel `.trm` crosstalk separation.
  - Passing FTR channel labels, case metadata, and clerk log-note speaker hints into the diarization roster.
  - Importing external `.json`, `.srt`, `.vtt`, `.txt`, or existing `roshi-transcription-mcp` job dirs.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from .audio import format_duration_hms, parse_elapsed_seconds
from .config import load_shared_speaker_rosters
from .policy import PrivacyPolicy
from .resources import apply_subprocess_limits, check_ram_headroom_and_pace, compute_resource_budget
from .vault import HearingsVault

TRANSCRIPTION_MCP_REPO_URL = "https://github.com/RIAEvangelist/roshi-transcription-mcp.git"
DEFAULT_TRANSCRIPTION_PLUGIN_DIR = Path.home() / ".gemini" / "config" / "plugins" / "roshi-transcription-mcp"
DEFAULT_TRANSCRIPTION_CACHE_VENV = Path.home() / ".cache" / "roshi-transcription-mcp" / "venv"


def detect_transcription_mcp() -> dict[str, Any]:
    """Check whether `roshi-transcription-mcp` is installed and locate its python + source."""
    env_home = os.environ.get("ROSHI_TRANSCRIPTION_MCP_DIR") or os.environ.get("ROSHI_TRANSCRIPTION_PLUGIN_DIR")
    candidates: list[Path] = []
    if env_home:
        candidates.append(Path(env_home).expanduser())
    candidates.extend(
        [
            DEFAULT_TRANSCRIPTION_PLUGIN_DIR,
            Path.home() / "roshi-transcription-mcp",
            Path(__file__).resolve().parent.parent.parent / "roshi-transcription-mcp",
        ]
    )

    plugin_dir: Path | None = None
    for cand in candidates:
        if (cand / "diarization_mcp" / "cli.py").exists():
            plugin_dir = cand.resolve()
            break

    py_exe: Path | None = None
    for vroot in (
        DEFAULT_TRANSCRIPTION_CACHE_VENV,
        Path(os.environ.get("LOCALAPPDATA", "")) / "roshi-transcription-mcp" / "venv" if os.environ.get("LOCALAPPDATA") else None,
        (plugin_dir / ".venv") if plugin_dir else None,
    ):
        if vroot is None or not vroot.exists():
            continue
        p = (vroot / "Scripts" / "python.exe") if sys.platform == "win32" else (vroot / "bin" / "python")
        if p.exists():
            py_exe = p
            break

    cli_bin = shutil.which("roshi-diarize")
    available = bool(plugin_dir and (py_exe or cli_bin))
    return {
        "installed": plugin_dir is not None,
        "ready": available,
        "plugin_dir": str(plugin_dir) if plugin_dir else None,
        "python_executable": str(py_exe) if py_exe else None,
        "cli_executable": cli_bin,
        "repo_url": TRANSCRIPTION_MCP_REPO_URL,
    }


def transcription_mcp_install_guidance(audio_hint: str = "") -> dict[str, Any]:
    """Structured setup message returned whenever transcription is invoked without Transcription MCP."""
    return {
        "status": "transcription_mcp_not_installed",
        "installed": False,
        "standalone_available": True,
        "requires_transcription_mcp": False,
        "repo_url": TRANSCRIPTION_MCP_REPO_URL,
        "required_mcp": "roshi-transcription-mcp",
        "optional_sku": "standalone-roshi-transcription-mcp",
        "optional_bundle_sku": "bundle-csr-ftr-transcription",
        "message": (
            "Optional Roshi's Transcription MCP (`roshi-transcription-mcp`) is not installed yet. "
            "All FTR (.trm) Player Studio, stem splitting, format conversion, wall-clock slicing, "
            "clerk log-note parsing, and external transcript import tools remain 100% functional standalone. "
            f"Install `roshi-transcription-mcp` from {TRANSCRIPTION_MCP_REPO_URL} only if you also want "
            "local GPU NVIDIA Nemotron-3 speaker diarization, Parakeet/Whisper ASR, and CSR-ready court PDF/DOCX exports."
        ),
        "install_commands": {
            "windows_powershell": [
                f"git clone {TRANSCRIPTION_MCP_REPO_URL} \"$env:USERPROFILE\\roshi-transcription-mcp\"",
                "cd \"$env:USERPROFILE\\roshi-transcription-mcp\"",
                ".\\setup.ps1 -InstallPlugin",
            ],
            "macos_linux": [
                f"git clone {TRANSCRIPTION_MCP_REPO_URL} ~/roshi-transcription-mcp",
                "cd ~/roshi-transcription-mcp",
                "./setup.sh --install-plugin",
            ],
        },
        "agent_instruction": (
            f"Ask Roshi if they would like you to install `roshi-transcription-mcp` from "
            f"{TRANSCRIPTION_MCP_REPO_URL} right now so this FTR hearing can be transcribed."
            + (f" Target audio: {audio_hint}" if audio_hint else "")
        ),
    }


def _format_ts_ms(ms: int) -> str:
    ms = max(0, int(ms))
    s, rem = divmod(ms, 1000)
    h, s = divmod(s, 3600)
    m, s = divmod(s, 60)
    return f"{h:02d}:{m:02d}:{s:02d}.{rem:03d}"


def load_transcription_job_as_vault_transcript(job_dir: Path) -> tuple[dict[str, Any] | None, dict[str, str]]:
    """Parse a `roshi-transcription-mcp` job directory into vault transcript JSON + speakers map."""
    turns_path = job_dir / "turns.json"
    if not turns_path.is_file():
        return None, {}

    raw_turns = json.loads(turns_path.read_text(encoding="utf-8"))
    if not isinstance(raw_turns, list):
        return None, {}

    speaker_map_raw: dict[str, Any] = {}
    smap_path = job_dir / "speaker_map.json"
    if smap_path.is_file():
        try:
            loaded = json.loads(smap_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                speaker_map_raw = loaded
        except Exception:
            pass

    speaker_ids: dict[str, int] = {}
    speakers_by_id: dict[str, str] = {}
    turns: list[dict[str, Any]] = []
    plain_lines: list[str] = []
    total_words = 0

    for idx, t in enumerate(raw_turns):
        if not isinstance(t, dict):
            continue
        text = str(t.get("text") or "").strip()
        if not text:
            continue
        cluster_id = str(t.get("cluster_id") or t.get("speaker") or "Speaker 1")
        sinfo = speaker_map_raw.get(cluster_id) if isinstance(speaker_map_raw.get(cluster_id), dict) else {}
        label = str(t.get("speaker_override") or t.get("speaker_label") or t.get("speaker") or "").strip()
        if not label and sinfo:
            label = str(
                sinfo.get("court_label")
                or sinfo.get("name")
                or sinfo.get("display_name")
                or sinfo.get("title")
                or sinfo.get("role")
                or ""
            ).strip()
        if not label:
            label = cluster_id

        if cluster_id not in speaker_ids:
            speaker_ids[cluster_id] = len(speaker_ids) + 1
            speakers_by_id[str(speaker_ids[cluster_id])] = label
        sid = speaker_ids[cluster_id]

        start_ms = int(round(float(t.get("start") or 0.0) * 1000))
        end_ms = int(round(float(t.get("end") or t.get("start") or 0.0) * 1000))
        mixed_warn = bool(t.get("mixed_cluster_warning", False) or sinfo.get("mixed_cluster_warning", False))
        turns.append(
            {
                "turn_index": len(turns),
                "turn_id": str(t.get("turn_id") or f"T{len(turns) + 1:04d}"),
                "speaker_id": sid,
                "speaker": label,
                "cluster_id": cluster_id,
                "speaker_source": str(sinfo.get("source") or ""),
                "speaker_confidence": str(sinfo.get("confidence") or ""),
                "channel_index": t.get("channel_index"),
                "channel_label": str(t.get("channel_label") or ""),
                "mixed_cluster_warning": mixed_warn,
                "uncertain": bool(t.get("uncertain", False)),
                "overlap_detected": bool(t.get("overlap_detected", False)),
                "alternatives": list(t.get("alternatives") or []),
                "uncertainty_notes": list(t.get("uncertainty_notes") or []),
                "start_ms": start_ms,
                "end_ms": end_ms,
                "start_display": _format_ts_ms(start_ms),
                "end_display": _format_ts_ms(end_ms),
                "text": text,
                "raw_text": str(t.get("raw_text") or text),
                "word_count": len(text.split()),
                "correction_history": list(t.get("correction_history") or []),
            }
        )
        total_words += len(text.split())
        plain_lines.append(f"[{_format_ts_ms(start_ms)}] {label}: {text}")

    words_out: list[dict[str, Any]] = []
    for words_path in (job_dir / "words.json", job_dir / "raw" / "aligned_words.json"):
        if not words_path.is_file():
            continue
        try:
            loaded_w = json.loads(words_path.read_text(encoding="utf-8"))
            raw_words = loaded_w.get("words") if isinstance(loaded_w, dict) else loaded_w
            if isinstance(raw_words, list):
                for w in raw_words:
                    if isinstance(w, dict) and str(w.get("word") or "").strip():
                        s_ms = int(round(float(w.get("start") or 0.0) * 1000))
                        e_ms = int(round(float(w.get("end") or w.get("start") or 0.0) * 1000))
                        words_out.append({"word": str(w["word"]).strip(), "start_ms": s_ms, "end_ms": e_ms})
                if words_out:
                    break
        except Exception:
            pass

    meta_engine = "Roshi Transcription MCP (Nemotron-3-Diarization + ASR)"
    transcript_obj = {
        "source_engine": meta_engine,
        "languages": ["en-US"],
        "word_count": total_words,
        "turn_count": len(turns),
        "speakers": speakers_by_id,
        "turns": turns,
        "words": words_out,
        "text": "\n".join(plain_lines),
        "plain_text": " ".join(t["text"] for t in turns),
    }
    return transcript_obj, speakers_by_id


def _build_combined_roster(
    pub_hearing: dict[str, Any],
    explicit_roster: list[str] | None = None,
) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()

    def _add(val: str) -> None:
        clean = " ".join(str(val or "").split()).strip()
        low = clean.lower()
        if clean and len(clean) >= 2 and low not in seen:
            seen.add(low)
            out.append(clean)

    for item in explicit_roster or []:
        _add(item)
    if pub_hearing.get("judge"):
        _add(f"Judge {pub_hearing['judge']}" if not str(pub_hearing["judge"]).lower().startswith("judge") else str(pub_hearing["judge"]))
    for ch in pub_hearing.get("channels") or []:
        lbl = str(ch.get("label") or "").strip()
        if lbl and not re.match(r"^channel\s*\d+$", lbl, re.I):
            _add(lbl)
    for app in (pub_hearing.get("log_notes") or {}).get("appearances") or []:
        _add(str(app))
    for shared in load_shared_speaker_rosters():
        _add(shared)
    return out[:24]


def _get_active_channel_files(pub: dict[str, Any]) -> list[dict[str, Any]]:
    stems_map = pub.get("channel_stems") or {}
    ch_meta_by_idx = {
        int(c.get("channel_index") or c.get("index") or 0): c for c in (pub.get("channels") or []) if isinstance(c, dict)
    }
    out: list[dict[str, Any]] = []
    for k, entry in sorted(stems_map.items(), key=lambda kv: int(kv[0]) if str(kv[0]).isdigit() else 999):
        path_str = entry.get("path") if isinstance(entry, dict) else entry
        if not path_str or not Path(str(path_str)).is_file():
            continue
        idx = int(k) if str(k).isdigit() else 0
        cmeta = ch_meta_by_idx.get(idx, {})
        if cmeta.get("active", cmeta.get("is_active", True)):
            out.append(
                {
                    "channel_index": idx,
                    "label": str(cmeta.get("label") or f"Channel {idx}"),
                    "path": str(path_str),
                    "is_active": True,
                }
            )
    return out


_VALID_PRECISIONS = {"auto", "f32", "bf16", "f16", "q8_0", "q6_k", "q4_k"}
_VALID_LABEL_STYLES = {"court_standard", "title_and_name", "name_only", "title_only"}


def _normalize_precision(precision: str | None) -> str:
    p = str(precision or "auto").strip().lower()
    aliases = {"int8": "q8_0", "q8": "q8_0", "fp16": "f16", "fp32": "f32"}
    p = aliases.get(p, p)
    return p if p in _VALID_PRECISIONS else "auto"


def _normalize_label_style(style: str | None) -> str:
    s = str(style or "title_and_name").strip().lower()
    aliases = {"name_and_title": "title_and_name", "court": "court_standard"}
    s = aliases.get(s, s)
    return s if s in _VALID_LABEL_STYLES else "title_and_name"


def _parse_cli_json_stdout(stdout: str) -> dict[str, Any]:
    raw = str(stdout or "").strip()
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, dict):
            return parsed
    except Exception:
        pass
    start = raw.find("{")
    end = raw.rfind("}")
    if start != -1 and end > start:
        try:
            parsed = json.loads(raw[start : end + 1])
            if isinstance(parsed, dict):
                return parsed
        except Exception:
            pass
    return {}


def _select_speech_channel_files(pub: dict[str, Any]) -> list[dict[str, Any]]:
    """Select all non-silent FTR mic stems (keeping quiet/sporadic mics like remote DCSS/Petitioner mics!)."""
    active_ch = _get_active_channel_files(pub)
    if not active_ch:
        return []
    meta_by_idx = {
        int(c.get("channel_index") or c.get("index") or 0): c
        for c in (pub.get("channels") or [])
        if isinstance(c, dict)
    }
    speech_ch: list[dict[str, Any]] = []
    for cf in active_ch:
        cm = meta_by_idx.get(int(cf["channel_index"]), {})
        rms = cm.get("rms_db")
        peak = cm.get("peak_db")
        # Only exclude dead-silent/unplugged channels (<-75 dB RMS AND <-55 dB peak);
        # sporadic speakers (e.g. remote Petitioner) have low 45s-average RMS but real speech peaks!
        if rms is not None and float(rms) < -75.0 and (peak is None or float(peak) < -55.0):
            continue
        speech_ch.append({**cf, "rms_db": rms, "peak_db": peak})
    return speech_ch or active_ch


def _build_conditioned_asr_mix(
    pub: dict[str, Any],
    out_wav: Path,
    resource_profile: str = "balanced",
) -> Path | None:
    """Build a per-channel speech-normalized 16 kHz mono WAV so quiet/remote mics are lifted cleanly (never gated out!)."""
    speech_ch = _select_speech_channel_files(pub)
    if len(speech_ch) < 2:
        return None
    from .audio import find_ffmpeg

    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        return None
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    budget = compute_resource_budget(resource_profile)
    env, popen_kwargs = apply_subprocess_limits(os.environ.copy(), budget)

    cmd = [ffmpeg, "-hide_banner", "-y", "-threads", str(budget.ffmpeg_threads)]
    filter_parts: list[str] = []
    mix_inputs: list[str] = []
    for idx, cf in enumerate(speech_ch):
        cmd.extend(["-i", str(cf["path"])])
        # Highpass rumble, lowpass hiss, and gently lift quiet/remote mics via dynaudnorm WITHOUT harsh gating
        filter_parts.append(
            f"[{idx}:a]aformat=channel_layouts=mono,"
            "highpass=f=80,lowpass=f=7800,"
            f"dynaudnorm=f=200:g=15:p=0.92:m=25[c{idx}]"
        )
        mix_inputs.append(f"[c{idx}]")
    filter_parts.append(
        f"{''.join(mix_inputs)}amix=inputs={len(speech_ch)}:duration=longest:normalize=1,"
        "alimiter=limit=0.95[out]"
    )
    cmd.extend(
        [
            "-filter_complex",
            ";".join(filter_parts),
            "-map",
            "[out]",
            "-ac",
            "1",
            "-ar",
            "16000",
            "-c:a",
            "pcm_s16le",
            str(out_wav),
        ]
    )
    try:
        proc = subprocess.run(cmd, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300, **popen_kwargs)
        if proc.returncode == 0 and out_wav.is_file() and out_wav.stat().st_size > 4096:
            return out_wav
    except Exception:
        pass
    return None


def _tag_dominant_ftr_channels(
    turns: list[dict[str, Any]],
    pub: dict[str, Any],
    resource_profile: str = "balanced",
) -> None:
    """Measure per-channel RMS energy per turn in one fast 4 kHz PCM pass and tag each turn's physical FTR mic."""
    import array
    import math

    speech_ch = _select_speech_channel_files(pub)
    if len(speech_ch) < 2 or not turns:
        return
    from .audio import find_ffmpeg

    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        return

    sr = 4000
    budget = compute_resource_budget(resource_profile)
    env, popen_kwargs = apply_subprocess_limits(os.environ.copy(), budget)
    pcm_by_ch: dict[int, tuple[str, array.array]] = {}
    for cf in speech_ch:
        ch_idx = int(cf["channel_index"])
        cmd = [
            ffmpeg, "-hide_banner", "-v", "error", "-threads", str(budget.ffmpeg_threads),
            "-i", str(cf["path"]), "-ac", "1", "-ar", str(sr), "-f", "s16le", "-",
        ]
        try:
            proc = subprocess.run(cmd, env=env, capture_output=True, timeout=120, **popen_kwargs)
            if proc.returncode == 0 and proc.stdout:
                samples = array.array("h")
                samples.frombytes(proc.stdout[: len(proc.stdout) - (len(proc.stdout) % 2)])
                if samples:
                    pcm_by_ch[ch_idx] = (str(cf.get("label") or f"Channel {ch_idx}"), samples)
        except Exception:
            continue

    if len(pcm_by_ch) < 2:
        return

    for t in turns:
        s_ms = max(0, int(t.get("start_ms") or 0))
        e_ms = max(s_ms + 250, int(t.get("end_ms") or s_ms + 500))
        i0 = int((s_ms / 1000.0) * sr)
        i1 = max(i0 + 40, int((e_ms / 1000.0) * sr))
        energies: list[tuple[float, int, str]] = []
        for ch_idx, (lbl, samples) in pcm_by_ch.items():
            if i0 >= len(samples):
                continue
            seg = samples[i0 : min(len(samples), i1)]
            if not seg:
                continue
            # Sample stride 2 for speed (2000 samples/sec is plenty for RMS)
            sq = 0.0
            n_samp = 0
            for v in seg[::2]:
                sq += v * v
                n_samp += 1
            if n_samp <= 0:
                continue
            rms = math.sqrt(sq / n_samp) / 32768.0
            db = 20.0 * math.log10(max(rms, 1e-6))
            energies.append((db, ch_idx, lbl))
        if not energies:
            continue
        energies.sort(reverse=True)
        best_db, best_ch, best_lbl = energies[0]
        second_db = energies[1][0] if len(energies) > 1 else -96.0
        margin = round(best_db - second_db, 1)
        if best_db > -58.0:
            t["channel_index"] = best_ch
            t["channel_label"] = best_lbl
            t["channel_margin_db"] = margin


_HONORIFIC_TAIL_RE = re.compile(r"\b(?:Mr|Mrs|Ms|Miss|Dr|Hon|Judge|Officer|Sgt|Det|Prof)\.?$", re.I)


def _stitch_shattered_turns(turns: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Repair mid-sentence 1-5 word diarization fragment splits (e.g. 'Good' | 'morning...' | 'Miller...')."""
    if len(turns) < 2:
        return turns
    work = [dict(t) for t in turns]

    def _merge(a: dict[str, Any], b: dict[str, Any], *, keep_speaker_from: str = "a") -> dict[str, Any]:
        # Track cumulative word votes per speaker across multi-step merges so A-B-A sandwiches keep A
        votes: dict[str, tuple[int, dict[str, Any]]] = {}
        for item in (a, b):
            for k, (wcnt, meta) in (item.get("_merge_votes") or {}).items():
                prev_w, prev_m = votes.get(k, (0, meta))
                votes[k] = (prev_w + wcnt, prev_m)
            if not item.get("_merge_votes"):
                cid = str(item.get("cluster_id") or item.get("speaker") or "")
                wcnt = max(1, len(str(item.get("text") or "").split()))
                if cid.upper() != "UNASSIGNED":
                    prev_w, prev_m = votes.get(cid, (0, item))
                    votes[cid] = (prev_w + wcnt, prev_m)

        winner_meta = a if keep_speaker_from == "a" else b
        if votes:
            # Prefer highest cumulative word count; tie-break by keep_speaker_from
            pref_cid = str(winner_meta.get("cluster_id") or winner_meta.get("speaker") or "")
            best_cid = max(votes.keys(), key=lambda c: (votes[c][0], 1 if c == pref_cid else 0))
            winner_meta = votes[best_cid][1]

        base = dict(winner_meta)
        base["_merge_votes"] = votes
        base["start_ms"] = min(int(a.get("start_ms") or 0), int(b.get("start_ms") or 0))
        base["end_ms"] = max(int(a.get("end_ms") or 0), int(b.get("end_ms") or 0))
        base["start_display"] = _format_ts_ms(base["start_ms"])
        base["end_display"] = _format_ts_ms(base["end_ms"])
        joined = f"{str(a.get('text') or '').strip()} {str(b.get('text') or '').strip()}".strip()
        raw_joined = f"{str(a.get('raw_text') or a.get('text') or '').strip()} {str(b.get('raw_text') or b.get('text') or '').strip()}".strip()
        base["text"] = joined
        base["raw_text"] = raw_joined
        base["word_count"] = len(joined.split())
        base["uncertain"] = bool(a.get("uncertain") or b.get("uncertain"))
        # Preserve alternatives from either turn
        alts = list(a.get("alternatives") or [])
        for alt in (b.get("alternatives") or []):
            if alt not in alts:
                alts.append(alt)
        if alts:
            base["alternatives"] = alts
        return base

    # Pass 1: Stitch tiny leading fragment (<= 4 words, no terminal punctuation, or UNASSIGNED) into the next turn
    # when gap <= 1.0s and either same physical channel, UNASSIGNED, or trailing honorific ("Mr.", "Ms.")
    changed = True
    passes = 0
    while changed and passes < 4:
        changed = False
        passes += 1
        out: list[dict[str, Any]] = []
        i = 0
        while i < len(work):
            cur = work[i]
            if i + 1 < len(work):
                nxt = work[i + 1]
                cur_txt = str(cur.get("text") or "").strip()
                nxt_txt = str(nxt.get("text") or "").strip()
                cur_words = cur_txt.split()
                gap_ms = int(nxt.get("start_ms") or 0) - int(cur.get("end_ms") or 0)
                cur_cid = str(cur.get("cluster_id") or "")
                nxt_cid = str(nxt.get("cluster_id") or "")
                same_ch = (
                    cur.get("channel_index") is not None
                    and nxt.get("channel_index") is not None
                    and int(cur["channel_index"]) == int(nxt["channel_index"])
                    and float(cur.get("channel_margin_db") or 0.0) >= 3.0
                    and float(nxt.get("channel_margin_db") or 0.0) >= 3.0
                )
                ends_mid = bool(cur_txt) and (cur_txt[-1] not in ".!?" or bool(_HONORIFIC_TAIL_RE.search(cur_txt)))
                starts_cont = bool(nxt_txt) and (nxt_txt[0].islower() or bool(_HONORIFIC_TAIL_RE.search(cur_txt)))

                # Case A: UNASSIGNED tiny 1-4 word lead-in right before real speaker turn
                if (
                    cur_cid.upper() == "UNASSIGNED"
                    and len(cur_words) <= 4
                    and -200 <= gap_ms <= 800
                    and ends_mid
                ):
                    out.append(_merge(cur, nxt, keep_speaker_from="b"))
                    i += 2
                    changed = True
                    continue

                # Case B: Mid-sentence honorific or lowercase continuation across tiny gap (e.g. "Good" | "morning..." or "I see Mr." | "Miller...")
                if (
                    len(cur_words) <= 8
                    and -200 <= gap_ms <= 800
                    and ends_mid
                    and starts_cont
                ):
                    keep = "b" if len(nxt_txt.split()) > len(cur_words) else "a"
                    out.append(_merge(cur, nxt, keep_speaker_from=keep))
                    i += 2
                    changed = True
                    continue

                # Case C: Same cluster OR same strong physical FTR mic with mid-sentence split (<= 1.2s gap)
                if (
                    (cur_cid == nxt_cid or same_ch)
                    and -200 <= gap_ms <= 1200
                    and (ends_mid or len(cur_words) <= 2)
                ):
                    keep = "a" if len(cur_words) >= len(nxt_txt.split()) else "b"
                    out.append(_merge(cur, nxt, keep_speaker_from=keep))
                    i += 2
                    changed = True
                    continue
            out.append(cur)
            i += 1
        work = out

    for idx, t in enumerate(work):
        t.pop("_merge_votes", None)
        t["turn_index"] = idx
        t["turn_id"] = f"T{idx + 1:04d}"
    return work


def _deduplicate_channel_bleed(turns: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Remove room-bleed duplicate turns across per-channel transcriptions while keeping true crosstalk."""
    from difflib import SequenceMatcher

    if len(turns) < 2:
        return turns
    ordered = sorted(turns, key=lambda t: (int(t.get("start_ms") or 0), -int(t.get("word_count") or 0)))
    kept: list[dict[str, Any]] = []
    for cand in ordered:
        c_start = int(cand.get("start_ms") or 0)
        c_end = int(cand.get("end_ms") or c_start)
        c_ch = cand.get("channel_index")
        c_txt = " ".join(str(cand.get("text") or "").lower().split())
        if not c_txt:
            continue
        is_bleed = False
        for prev in reversed(kept):
            p_start = int(prev.get("start_ms") or 0)
            p_end = int(prev.get("end_ms") or p_start)
            if c_start - p_end > 2500:
                break
            if prev.get("channel_index") == c_ch:
                continue
            # Overlapping time span on a different mic
            if c_start <= p_end + 1200 and p_start <= c_end + 1200:
                p_txt = " ".join(str(prev.get("text") or "").lower().split())
                sim = SequenceMatcher(None, p_txt[:180], c_txt[:180]).ratio()
                if sim >= 0.62 or (len(c_txt) >= 12 and c_txt in p_txt):
                    # Keep the turn with stronger mic margin or fuller text
                    c_score = (float(cand.get("channel_margin_db") or 0.0), len(c_txt))
                    p_score = (float(prev.get("channel_margin_db") or 0.0), len(p_txt))
                    if c_score > p_score:
                        kept.remove(prev)
                    else:
                        is_bleed = True
                    break
        if not is_bleed:
            kept.append(cand)
    kept.sort(key=lambda t: (int(t.get("start_ms") or 0), int(t.get("channel_index") or 0)))
    return kept


def _run_transcription_cli(
    det: dict[str, Any],
    *,
    audio_path: Path,
    job_dir: Path,
    profile: str,
    precision: str,
    device: str,
    label_style: str,
    language: str,
    enable_whisper: bool,
    roster: list[str],
    resource_profile: str,
    metadata: dict[str, str] | None = None,
) -> Path:
    cmd_base: list[str] = (
        [det["python_executable"], "-m", "diarization_mcp.cli"]
        if det.get("python_executable")
        else [det["cli_executable"]]
    )
    eff_profile = profile if profile in ("fast", "dual", "court") else "dual"
    eff_precision = _normalize_precision(precision)
    eff_label_style = _normalize_label_style(label_style)

    roster_file: Path | None = None
    temp_ascii_audio: Path | None = None
    eff_audio = audio_path
    eff_job_dir = job_dir
    # Ensure both input audio path & output job dir are pure ASCII so native C++ tools (NeMoSpeech) never hit CP1252/UTF-8 issues
    if not str(eff_job_dir).isascii():
        from .config import get_vault_dir

        eff_job_dir = get_vault_dir() / "transcription_jobs" / job_dir.name
        eff_job_dir.mkdir(parents=True, exist_ok=True)
    if not str(eff_audio).isascii():
        temp_ascii_audio = eff_job_dir / f"input_audio{audio_path.suffix or '.m4a'}"
        shutil.copy2(audio_path, temp_ascii_audio)
        eff_audio = temp_ascii_audio

    cmd = [
        *cmd_base,
        "transcribe",
        str(eff_audio),
        "--output-dir",
        str(eff_job_dir),
        "--profile",
        eff_profile,
        "--precision",
        eff_precision,
        "--device",
        device or "auto",
        "--label-style",
        eff_label_style,
    ]
    if language:
        cmd.extend(["--language", language])
    if enable_whisper:
        cmd.append("--whisper")

    meta = metadata or {}
    for flag, key in (
        ("--department", "department"),
        ("--case-number", "case_number"),
        ("--judge", "judge"),
        ("--date", "date"),
        ("--location", "location"),
    ):
        val = str(meta.get(key) or "").strip()
        if val:
            cmd.extend([flag, val])

    if roster:
        roster_file = eff_job_dir / f"roster_{int(time.time())}.txt"
        roster_file.write_text("\n".join(roster) + "\n", encoding="utf-8")
        cmd.extend(["--roster-file", str(roster_file)])

    budget = compute_resource_budget(resource_profile)
    env, popen_kwargs = apply_subprocess_limits(os.environ.copy(), budget)
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    if det.get("plugin_dir"):
        pp = env.get("PYTHONPATH", "")
        env["PYTHONPATH"] = f"{det['plugin_dir']}{os.pathsep}{pp}" if pp else det["plugin_dir"]

    try:
        proc = subprocess.run(
            cmd, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=1800, **popen_kwargs
        )
        parsed = _parse_cli_json_stdout(proc.stdout or "")
        if proc.returncode != 0:
            if parsed.get("status") == "missing_dependencies":
                raise RuntimeError(
                    "roshi-transcription-mcp is missing required runtime/models: "
                    + str(parsed.get("message") or parsed.get("missing") or "")
                )
            err = (proc.stderr or proc.stdout or f"exit {proc.returncode}").strip()
            raise RuntimeError(f"roshi-transcription-mcp failed: {err[-1500:]}")

        cand = parsed.get("job_dir")
        if cand and Path(str(cand)).is_dir():
            return Path(str(cand))
        if (eff_job_dir / "turns.json").is_file():
            return eff_job_dir
        turns_hits = sorted(eff_job_dir.rglob("turns.json"), key=lambda p: p.stat().st_mtime, reverse=True)
        if turns_hits:
            return turns_hits[0].parent
        return eff_job_dir
    finally:
        if roster_file and roster_file.exists():
            try:
                roster_file.unlink()
            except OSError:
                pass
        if temp_ascii_audio and temp_ascii_audio.exists():
            try:
                temp_ascii_audio.unlink()
            except OSError:
                pass


def transcribe_vault_hearing(
    vault: HearingsVault,
    policy: PrivacyPolicy,
    hearing_id: str,
    *,
    channel_mode: str = "smart_best",
    profile: str = "dual",
    precision: str = "auto",
    device: str = "auto",
    label_style: str = "title_and_name",
    language: str = "en",
    enable_whisper: bool = False,
    roster: list[str] | None = None,
    resource_profile: str = "balanced",
) -> dict[str, Any]:
    """Transcribe a vaulted FTR hearing using `roshi-transcription-mcp`.

    `channel_mode`:
      - `"smart_best"` (Recommended): speech-conditioned multi-mic mix across ALL active mics + Dual ASR
        (Whisper large-v3 + Parakeet TDT v3) + physical FTR mic tagging + shattered-turn stitching + Qwen3.8-27B.
      - `"per_channel"`: transcribe each active discrete mic stem separately with cross-channel bleed deduplication
        (best for missing quiet/remote mics or heavy simultaneous crosstalk).
      - `"mix"`: conditioned merged court mix + Dual ASR.
      - `"fast_mix"`: quick single-pass draft mix.
    """
    raw = vault.get_hearing_raw(hearing_id)
    if not raw:
        raise LookupError(f"Hearing {hearing_id!r} not found in local vault.")
    pub = vault.get_hearing(hearing_id)
    if not pub:
        raise LookupError(f"Hearing {hearing_id!r} not found in local vault.")

    policy.ensure_hearing_allowed(
        hearing_id=pub["hearing_id"],
        case_number=pub.get("case_number", ""),
        court_location=pub.get("court_location", ""),
        title=pub["title"],
        labels=pub.get("labels", []),
        transcript_text=pub.get("transcript_text", ""),
    )

    det = detect_transcription_mcp()
    if not det["ready"]:
        return transcription_mcp_install_guidance(audio_hint=raw.get("audio_path") or "")

    active_ch_files = _select_speech_channel_files(pub)
    mode = (channel_mode or "smart_best").strip().lower()
    if mode in ("auto_channels", "best", "recommended", "smart_best"):
        mode = "smart_best"
    elif mode == "fast_mix":
        profile = "fast"
        mode = "mix"

    combined_roster = _build_combined_roster(pub, roster)
    court_meta = {
        "department": str(pub.get("department") or ""),
        "case_number": str(pub.get("case_number") or ""),
        "judge": str(pub.get("judge") or ""),
        "date": str(pub.get("date_str") or ""),
        "location": str(pub.get("court_location") or ""),
    }
    hdir = Path(raw["audio_path"]).parent
    jobs_root = hdir / "transcription_jobs"
    jobs_root.mkdir(parents=True, exist_ok=True)

    if mode == "per_channel" and active_ch_files:
        merged_turns: list[dict[str, Any]] = []
        merged_words: list[dict[str, Any]] = []
        speakers_map: dict[str, str] = {}
        speaker_key_to_id: dict[str, int] = {}
        channel_jobs: list[dict[str, Any]] = []

        for cf in active_ch_files:
            check_ram_headroom_and_pace(resource_profile=resource_profile, max_wait_s=6.0)
            ch_idx = int(cf["channel_index"])
            ch_lbl = str(cf.get("label") or f"Mic {ch_idx}")
            ch_path = Path(str(cf["path"]))
            ch_job_dir = jobs_root / f"ch{ch_idx:02d}_{int(time.time())}"
            ch_job_dir.mkdir(parents=True, exist_ok=True)
            resolved_dir = _run_transcription_cli(
                det,
                audio_path=ch_path,
                job_dir=ch_job_dir,
                profile=profile,
                precision=precision,
                device=device,
                label_style=label_style,
                language=language,
                enable_whisper=enable_whisper,
                roster=[ch_lbl, *combined_roster],
                resource_profile=resource_profile,
                metadata=court_meta,
            )
            parsed, _ = load_transcription_job_as_vault_transcript(resolved_dir)
            channel_jobs.append({"channel_index": ch_idx, "label": ch_lbl, "job_dir": str(resolved_dir)})
            if not parsed:
                continue
            for t in parsed.get("turns") or []:
                nt = dict(t)
                # Prefer meaningful FTR mic label when diarizer only returned generic "Speaker 1"
                raw_sp = str(nt.get("speaker") or "").strip()
                if re.match(r"^(speaker(\s*\d+)?|d\d+)$", raw_sp, re.I):
                    nt["speaker"] = f"{ch_lbl} (Ch {ch_idx})"
                elif not re.match(r"^channel\s*\d+$", ch_lbl, re.I) and ch_lbl.lower() not in raw_sp.lower():
                    nt["speaker"] = f"{raw_sp} [Ch {ch_idx}: {ch_lbl}]"
                nt["channel_index"] = ch_idx
                nt["channel_label"] = ch_lbl
                skey = nt["speaker"]
                if skey not in speaker_key_to_id:
                    sid = len(speaker_key_to_id) + 1
                    speaker_key_to_id[skey] = sid
                    speakers_map[str(sid)] = skey
                nt["speaker_id"] = speaker_key_to_id[skey]
                merged_turns.append(nt)
            for w in parsed.get("words") or []:
                nw = dict(w)
                nw["channel_index"] = ch_idx
                merged_words.append(nw)

        merged_turns = _deduplicate_channel_bleed(merged_turns)
        merged_turns = _stitch_shattered_turns(merged_turns)
        for idx, t in enumerate(merged_turns):
            t["turn_index"] = idx
            t["turn_id"] = f"T{idx + 1:04d}"
        merged_words.sort(key=lambda item: int(item.get("start_ms") or 0))
        total_words = sum(int(t.get("word_count") or len(str(t.get("text") or "").split())) for t in merged_turns)
        transcript_obj = {
            "source_engine": f"Roshi Transcription MCP (per_channel aligned: {len(channel_jobs)} mics)",
            "languages": [language],
            "word_count": total_words,
            "turn_count": len(merged_turns),
            "speakers": speakers_map,
            "turns": merged_turns,
            "words": merged_words,
            "channel_jobs": channel_jobs,
            "text": "\n".join(f"[{t['start_display']}] {t['speaker']}: {t['text']}" for t in merged_turns),
            "plain_text": " ".join(t["text"] for t in merged_turns),
        }
        primary_job = str(channel_jobs[0]["job_dir"]) if channel_jobs else str(jobs_root)
    else:
        audio_path = Path(str(raw.get("audio_path") or ""))
        if not audio_path.is_file():
            raise FileNotFoundError(f"Playable audio mix not found for hearing {hearing_id}: {audio_path}")
        job_dir = jobs_root / f"mix_{int(time.time())}"
        job_dir.mkdir(parents=True, exist_ok=True)
        # Condition multi-channel FTR audio (gate idle mic bleed + balance mic levels) when discrete stems exist
        conditioned_wav = job_dir / "conditioned_asr_mix.wav"
        asr_input = _build_conditioned_asr_mix(pub, conditioned_wav, resource_profile=resource_profile) or audio_path
        resolved_dir = _run_transcription_cli(
            det,
            audio_path=asr_input,
            job_dir=job_dir,
            profile=profile,
            precision=precision,
            device=device,
            label_style=label_style,
            language=language,
            enable_whisper=enable_whisper,
            roster=combined_roster,
            resource_profile=resource_profile,
            metadata=court_meta,
        )
        if conditioned_wav.is_file():
            try:
                conditioned_wav.unlink()
            except OSError:
                pass
        transcript_obj, speakers_map = load_transcription_job_as_vault_transcript(resolved_dir)
        if not transcript_obj:
            raise RuntimeError(f"Transcription finished in {resolved_dir}, but turns.json was empty or missing.")
        # Tag each turn with its physically loudest FTR courtroom mic channel & heal shattered mid-sentence fragments
        turns_list = transcript_obj.get("turns") or []
        _tag_dominant_ftr_channels(turns_list, pub, resource_profile=resource_profile)
        repaired_turns = _stitch_shattered_turns(turns_list)
        transcript_obj["turns"] = repaired_turns
        transcript_obj["turn_count"] = len(repaired_turns)
        transcript_obj["word_count"] = sum(int(t.get("word_count") or len(str(t.get("text") or "").split())) for t in repaired_turns)
        transcript_obj["text"] = "\n".join(f"[{t['start_display']}] {t['speaker']}: {t['text']}" for t in repaired_turns)
        transcript_obj["plain_text"] = " ".join(t["text"] for t in repaired_turns)
        primary_job = str(resolved_dir)

    raw_backup = hdir / "raw_transcript.json"
    if not raw_backup.is_file():
        raw_backup.write_text(json.dumps(transcript_obj, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    vault.save_transcript(
        hearing_id,
        transcript_obj,
        speakers=speakers_map,
        transcription_job_dir=primary_job,
    )

    # Automatically run de-biased Qwen3.8 / local LLM speaker inference, turn-boundary repair,
    # dual-ASR reconciliation & synced Court PDF/DOCX re-render!
    llm_reanalysis: dict[str, Any] | None = None
    try:
        from .transcript_editor import reanalyze_speakers_in_transcript

        llm_reanalysis = reanalyze_speakers_in_transcript(
            vault,
            policy,
            hearing_id,
            re_render_job=True,
            use_local_llm=True,
            reconcile_asr=True,
        )
        refreshed = vault.load_transcript(hearing_id)
        if isinstance(refreshed, dict) and refreshed.get("turns"):
            transcript_obj = refreshed
            speakers_map = refreshed.get("speakers") or speakers_map
    except Exception:
        pass

    unsure = detect_unsure_speakers(transcript_obj.get("turns") or [])
    return {
        "status": "ok",
        "hearing_id": hearing_id,
        "channel_mode": mode,
        "turn_count": int(transcript_obj.get("turn_count") or 0),
        "word_count": int(transcript_obj.get("word_count") or 0),
        "speakers": speakers_map,
        "unsure_turns_count": len(unsure),
        "transcription_job_dir": primary_job,
        "llm_reanalysis": {
            "llm_model": (llm_reanalysis or {}).get("llm_model"),
            "turns_updated": (llm_reanalysis or {}).get("turns_updated", 0),
            "inferences": (llm_reanalysis or {}).get("inferences", []),
        } if llm_reanalysis else None,
    }


def detect_unsure_speakers(turns: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Return turns needing human speaker review (generic labels or mixed_cluster_warning)."""
    out: list[dict[str, Any]] = []
    generic_re = re.compile(r"^(speaker(\s*\d+)?|d\d+|unknown(\s*speaker)?|mic\s*\d+)$", re.I)
    for t in turns:
        sp = str(t.get("speaker") or "").strip()
        is_mixed = bool(t.get("mixed_cluster_warning", False))
        if is_mixed or not sp or generic_re.match(sp):
            out.append(
                {
                    "turn_id": str(t.get("turn_id") or ""),
                    "turn_index": int(t.get("turn_index") or 0),
                    "speaker": sp or "Speaker",
                    "start_ms": int(t.get("start_ms") or 0),
                    "end_ms": int(t.get("end_ms") or 0),
                    "start_display": str(t.get("start_display") or ""),
                    "channel_index": t.get("channel_index"),
                    "mixed_cluster_warning": is_mixed,
                    "excerpt": str(t.get("text") or "")[:140],
                }
            )
    return out


def _parse_srt_or_vtt(text: str) -> list[dict[str, Any]]:
    turns: list[dict[str, Any]] = []
    blocks = re.split(r"\r?\n\s*\r?\n", text.strip())
    ts_re = re.compile(
        r"(\d{1,2}:\d{2}:\d{2}[.,]\d{3}|\d{1,2}:\d{2}[.,]\d{3})\s*-->\s*"
        r"(\d{1,2}:\d{2}:\d{2}[.,]\d{3}|\d{1,2}:\d{2}[.,]\d{3})"
    )
    for blk in blocks:
        lines = [ln.strip() for ln in blk.splitlines() if ln.strip()]
        if not lines or lines[0].upper().startswith("WEBVTT"):
            continue
        ts_idx = -1
        m = None
        for i, ln in enumerate(lines[:2]):
            m = ts_re.search(ln)
            if m:
                ts_idx = i
                break
        if ts_idx == -1 or not m:
            continue
        start_s = parse_elapsed_seconds(m.group(1).replace(",", "."))
        end_s = parse_elapsed_seconds(m.group(2).replace(",", "."))
        body = " ".join(lines[ts_idx + 1 :]).strip()
        speaker = "Speaker 1"
        sp_match = re.match(r"^([A-Za-z0-9_ .()/-]{2,40}):\s+(.+)$", body)
        if sp_match:
            speaker, body = sp_match.group(1).strip(), sp_match.group(2).strip()
        if body:
            turns.append(
                {
                    "start_ms": int(round(start_s * 1000)),
                    "end_ms": int(round(end_s * 1000)),
                    "speaker": speaker,
                    "text": body,
                }
            )
    return turns


def import_external_transcript(
    vault: HearingsVault,
    policy: PrivacyPolicy,
    hearing_id: str,
    source_path: str | Path,
) -> dict[str, Any]:
    """Import an existing transcription job directory or `.json`/`.srt`/`.vtt`/`.txt` into a hearing."""
    raw = vault.get_hearing_raw(hearing_id)
    if not raw:
        raise LookupError(f"Hearing {hearing_id!r} not found.")
    pub = vault.get_hearing(hearing_id)
    if not pub:
        raise LookupError(f"Hearing {hearing_id!r} not found.")

    policy.ensure_hearing_allowed(
        hearing_id=pub["hearing_id"],
        case_number=pub.get("case_number", ""),
        court_location=pub.get("court_location", ""),
        title=pub["title"],
        labels=pub.get("labels", []),
        transcript_text=pub.get("transcript_text", ""),
    )

    p = Path(source_path).expanduser().resolve()
    if p.is_dir():
        transcript_obj, speakers = load_transcription_job_as_vault_transcript(p)
        if not transcript_obj:
            raise FileNotFoundError(f"No turns.json found in job directory: {p}")
        hdir = Path(raw.get("hearing_dir") or vault.hearing_folder(hearing_id, pub["title"]))
        raw_backup = hdir / "raw_transcript.json"
        if not raw_backup.is_file():
            raw_backup.write_text(json.dumps(transcript_obj, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        vault.save_transcript(hearing_id, transcript_obj, speakers=speakers, transcription_job_dir=str(p))
        return {
            "status": "ok",
            "source_type": "job_dir",
            "hearing_id": hearing_id,
            "turn_count": transcript_obj["turn_count"],
            "word_count": transcript_obj["word_count"],
        }

    if not p.is_file():
        raise FileNotFoundError(f"Transcript source does not exist: {p}")

    ext = p.suffix.lower()
    raw_txt = p.read_text(encoding="utf-8", errors="replace")
    parsed_turns: list[dict[str, Any]] = []
    if ext == ".json":
        obj = json.loads(raw_txt)
        if isinstance(obj, dict) and isinstance(obj.get("turns"), list):
            parsed_turns = obj["turns"]
        elif isinstance(obj, list):
            parsed_turns = obj
    elif ext in (".srt", ".vtt"):
        parsed_turns = _parse_srt_or_vtt(raw_txt)
    else:
        for ln in raw_txt.splitlines():
            clean = ln.strip()
            if not clean:
                continue
            m = re.match(r"^\[?(\d{1,2}:\d{2}:\d{2}(?:\.\d+)?|\d{1,2}:\d{2})\]?\s*([A-Za-z0-9_ .()/-]{1,40}):\s*(.+)$", clean)
            if m:
                s_ms = int(round(parse_elapsed_seconds(m.group(1)) * 1000))
                parsed_turns.append({"start_ms": s_ms, "end_ms": s_ms, "speaker": m.group(2).strip(), "text": m.group(3).strip()})
            else:
                parsed_turns.append({"start_ms": 0, "end_ms": 0, "speaker": "Speaker 1", "text": clean})

    speakers_map: dict[str, str] = {}
    sp_ids: dict[str, int] = {}
    turns: list[dict[str, Any]] = []
    for idx, t in enumerate(parsed_turns):
        if not isinstance(t, dict):
            continue
        txt = str(t.get("text") or "").strip()
        if not txt:
            continue
        sp = str(t.get("speaker") or t.get("speaker_label") or "Speaker 1").strip()
        if sp not in sp_ids:
            sid = len(sp_ids) + 1
            sp_ids[sp] = sid
            speakers_map[str(sid)] = sp
        s_ms = int(t.get("start_ms") or round(float(t.get("start") or 0.0) * 1000))
        e_ms = int(t.get("end_ms") or round(float(t.get("end") or s_ms / 1000.0) * 1000))
        turns.append(
            {
                "turn_index": len(turns),
                "turn_id": f"T{len(turns) + 1:04d}",
                "speaker_id": sp_ids[sp],
                "speaker": sp,
                "start_ms": s_ms,
                "end_ms": e_ms,
                "start_display": _format_ts_ms(s_ms),
                "end_display": _format_ts_ms(e_ms),
                "text": txt,
                "raw_text": txt,
                "word_count": len(txt.split()),
                "correction_history": [],
            }
        )

    transcript_obj = {
        "source_engine": f"Imported {ext.upper().lstrip('.') or 'TXT'}",
        "languages": ["en-US"],
        "word_count": sum(t["word_count"] for t in turns),
        "turn_count": len(turns),
        "speakers": speakers_map,
        "turns": turns,
        "words": [],
        "text": "\n".join(f"[{t['start_display']}] {t['speaker']}: {t['text']}" for t in turns),
        "plain_text": " ".join(t["text"] for t in turns),
    }
    hdir = Path(raw.get("hearing_dir") or vault.hearing_folder(hearing_id, pub["title"]))
    raw_backup = hdir / "raw_transcript.json"
    if not raw_backup.is_file():
        raw_backup.write_text(json.dumps(transcript_obj, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    vault.save_transcript(hearing_id, transcript_obj, speakers=speakers_map)
    return {
        "status": "ok",
        "source_type": ext,
        "hearing_id": hearing_id,
        "turn_count": transcript_obj["turn_count"],
        "word_count": transcript_obj["word_count"],
    }
