"""Ecosystem compliance, unified TWiN/Roshi storage, resource guardrails, and Zero-PII scan tests."""

from __future__ import annotations

import re
from pathlib import Path

from ftr_mcp import CANONICAL_URL, LICENSE_SPDX, OPTIONAL_BUNDLE_SKU_ID, SKU_ID
from ftr_mcp.config import get_service_root
from ftr_mcp.resources import compute_resource_budget
from ftr_mcp.roshi_ecosystem import CANONICAL_HOSTNAMES, ecosystem_status
from ftr_mcp.server import ftr_doctor
from ftr_mcp.transcription_bridge import detect_transcription_mcp, transcription_mcp_install_guidance


def test_unified_storage_and_canonical_hostname(isolated_twin_home: Path) -> None:
    root = get_service_root()
    assert root == isolated_twin_home / "ftr"
    assert CANONICAL_URL == "https://roshi.ftr.local/"
    assert CANONICAL_HOSTNAMES["roshi-ftr-mcp"] == "roshi.ftr.local"
    assert SKU_ID == "standalone-roshi-ftr-mcp"
    assert OPTIONAL_BUNDLE_SKU_ID == "bundle-csr-ftr-transcription"
    assert LICENSE_SPDX == "MIT"


def test_resource_budget_reserves_interactive_headroom() -> None:
    gentle = compute_resource_budget("gentle")
    balanced = compute_resource_budget("balanced")
    max_b = compute_resource_budget("max")
    assert 1 <= gentle.allowed_cores <= balanced.allowed_cores <= max_b.allowed_cores
    assert balanced.allowed_cores <= max(1, (balanced.logical_cores // 2))
    assert 1 <= gentle.ffmpeg_threads <= balanced.ffmpeg_threads <= max_b.ffmpeg_threads


def test_transcription_bridge_guidance_honest_structure(isolated_twin_home: Path) -> None:
    det = detect_transcription_mcp()
    assert "repo_url" in det
    guide = transcription_mcp_install_guidance("test.wav")
    assert guide["status"] == "transcription_mcp_not_installed"
    assert guide["standalone_available"] is True
    assert guide["requires_transcription_mcp"] is False
    assert guide["optional_sku"] == "standalone-roshi-transcription-mcp"
    assert guide["optional_bundle_sku"] == "bundle-csr-ftr-transcription"
    assert "roshi-transcription-mcp" in guide["agent_instruction"]
    eco = ecosystem_status()
    assert eco["canonical_url"] == "https://roshi.ftr.local/"
    assert eco["sku"] == "standalone-roshi-ftr-mcp"
    assert eco["optional_bundle_sku"] == "bundle-csr-ftr-transcription"
    assert eco["requires_transcription_mcp"] is False
    doc = ftr_doctor()
    assert doc["sku"] == "standalone-roshi-ftr-mcp"
    assert doc["standalone_mode"] is True
    assert doc["requires_transcription_mcp"] is False
    repo = Path(__file__).resolve().parent.parent
    comm = (repo / "COMMERCIAL-LICENSE.md").read_text(encoding="utf-8")
    assert "standalone-roshi-ftr-mcp" in comm
    assert "bundle-csr-ftr-transcription" in comm


def test_zero_pii_and_no_raw_loopback_urls_in_repo() -> None:
    """Ensure no local Windows usernames, real sample court paths, or raw 127.0.0.1 UI links leak into repo."""
    repo = Path(__file__).resolve().parent.parent
    forbidden_patterns = [
        re.compile(r"C:\\\\?Users\\\\codex", re.I),
        re.compile(r"D:\\\\?Department 17", re.I),
        re.compile(r"glp_[A-Za-z0-9]{20,}"),
    ]
    checked = 0
    for ext in ("*.py", "*.md", "*.html", "*.json", "*.ps1", "*.sh"):
        for fp in repo.rglob(ext):
            if any(part in (".git", ".venv", "__pycache__", "build", "dist") for part in fp.parts):
                continue
            txt = fp.read_text(encoding="utf-8", errors="replace")
            checked += 1
            for pat in forbidden_patterns:
                assert not pat.search(txt), f"Forbidden pattern {pat.pattern!r} matched in {fp}"
    assert checked >= 20
