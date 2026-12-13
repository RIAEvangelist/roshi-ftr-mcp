"""Unified OS-native TWiN/Roshi storage configuration for Roshi's FTR MCP.

Storage Standard (`TWiN/Roshi-MCP`):
  - Windows: `%LOCALAPPDATA%\\TWiN\\Roshi-MCP\\ftr\\` (`state/`, `vault/`, `exports/`, `logs/`)
  - macOS:   `~/Library/Application Support/TWiN/Roshi-MCP/ftr/`
  - Linux:   `${XDG_DATA_HOME:-~/.local/share}/TWiN/Roshi-MCP/ftr/`
  - Shared:  `<TWiN/Roshi-MCP>/shared/` (`speaker_rosters.json`, `caption_skip_patterns.txt`, `privacy_patterns.json`)
  - Overrides: `TWIN_ROSHI_HOME`, `ROSHI_FTR_HOME`, `ROSHI_FTR_STATE_DIR`, `FTR_MCP_VAULT_DIR`.
  - Non-destructive legacy fallback: checks `~/.roshi-ftr-mcp/` and `~/RoshiFTR/` if already populated.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any


def get_twin_roshi_root() -> Path:
    """Return the unified OS-native TWiN/Roshi-MCP shared storage root."""
    override = os.environ.get("TWIN_ROSHI_HOME", "").strip()
    if override:
        return Path(os.path.expanduser(override)).resolve()
    if sys.platform == "win32":
        local_app = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return (Path(local_app) / "TWiN" / "Roshi-MCP").resolve()
    if sys.platform == "darwin":
        return (Path.home() / "Library" / "Application Support" / "TWiN" / "Roshi-MCP").resolve()
    xdg = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return (Path(xdg) / "TWiN" / "Roshi-MCP").resolve()


def get_shared_dir() -> Path:
    """Return `<TWiN/Roshi-MCP>/shared/` for cross-MCP user configs and patterns."""
    return get_twin_roshi_root() / "shared"


def get_service_root() -> Path:
    """Return `<TWiN/Roshi-MCP>/ftr/` (overridable via `ROSHI_FTR_HOME`)."""
    override = os.environ.get("ROSHI_FTR_HOME", "").strip()
    if override:
        return Path(os.path.expanduser(override)).resolve()
    return get_twin_roshi_root() / "ftr"


def _legacy_dir_has_data(path: Path) -> bool:
    if not path.is_dir():
        return False
    try:
        return any(path.iterdir())
    except OSError:
        return False


def get_state_dir(state_dir: Path | str | None = None) -> Path:
    """Return private state directory (`<root>/ftr/state/` or legacy `~/.roshi-ftr-mcp/` if populated)."""
    if state_dir is not None:
        return Path(state_dir).expanduser().resolve()
    for env_key in ("ROSHI_FTR_STATE_DIR", "FTR_MCP_STATE_DIR", "FTR_MCP_CONFIG_DIR"):
        env_val = os.environ.get(env_key, "").strip()
        if env_val:
            return Path(env_val).expanduser().resolve()
    if os.environ.get("TWIN_ROSHI_HOME", "").strip() or os.environ.get("ROSHI_FTR_HOME", "").strip():
        return (get_service_root() / "state").resolve()
    legacy = (Path.home() / ".roshi-ftr-mcp").resolve()
    canonical = (get_service_root() / "state").resolve()
    if _legacy_dir_has_data(legacy) and not _legacy_dir_has_data(canonical):
        return legacy
    return canonical


def get_vault_dir(vault_dir: Path | str | None = None) -> Path:
    """Return local FTR hearing vault directory (`<root>/ftr/vault/` or legacy `~/RoshiFTR/` if populated)."""
    if vault_dir is not None:
        return Path(vault_dir).expanduser().resolve()
    for env_key in ("ROSHI_FTR_VAULT_DIR", "FTR_MCP_VAULT_DIR"):
        env_val = os.environ.get(env_key, "").strip()
        if env_val:
            return Path(env_val).expanduser().resolve()
    if os.environ.get("TWIN_ROSHI_HOME", "").strip() or os.environ.get("ROSHI_FTR_HOME", "").strip():
        return (get_service_root() / "vault").resolve()
    legacy = (Path.home() / "RoshiFTR").resolve()
    canonical = (get_service_root() / "vault").resolve()
    if _legacy_dir_has_data(legacy) and not _legacy_dir_has_data(canonical):
        return legacy
    return canonical


def get_exports_dir(exports_dir: Path | str | None = None) -> Path:
    """Return default converted FTR exports directory (`<root>/ftr/exports/`)."""
    if exports_dir is not None:
        return Path(exports_dir).expanduser().resolve()
    env_val = os.environ.get("ROSHI_FTR_EXPORTS_DIR", "").strip()
    if env_val:
        return Path(env_val).expanduser().resolve()
    return (get_service_root() / "exports").resolve()


def get_logs_dir() -> Path:
    """Return logs directory (`<root>/ftr/logs/`)."""
    return (get_service_root() / "logs").resolve()


def load_shared_speaker_rosters() -> dict[str, Any]:
    """Load optional user-supplied shared speaker rosters from `<TWiN/Roshi-MCP>/shared/speaker_rosters.json`."""
    p = get_shared_dir() / "speaker_rosters.json"
    if not p.is_file():
        return {}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}
