"""Pytest fixtures for Roshi's FTR MCP — 100% synthetic audio, RIFF chunks, and isolated tmp storage."""

from __future__ import annotations

import shutil
import struct
import subprocess
import wave
from pathlib import Path

import pytest


def _filetime_from_unix(unix_ts: float) -> int:
    return int((unix_ts + 11644473600.0) * 10_000_000)


def _write_synthetic_multichannel_wav(path: Path, *, duration_s: float = 2.0, freq_ch1: float = 440.0, freq_ch3: float = 660.0) -> None:
    """Create a 4-channel WAV: Ch1=440Hz, Ch2=silent, Ch3=660Hz, Ch4=silent (zero external speech/PII)."""
    import math

    sr = 24000
    n_frames = int(sr * duration_s)
    amp = 10000
    frames = bytearray()
    for i in range(n_frames):
        t = i / sr
        s1 = int(amp * math.sin(2.0 * math.pi * freq_ch1 * t)) if freq_ch1 > 0 else 0
        s2 = 0
        s3 = int(amp * math.sin(2.0 * math.pi * freq_ch3 * t)) if freq_ch3 > 0 else 0
        s4 = 0
        frames.extend(struct.pack("<4h", s1, s2, s3, s4))

    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(4)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(bytes(frames))


def build_synthetic_trm_avi(wav_src: Path, trm_dst: Path, *, utc_unix: float, tz_offset_hours: int = -8) -> Path:
    """Convert WAV to AVI via FFmpeg and inject synthetic `TUTC`/`TLOC`/`USER`/`FTRA` RIFF chunks."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        pytest.skip("ffmpeg binary not found on PATH")
    tmp_avi = wav_src.with_suffix(".tmp.avi")
    subprocess.run(
        [ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-i", str(wav_src), "-c:a", "pcm_s16le", str(tmp_avi)],
        check=True,
    )
    raw = bytearray(tmp_avi.read_bytes())
    tmp_avi.unlink(missing_ok=True)

    # Inject custom FTR header chunks cleanly right before LIST....movi (so header sits in < 8KB)
    ft_utc = struct.pack("<Q", _filetime_from_unix(utc_unix))
    ft_loc = struct.pack("<Q", _filetime_from_unix(utc_unix + tz_offset_hours * 3600))
    extra = bytearray()
    for tag, payload in (
        (b"TUTC", ft_utc),
        (b"TLOC", ft_loc),
        (b"USER", b"Department99".ljust(32, b"\x00")),
        (b"FILE", trm_dst.name.encode("utf-16le").ljust(64, b"\x00")),
        (b"FTRA", struct.pack("<4I", 1, 0, 0, 100)),
    ):
        pad = b"\x00" if (len(payload) % 2) else b""
        extra.extend(tag + struct.pack("<I", len(payload)) + payload + pad)

    movi_idx = raw.find(b"movi")
    insert_at = max(12, movi_idx - 8) if movi_idx > 12 else len(raw)
    patched = raw[:insert_at] + extra + raw[insert_at:]
    patched[4:8] = struct.pack("<I", len(patched) - 8)
    trm_dst.parent.mkdir(parents=True, exist_ok=True)
    trm_dst.write_bytes(bytes(patched))
    return trm_dst


@pytest.fixture(autouse=True)
def isolated_twin_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "twin_home"
    root.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("TWIN_ROSHI_HOME", str(root))
    monkeypatch.delenv("ROSHI_FTR_HOME", raising=False)
    return root


@pytest.fixture()
def synthetic_ftr_session(tmp_path: Path) -> Path:
    """Folder containing two sequential 2-second 4-channel `.trm` segments + sidecar clerk log notes."""
    folder = tmp_path / "Department99_Hearing"
    folder.mkdir(parents=True, exist_ok=True)
    base_unix = 1796745600.0  # 2026-12-08T16:00:00Z synthetic

    for idx, offset in enumerate((0, 8)):
        wav = tmp_path / f"src_{idx}.wav"
        _write_synthetic_multichannel_wav(wav, duration_s=2.0, freq_ch1=440.0 + idx * 40, freq_ch3=660.0)
        trm = folder / f"Department99_20261208-080{idx}_01DC0000{idx:08X}.trm"
        build_synthetic_trm_avi(wav, trm, utc_unix=base_unix + offset, tz_offset_hours=-8)
        wav.unlink(missing_ok=True)

    # Sidecar CSV / log note with synthetic courtroom metadata
    log_file = folder / "CourtLogNotes.log"
    log_file.write_text(
        "Case: 26FL000123\n"
        "Judge: Hon. Jane Doe\n"
        "Department: Department 99\n"
        "08:00:00 | THE COURT | Case 26FL000123 called for status review.\n"
        "08:00:02 | Counsel A | Ready for Petitioner John Smith.\n",
        encoding="utf-8",
    )
    return folder
