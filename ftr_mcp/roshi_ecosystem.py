"""Zero-dependency Roshi / TWiN ecosystem discovery, Server/Model Manager & Agent Board integration.

Behavior:
  - Automatically detects if `roshi-server-manager-mcp` (https://roshi.servers.local/) is running and
    self-registers `roshi-ftr-mcp`, its loopback port (`8799`), and canonical `https://roshi.ftr.local/`.
  - Registers with `auto_start=False` (on-demand policy: only the Core Boot Quartet starts at boot).
  - Degrades cleanly when sibling Roshi MCPs are not installed so `roshi-ftr-mcp` works 100% standalone.
"""

from __future__ import annotations

import json
import os
import ssl
import threading
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from . import CANONICAL_URL, DEFAULT_PORT, LOCAL_HOSTNAME, OPTIONAL_BUNDLE_SKU_ID, SERVICE_BLURB, SERVICE_ID, SERVICE_NAME, SKU_ID
from .config import get_service_root

SERVER_MANAGER_URL = os.environ.get("ROSHI_SERVER_MANAGER_URL", "https://roshi.servers.local").rstrip("/")
MODEL_MANAGER_URL = os.environ.get("ROSHI_MODEL_MANAGER_URL", "https://roshi.models.local").rstrip("/")
ENVIRONMENT_MANAGER_URL = os.environ.get("ROSHI_ENVIRONMENT_MANAGER_URL", "https://roshi.env.local").rstrip("/")
SPEECH_DAEMON_URL = os.environ.get("ROSHI_SPEECH_DAEMON_URL", "https://roshi.speech.local").rstrip("/")
AGENT_BOARD_URL = os.environ.get("ROSHI_AGENT_BOARD_URL", "https://roshi.board.local").rstrip("/")
EMISSARY_URL = os.environ.get("ROSHI_EMISSARY_URL", "https://roshi.emissary.local").rstrip("/")

CANONICAL_HOSTNAMES: dict[str, str] = {
    "roshi-server-manager-mcp": "roshi.servers.local",
    "roshi-model-manager-mcp": "roshi.models.local",
    "roshi-agent-board-mcp": "roshi.board.local",
    "roshi-environment-mcp": "roshi.env.local",
    "roshi-speech-mcp": "roshi.speech.local",
    "roshi-disk-space-mcp": "roshi.disk.local",
    "roshi-one-legal-mcp": "roshi.onelegal.local",
    "roshi-tyler-tech-mcp": "roshi.tyler.local",
    "roshi-recorder-mcp": "roshi.recorder.local",
    "roshi-signal-mcp": "roshi.signal.local",
    "roshi-google-chat-mcp": "roshi.chat.local",
    "roshi-google-messages-mcp": "roshi.messages.local",
    "roshi-transcription-mcp": "roshi.transcription.local",
    "roshi-ftr-mcp": "roshi.ftr.local",
    "roshi-emissary-mcp": "roshi.emissary.local",
}

_FALLBACK_LOOPBACK_PORTS: dict[str, int] = {
    "roshi.servers.local": 8790,
    "roshi.models.local": 8780,
    "roshi.speech.local": 8765,
    "roshi.board.local": 8785,
    "roshi.env.local": 8795,
    "roshi.ftr.local": 8801,
    "roshi.emissary.local": 8810,
}

_OPENER_CACHE: tuple[str, int | None, urllib.request.OpenerDirector] | None = None


def _local_ca_path() -> Path:
    return Path.home() / ".roshi-server-manager-mcp" / "certs" / "roshi-local-ca.crt"


def _local_ssl_context(ca_path: Path | None = None) -> ssl.SSLContext:
    ctx = ssl.create_default_context()
    target = ca_path or _local_ca_path()
    if target.is_file():
        try:
            ctx.load_verify_locations(cafile=str(target))
            return ctx
        except Exception:
            pass
    return ssl._create_unverified_context()


def _get_local_opener() -> urllib.request.OpenerDirector:
    global _OPENER_CACHE
    ca_path = _local_ca_path()
    ca_key = str(ca_path)
    try:
        ca_mtime = int(ca_path.stat().st_mtime) if ca_path.is_file() else None
    except OSError:
        ca_mtime = None
    if _OPENER_CACHE and _OPENER_CACHE[0] == ca_key and _OPENER_CACHE[1] == ca_mtime:
        return _OPENER_CACHE[2]
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({}),
        urllib.request.HTTPSHandler(context=_local_ssl_context(ca_path)),
    )
    _OPENER_CACHE = (ca_key, ca_mtime, opener)
    return opener


def _loopback_fallback_url(url: str) -> str | None:
    try:
        parsed = urllib.parse.urlparse(url)
    except Exception:
        return None
    host = (parsed.hostname or "").lower()
    port = _FALLBACK_LOOPBACK_PORTS.get(host)
    if not port:
        return None
    path = parsed.path or "/"
    if parsed.query:
        path += f"?{parsed.query}"
    return f"http://127.0.0.1:{port}{path}"


def _open_json(req: urllib.request.Request, *, timeout: float) -> dict[str, Any] | None:
    try:
        with _get_local_opener().open(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            if 200 <= resp.status < 300:
                parsed = json.loads(raw) if raw.strip() else {}
                return parsed if isinstance(parsed, dict) else {"data": parsed}
    except Exception:
        return None
    return None


def _http_json(method: str, url: str, payload: dict[str, Any] | None = None, timeout: float = 0.6) -> dict[str, Any] | None:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = "application/json"

    res = _open_json(urllib.request.Request(url, data=data, headers=headers, method=method), timeout=timeout)
    if res is not None:
        return res

    fb = _loopback_fallback_url(url)
    if fb:
        return _open_json(urllib.request.Request(fb, data=data, headers=headers, method=method), timeout=timeout)
    return None


def is_server_manager_running() -> bool:
    return _http_json("GET", f"{SERVER_MANAGER_URL}/api/v1/health", timeout=0.4) is not None


def is_model_manager_running() -> bool:
    return _http_json("GET", f"{MODEL_MANAGER_URL}/api/v1/health", timeout=0.4) is not None


def is_environment_manager_running() -> bool:
    return _http_json("GET", f"{ENVIRONMENT_MANAGER_URL}/api/v1/health", timeout=0.4) is not None


def is_agent_board_running() -> bool:
    return _http_json("GET", f"{AGENT_BOARD_URL}/api/v1/health", timeout=0.4) is not None


def is_emissary_running() -> bool:
    res = _http_json("GET", f"{EMISSARY_URL}/api/v1/health", timeout=0.45)
    return bool(isinstance(res, dict) and (res.get("status") == "ok" or res.get("ok") is True))


def register_emissary_cadence_channel(
    *,
    channel: str,
    label: str = "",
    account: str = "",
    burst_offsets: list[int] | None = None,
    baseline_seconds: int | None = None,
    min_delay_seconds: int | None = None,
    enabled: bool = True,
    probe_command: list[str] | None = None,
    probe_timeout_seconds: int | None = None,
) -> dict[str, Any]:
    """Register or update an adaptive burst channel in `roshi-emissary-mcp` (gracefully optional)."""
    if not is_emissary_running():
        return {
            "registered": False,
            "emissary_online": False,
            "opted_out_ok": True,
            "emissary_url": EMISSARY_URL,
            "local_hostname": "roshi.emissary.local",
        }
    payload: dict[str, Any] = {
        "channel": str(channel or "ftr").strip().lower(),
        "enabled": bool(enabled),
    }
    if label:
        payload["label"] = str(label)
    if account:
        payload["account"] = str(account)
    if burst_offsets is not None:
        payload["burst_offsets"] = [int(x) for x in burst_offsets if int(x) > 0]
    if baseline_seconds is not None:
        payload["baseline_seconds"] = max(30, int(baseline_seconds))
    if min_delay_seconds is not None:
        payload["min_delay_seconds"] = max(1, int(min_delay_seconds))
    if probe_command is not None:
        payload["probe_command"] = [str(x) for x in probe_command if str(x).strip()]
    if probe_timeout_seconds is not None:
        payload["probe_timeout_seconds"] = max(15, int(probe_timeout_seconds))
    res = _http_json("POST", f"{EMISSARY_URL}/api/v1/cadence/channel", payload=payload, timeout=1.5)
    if isinstance(res, dict) and res.get("status") == "configured":
        return {
            "registered": True,
            "emissary_online": True,
            "emissary_url": EMISSARY_URL,
            "local_hostname": "roshi.emissary.local",
            "emancipated_agent": bool(res.get("emancipated_agent", False)),
            "polling_allowed": bool(res.get("polling_allowed", False)),
            "channel": res.get("channel"),
        }
    return {
        "registered": False,
        "emissary_online": True,
        "emissary_url": EMISSARY_URL,
        "local_hostname": "roshi.emissary.local",
        "response": res,
    }


def publish_agent_board_event(
    *,
    topic: str,
    title: str,
    summary: str,
    channel: str = "announcements",
    sender: str = SERVICE_ID,
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Post an event to `roshi-agent-board-mcp` when running, cleanly no-oping offline."""
    if not is_agent_board_running():
        return {"status": "agent_board_offline", "posted": False}
    payload = {
        "scope": "channel",
        "channel": channel,
        "sender_id": sender,
        "title": title,
        "body": f"[{topic}] {summary}",
        "metadata": {"source": SERVICE_ID, "topic": topic, **(metadata or {})},
    }
    res = _http_json("POST", f"{AGENT_BOARD_URL}/api/v1/messages", payload, timeout=1.0)
    return {"status": "posted" if res else "failed", "posted": bool(res), "response": res}


def is_sibling_installed(plugin_name: str) -> bool:
    plugin_dir = Path.home() / ".gemini" / "config" / "plugins" / plugin_name
    return plugin_dir.is_dir() or (Path.home() / ".cache" / plugin_name).is_dir()


def register_with_server_manager(
    *,
    server_id: str = SERVICE_ID,
    name: str = SERVICE_NAME,
    local_hostname: str = LOCAL_HOSTNAME,
    port: int = DEFAULT_PORT,
    bind_host: str = "127.0.0.1",
    expected_exposure: str = "local_only",
    pid: int | None = None,
    command: list[str] | None = None,
    health_path: str = "/api/v1/health",
    blurb: str = SERVICE_BLURB,
    icon_path: str | Path | None = None,
    category: str = "media",
    avatar_preset: str = "media-wave",
    tags: list[str] | None = None,
) -> dict[str, Any]:
    """Register this MCP dashboard with `roshi-server-manager-mcp` (graceful no-op if absent)."""
    alias = local_hostname[:-6] + ".localhost" if local_hostname.endswith(".local") else f"{local_hostname}.localhost"
    if not is_server_manager_running():
        return {
            "status": "server_manager_offline",
            "registered": False,
            "local_hostname": local_hostname,
            "localhost_alias": alias,
            "canonical_url": f"https://{local_hostname}/",
        }

    exp = expected_exposure if expected_exposure in ("local_only", "intranet", "exposed_internet") else "local_only"
    repo_root = Path(__file__).resolve().parent.parent
    logo_path = Path(icon_path) if icon_path else (repo_root / "assets" / "logo.png")
    payload: dict[str, Any] = {
        "server_id": server_id,
        "name": name,
        "blurb": blurb,
        "local_hostname": local_hostname,
        "port": int(port),
        "bind_host": bind_host,
        "expected_exposure": exp,
        "category": category,
        "avatar_kind": "preset",
        "avatar_value": avatar_preset,
        "health_url": f"https://{local_hostname}{health_path}",
        "tags": list(tags or ["roshi-mcp", "twin", "ftr", "court-audio"]),
        "auto_start": False,
        "managed": False,
        "allow_port_conflict": True,
        "repo_path": str(repo_root),
        "cwd": str(get_service_root()),
    }
    if pid:
        payload["pid"] = int(pid)
    if command:
        payload["command"] = command
    if logo_path.is_file():
        payload["icon_path"] = str(logo_path)

    res = _http_json("POST", f"{SERVER_MANAGER_URL}/api/v1/servers", payload, timeout=1.2)
    return {
        "status": "registered" if (res and res.get("status") == "ok") else "failed",
        "registered": bool(res and res.get("status") == "ok"),
        "canonical_url": f"https://{local_hostname}/",
        "localhost_alias": alias,
        "server_manager": SERVER_MANAGER_URL,
        "response": res,
    }


def register_async(**kwargs: Any) -> None:
    threading.Thread(
        target=register_with_server_manager,
        kwargs=kwargs,
        daemon=True,
        name="roshi-ftr-register",
    ).start()


def ecosystem_status() -> dict[str, Any]:
    """Return non-blocking availability of connected Roshi ecosystem services."""
    from .transcription_bridge import detect_transcription_mcp

    t_info = detect_transcription_mcp()
    return {
        "sku": SKU_ID,
        "optional_bundle_sku": OPTIONAL_BUNDLE_SKU_ID,
        "standalone_mode": True,
        "requires_transcription_mcp": False,
        "canonical_url": CANONICAL_URL,
        "server_manager": {
            "url": SERVER_MANAGER_URL,
            "installed": is_sibling_installed("roshi-server-manager-mcp"),
            "running": is_server_manager_running(),
        },
        "environment_manager": {
            "url": ENVIRONMENT_MANAGER_URL,
            "installed": is_sibling_installed("roshi-environment-mcp"),
            "running": is_environment_manager_running(),
        },
        "model_manager": {
            "url": MODEL_MANAGER_URL,
            "installed": is_sibling_installed("roshi-model-manager-mcp"),
            "running": is_model_manager_running(),
        },
        "agent_board": {
            "url": AGENT_BOARD_URL,
            "installed": is_sibling_installed("roshi-agent-board-mcp"),
            "running": is_agent_board_running(),
        },
        "transcription_mcp": t_info,
    }
