"""Local HTTP Server, Hosting Mode Manager, Range Audio Streaming & Sanctuary REST API.

Serves `https://roshi.ftr.local/` (internal loopback `127.0.0.1:8799`) cleanly:
  - Local-only (`127.0.0.1`) by default with zero unauthenticated network exposure.
  - Opt-in `intranet` (`0.0.0.0`) LAN hosting requiring `0600` Bearer token authentication.
  - Exposes `/manifest.webmanifest`, pass-through `/sw.js`, allowlisted `/assets/*`, HTTP `206`
    byte-range streaming for both combined hearing mix and isolated FTR mic channels (`/channel/<idx>`),
    native `.trm` inspect/convert APIs, FTS5 Vault APIs, Search Folder/Watch APIs, and `manage_hosting()`.
"""

from __future__ import annotations

import hmac
import html as _html
import json
import mimetypes
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.parse
import xml.etree.ElementTree as ET
import zipfile
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from . import CANONICAL_URL, DEFAULT_PORT, LOCAL_HOSTNAME, SERVICE_ID, SERVICE_NAME, __version__
from .audio import extract_clip, resolve_time_or_wallclock
from .config import get_exports_dir, get_state_dir
from .converter import convert_ftr_source
from .dashboard_studio import render_ftr_studio_html
from .desktop_app import (
    build_manifest_json,
    dismiss_app_install,
    find_installed_pwa_or_app,
    install_local_desktop_app,
    open_dashboard_window,
)
from .ftr_format import default_scan_roots, discover_ftr_session, scan_for_ftr_recordings, scan_ftr_search_folder
from .intelligence import analyze_hearing
from .policy import PrivacyPolicy
from .process_identity import apply_current_process_identity, ensure_branded_launcher
from .roshi_ecosystem import ecosystem_status, register_async
from .transcription_bridge import import_external_transcript, transcribe_vault_hearing
from .transcript_editor import (
    ai_modify_transcript,
    answer_verification_question,
    discover_export_files,
    edit_and_sync_transcript,
    load_hearing_studio_payload,
    reanalyze_speakers_in_transcript,
    reset_transcript_to_original,
)
from .vault import HearingsVault
from .watcher import FtrWatchEngine

REPO_ROOT = Path(__file__).resolve().parent.parent
ASSETS_DIR = REPO_ROOT / "assets"
ALLOWED_ASSETS = {
    "logo.png": "image/png",
    "roshi-ftr-mcp-header.png": "image/png",
    "mokugyo.png": "image/png",
    "mokugyo-mallet.png": "image/png",
}

_SERVER_LOCK = threading.Lock()
_RUNNING_SERVER: dict[str, Any] = {"httpd": None, "thread": None, "port": DEFAULT_PORT, "host": "127.0.0.1"}
_TX_JOBS_LOCK = threading.Lock()
_TX_JOBS: dict[str, dict[str, Any]] = {}
_SCAN_JOBS_LOCK = threading.Lock()
_SCAN_JOBS: dict[str, dict[str, Any]] = {}

_SW_JS = """\
self.addEventListener('install', () => self.skipWaiting());
self.addEventListener('activate', (ev) => ev.waitUntil(self.clients.claim()));
self.addEventListener('fetch', (ev) => {
  const url = new URL(ev.request.url);
  if (url.pathname.startsWith('/api/')) return;
  ev.respondWith(fetch(ev.request));
});
"""


_EXPORT_MIME_MAP = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".txt": "text/plain; charset=utf-8",
    ".md": "text/markdown; charset=utf-8",
    ".srt": "text/plain; charset=utf-8",
    ".vtt": "text/vtt; charset=utf-8",
    ".json": "application/json; charset=utf-8",
}


def render_docx_preview_html(file_path: Path) -> str:
    """Render a local .docx file into a clean, sanitized print-paper HTML preview using stdlib only."""
    w_ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"

    def _render_paragraph(p_el: ET.Element) -> str:
        parts: list[str] = []
        p_style = ""
        ppr = p_el.find(f"{w_ns}pPr")
        if ppr is not None:
            ps = ppr.find(f"{w_ns}pStyle")
            if ps is not None:
                p_style = str(ps.attrib.get(f"{w_ns}val") or "")
        for child in p_el:
            if child.tag == f"{w_ns}r":
                rpr = child.find(f"{w_ns}rPr")
                is_bold = rpr is not None and rpr.find(f"{w_ns}b") is not None
                is_italic = rpr is not None and rpr.find(f"{w_ns}i") is not None
                for rc in child:
                    if rc.tag == f"{w_ns}t" and rc.text:
                        txt = _html.escape(rc.text)
                        if is_bold:
                            txt = f"<strong>{txt}</strong>"
                        if is_italic:
                            txt = f"<em>{txt}</em>"
                        parts.append(txt)
                    elif rc.tag == f"{w_ns}tab":
                        parts.append("&emsp;&emsp;")
                    elif rc.tag == f"{w_ns}br":
                        if rc.attrib.get(f"{w_ns}type") == "page":
                            parts.append('</p><hr class="page-break"><p>')
                        else:
                            parts.append("<br>")
        inner = "".join(parts)
        if not inner.strip():
            return '<p class="blank">&nbsp;</p>'
        if p_style.lower().startswith("heading"):
            return f"<h2>{inner}</h2>"
        return f"<p>{inner}</p>"

    blocks: list[str] = []
    try:
        with zipfile.ZipFile(file_path, "r") as zf:
            xml_bytes = zf.read("word/document.xml")
        root = ET.fromstring(xml_bytes)
        body = root.find(f"{w_ns}body")
        if body is not None:
            for el in body:
                if el.tag == f"{w_ns}p":
                    blocks.append(_render_paragraph(el))
                elif el.tag == f"{w_ns}tbl":
                    rows_html: list[str] = []
                    for tr in el.findall(f"{w_ns}tr"):
                        cells: list[str] = []
                        for tc in tr.findall(f"{w_ns}tc"):
                            cell_ps = [_render_paragraph(p) for p in tc.findall(f"{w_ns}p")]
                            cells.append("<td>" + "".join(cell_ps) + "</td>")
                        rows_html.append("<tr>" + "".join(cells) + "</tr>")
                    blocks.append("<table>" + "".join(rows_html) + "</table>")
    except Exception as exc:
        blocks.append(f"<p>Could not render DOCX preview: {_html.escape(str(exc))}</p>")

    title_esc = _html.escape(file_path.name)
    body_html = "\n".join(blocks) or "<p>(Empty document)</p>"
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>{title_esc}</title>
<style>
  html, body {{ margin: 0; padding: 0; background: #141923; color: #1a202c; font-family: "Courier New", Courier, monospace; }}
  .paper {{
    max-width: 820px; margin: 20px auto; padding: 38px 46px; background: #fcfbf7;
    box-shadow: 0 12px 36px rgba(0,0,0,0.45); border-radius: 6px; line-height: 1.55; font-size: 13.5px;
    white-space: pre-wrap; word-break: break-word;
  }}
  .paper h2 {{ font-family: Georgia, serif; font-size: 16px; margin: 14px 0 8px; color: #0f172a; }}
  .paper p {{ margin: 0 0 6px; }}
  .paper p.blank {{ margin: 0 0 4px; line-height: 0.9; }}
  .paper table {{ width: 100%; border-collapse: collapse; margin: 10px 0; font-size: 12.5px; }}
  .paper td {{ border: 1px solid #cbd5e1; padding: 6px 8px; vertical-align: top; }}
  .paper hr.page-break {{ border: 0; border-top: 2px dashed #94a3b8; margin: 22px 0; }}
</style>
</head>
<body><article class="paper">{body_html}</article></body>
</html>"""


def _hosting_path(state_dir: Path | str | None = None) -> Path:
    return get_state_dir(state_dir) / "hosting.json"


def _atomic_write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, path)
    if sys.platform != "win32":
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass


def _detect_lan_ip() -> str | None:
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))
        ip = s.getsockname()[0]
        if ip and not ip.startswith("127."):
            return ip
    except OSError:
        return None
    finally:
        s.close()
    return None


def load_hosting_config(state_dir: Path | str | None = None) -> dict[str, Any]:
    path = _hosting_path(state_dir)
    base: dict[str, Any] = {
        "mode": "local_only",
        "host": "127.0.0.1",
        "port": DEFAULT_PORT,
        "bearer_token": "",
        "token_configured": False,
        "updated_at": "",
    }
    if path.is_file():
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                base.update(raw)
        except Exception:
            pass
    mode = "intranet" if str(base.get("mode") or "").lower() == "intranet" else "local_only"
    base["mode"] = mode
    base["host"] = "0.0.0.0" if mode == "intranet" else "127.0.0.1"
    base["port"] = int(base.get("port") or DEFAULT_PORT)
    tok = str(base.get("bearer_token") or "")
    base["token_configured"] = bool(tok)
    return base


def get_hosting_status(state_dir: Path | str | None = None) -> dict[str, Any]:
    cfg = load_hosting_config(state_dir)
    mode = cfg["mode"]
    lan_ip = _detect_lan_ip() if mode == "intranet" else None
    running = bool(_RUNNING_SERVER.get("httpd"))
    active_port = int(_RUNNING_SERVER["port"]) if (running and _RUNNING_SERVER.get("port")) else cfg["port"]
    return {
        "service_id": SERVICE_ID,
        "service_name": SERVICE_NAME,
        "mode": mode,
        "host": str(_RUNNING_SERVER.get("host") or cfg["host"]) if running else cfg["host"],
        "port": active_port,
        "canonical_url": CANONICAL_URL,
        "running": running,
        "token_configured": cfg["token_configured"],
        "token_preview": (cfg["bearer_token"][:6] + "…") if cfg["bearer_token"] else "",
        "lan_url": f"http://{lan_ip}:{active_port}/" if (lan_ip and mode == "intranet") else None,
        "config_path": str(_hosting_path(state_dir)),
    }


def set_hosting_mode(
    mode: str,
    *,
    port: int | None = None,
    rotate_token: bool = False,
    state_dir: Path | str | None = None,
) -> dict[str, Any]:
    norm_mode = "intranet" if str(mode or "").strip().lower() == "intranet" else "local_only"
    cfg = load_hosting_config(state_dir)
    if norm_mode == "intranet" and (rotate_token or not cfg.get("bearer_token")):
        cfg["bearer_token"] = secrets.token_urlsafe(24)
    cfg["mode"] = norm_mode
    cfg["host"] = "0.0.0.0" if norm_mode == "intranet" else "127.0.0.1"
    if port is not None:
        cfg["port"] = int(port)
    cfg["updated_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    _atomic_write_json(_hosting_path(state_dir), cfg)
    res = get_hosting_status(state_dir)
    res["requires_restart"] = bool(_RUNNING_SERVER.get("httpd") and _RUNNING_SERVER.get("host") != cfg["host"])
    return res


def manage_hosting_action(
    action: str = "status",
    *,
    mode: str | None = None,
    port: int | None = None,
    rotate_token: bool = False,
    require_auth: bool = True,
    state_dir: Path | str | None = None,
) -> dict[str, Any]:
    act = (action or "status").strip().lower()
    if act == "status":
        return get_hosting_status(state_dir)
    if act in ("local_only", "disable_intranet"):
        return set_hosting_mode("local_only", port=port, rotate_token=rotate_token, state_dir=state_dir)
    if act in ("intranet", "enable_intranet"):
        return set_hosting_mode("intranet", port=port, rotate_token=rotate_token, state_dir=state_dir)
    if act == "set":
        if not mode:
            raise ValueError("`mode` is required for action='set' ('local_only' or 'intranet').")
        return set_hosting_mode(mode, port=port, rotate_token=rotate_token, state_dir=state_dir)
    if act == "start":
        return start_hosting_server(port=port, state_dir=state_dir, background=True)
    if act == "stop":
        return stop_hosting_server()
    if act == "rotate_token":
        cfg = load_hosting_config(state_dir)
        return set_hosting_mode(cfg["mode"], port=port, rotate_token=True, state_dir=state_dir)
    raise ValueError(f"Unsupported hosting action: {action!r}")


class FtrStudioHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, server_address: tuple[str, int], *, state_dir: Path | str | None = None) -> None:
        self.state_dir = get_state_dir(state_dir)
        self.policy = PrivacyPolicy(self.state_dir / "privacy_policy.json")
        self.vault = HearingsVault(policy=self.policy)
        self.watcher = FtrWatchEngine(self.vault, self.policy, state_dir=self.state_dir)
        from .lan_share import wrap_handler_with_lan_share

        def _lan_state(h: Any) -> dict[str, Any]:
            hc = load_hosting_config(self.state_dir)
            return {
                "intranet_enabled": str(hc.get("mode") or "local_only") == "intranet" or server_address[0] in ("0.0.0.0", "::"),
                "require_auth": True,
                "bearer_token": str(hc.get("bearer_token") or "").strip(),
                "port": int(server_address[1] or hc.get("port") or DEFAULT_PORT),
            }

        wrapped_handler = wrap_handler_with_lan_share(
            _StudioRequestHandler,
            service_name=SERVICE_NAME,
            local_hostname=LOCAL_HOSTNAME,
            get_state_fn=_lan_state,
        )
        try:
            super().__init__(server_address, wrapped_handler)
        except OSError as exc:
            import errno as _errno

            if int(server_address[1] or 0) == 0 or (
                exc.errno not in (_errno.EADDRINUSE, _errno.EACCES)
                and getattr(exc, "winerror", None) not in (10048, 10013)
            ):
                raise
            super().__init__((server_address[0], 0), wrapped_handler)


class _StudioRequestHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server: FtrStudioHTTPServer

    def log_message(self, format: str, *args: Any) -> None:
        return

    def _send_json(self, code: int, payload: Any) -> None:
        raw = (json.dumps(payload, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def _send_text(self, code: int, body: str, content_type: str) -> None:
        raw = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def _send_file_range(
        self,
        file_path: Path,
        *,
        download_name: str | None = None,
        inline_name: str | None = None,
        mime: str | None = None,
    ) -> None:
        if not file_path.is_file():
            self._send_json(404, {"error": "File not found."})
            return
        size = file_path.stat().st_size
        ctype = (
            mime
            or _EXPORT_MIME_MAP.get(file_path.suffix.lower())
            or mimetypes.guess_type(str(file_path))[0]
            or "application/octet-stream"
        )
        range_hdr = self.headers.get("Range")
        start, end = 0, max(0, size - 1)
        status = 200
        if range_hdr and range_hdr.startswith("bytes="):
            spec = range_hdr[6:].split(",", 1)[0].strip()
            parts = spec.split("-", 1)
            try:
                if parts[0]:
                    start = int(parts[0])
                if parts[1]:
                    end = min(end, int(parts[1]))
                if start <= end < size:
                    status = 206
            except ValueError:
                start, end = 0, max(0, size - 1)

        length = max(0, end - start + 1) if size > 0 else 0
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(length))
        if status == 206:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        if download_name:
            safe_dl = re.sub(r'[^A-Za-z0-9._ -]+', "_", download_name)
            self.send_header("Content-Disposition", f'attachment; filename="{safe_dl}"')
        elif inline_name:
            safe_in = re.sub(r'[^A-Za-z0-9._ -]+', "_", inline_name)
            self.send_header("Content-Disposition", f'inline; filename="{safe_in}"')
        self.end_headers()

        if length <= 0:
            return
        with file_path.open("rb") as fh:
            fh.seek(start)
            rem = length
            while rem > 0:
                chunk = fh.read(min(65536, rem))
                if not chunk:
                    break
                self.wfile.write(chunk)
                rem -= len(chunk)

    def _read_json_body(self) -> dict[str, Any]:
        ln = int(self.headers.get("Content-Length") or "0")
        if ln <= 0:
            return {}
        raw = self.rfile.read(min(ln, 4 * 1024 * 1024)).decode("utf-8", errors="replace")
        parsed = json.loads(raw) if raw.strip() else {}
        return parsed if isinstance(parsed, dict) else {}

    def _check_auth(self) -> bool:
        cfg = load_hosting_config(self.server.state_dir)
        client_ip = (self.client_address[0] if self.client_address else "")
        if cfg["mode"] != "intranet":
            return True
        if client_ip in ("127.0.0.1", "::1"):
            return True
        tok = str(cfg.get("bearer_token") or "")
        auth = str(self.headers.get("Authorization") or "")
        if tok and auth.startswith("Bearer "):
            candidate = auth[7:].strip()
            if hmac.compare_digest(candidate, tok):
                return True
        self._send_json(401, {"error": "Bearer authentication required for LAN intranet access."})
        return False

    def do_GET(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        qs = urllib.parse.parse_qs(parsed.query)

        if path in ("/", "/index.html"):
            self._send_text(200, render_ftr_studio_html(), "text/html; charset=utf-8")
            return
        if path == "/manifest.webmanifest":
            self._send_json(200, build_manifest_json())
            return
        if path == "/sw.js":
            self._send_text(200, _SW_JS, "application/javascript; charset=utf-8")
            return
        if path.startswith("/assets/"):
            name = path[8:]
            if name in ALLOWED_ASSETS and (ASSETS_DIR / name).is_file():
                self._send_file_range(ASSETS_DIR / name, mime=ALLOWED_ASSETS[name])
                return
            self._send_json(404, {"error": "Asset not found."})
            return

        if not self._check_auth():
            return

        try:
            if path == "/api/v1/health":
                self._send_json(
                    200,
                    {
                        "status": "ok",
                        "service_id": SERVICE_ID,
                        "service_name": SERVICE_NAME,
                        "version": __version__,
                        "canonical_url": CANONICAL_URL,
                        "hosting": get_hosting_status(self.server.state_dir),
                        "vault_stats": self.server.vault.stats(),
                    },
                )
            elif path == "/api/v1/hosting":
                self._send_json(200, get_hosting_status(self.server.state_dir))
            elif path == "/api/v1/ecosystem":
                self._send_json(200, ecosystem_status())
            elif path == "/api/v1/app/status":
                self._send_json(200, find_installed_pwa_or_app(state_dir=self.server.state_dir))
            elif path == "/api/v1/policy":
                self._send_json(200, self.server.policy.summary())
            elif path == "/api/v1/vault/hearings":
                limit = int((qs.get("limit") or ["200"])[0])
                items = self.server.vault.list_hearings(limit=limit)
                self._send_json(200, {"status": "ok", "count": len(items), "hearings": items})
            elif path == "/api/v1/vault/search":
                q = (qs.get("q") or [""])[0]
                hits = self.server.vault.search_vault(q) if q.strip() else self.server.vault.list_hearings()
                self._send_json(200, {"status": "ok", "query": q, "count": len(hits), "results": hits})
            elif path.startswith("/api/v1/vault/hearing/"):
                hid = urllib.parse.unquote(path[len("/api/v1/vault/hearing/") :])
                self._send_json(200, load_hearing_studio_payload(self.server.vault, self.server.policy, hid))
            elif path.startswith("/api/v1/vault/audio/"):
                rest = path[len("/api/v1/vault/audio/") :]
                if "/channel/" in rest:
                    hid_raw, ch_raw = rest.split("/channel/", 1)
                    hid = urllib.parse.unquote(hid_raw)
                    ch_idx = int(ch_raw.strip("/"))
                    raw = self.server.vault.get_hearing_raw(hid)
                    if not raw:
                        self._send_json(404, {"error": "Hearing not found."})
                        return
                    stems = json.loads(raw.get("channel_stems_json") or "{}")
                    stem_entry = stems.get(str(ch_idx)) or stems.get(ch_idx)
                    stem_p = stem_entry.get("path") if isinstance(stem_entry, dict) else stem_entry
                    if not stem_p:
                        self._send_json(404, {"error": f"Channel stem {ch_idx} not found."})
                        return
                    stem_path = Path(str(stem_p))
                    dl = stem_path.name if (qs.get("download") or ["0"])[0] == "1" else None
                    self._send_file_range(stem_path, download_name=dl)
                    return
                hid = urllib.parse.unquote(rest.strip("/"))
                raw = self.server.vault.get_hearing_raw(hid)
                if not raw or not raw.get("audio_path"):
                    self._send_json(404, {"error": "Hearing audio not found."})
                    return
                dl = Path(raw["audio_path"]).name if (qs.get("download") or ["0"])[0] == "1" else None
                self._send_file_range(Path(raw["audio_path"]), download_name=dl)
            elif path.startswith("/api/v1/vault/export/"):
                rest = path[len("/api/v1/vault/export/") :]
                hid_raw, kind = rest.split("/", 1)
                hid = urllib.parse.unquote(hid_raw)
                raw = self.server.vault.get_hearing_raw(hid)
                if not raw:
                    self._send_json(404, {"error": "Hearing not found."})
                    return
                exports = discover_export_files(raw)
                ep = exports.get(kind.strip("/"))
                if not ep:
                    self._send_json(404, {"error": f"Export kind {kind!r} unavailable."})
                    return
                ep_path = Path(ep)
                preview_mode = (qs.get("preview") or [""])[0].strip().lower()
                if preview_mode == "html" and ep_path.suffix.lower() == ".docx":
                    self._send_text(200, render_docx_preview_html(ep_path), "text/html; charset=utf-8")
                    return
                is_dl = (qs.get("download") or ["0"])[0].strip().lower() in ("1", "true", "yes")
                if is_dl:
                    self._send_file_range(ep_path, download_name=ep_path.name)
                else:
                    self._send_file_range(ep_path, inline_name=ep_path.name)
            elif path.startswith("/api/v1/downloads/"):
                fname = Path(urllib.parse.unquote(path[len("/api/v1/downloads/") :])).name
                clip_dir = get_exports_dir() / "clips"
                cand = (clip_dir / fname).resolve()
                if cand.parent != clip_dir.resolve() or not cand.is_file():
                    self._send_json(404, {"error": "Clip not found."})
                    return
                self._send_file_range(cand, download_name=cand.name)
            elif path == "/api/v1/search-folders":
                self._send_json(200, {"status": "ok", "folders": self.server.vault.list_search_folders()})
            elif path == "/api/v1/scanner/roots":
                sf = [str(f.get("path") or "") for f in self.server.vault.list_search_folders() if f.get("path")]
                self._send_json(200, {"status": "ok", "roots": default_scan_roots(extra_folders=sf)})
            elif path.startswith("/api/v1/scanner/status/"):
                sid = urllib.parse.unquote(path.split("/api/v1/scanner/status/", 1)[1]).strip()
                with _SCAN_JOBS_LOCK:
                    job = _SCAN_JOBS.get(sid)
                    snap = {k: v for k, v in job.items() if k != "_cancel"} if job else {}
                if not snap:
                    self._send_json(404, {"error": f"Unknown scan job: {sid}"})
                    return
                if snap.get("state") == "running":
                    snap["elapsed_seconds"] = round(time.time() - float(snap.get("started_at") or time.time()), 1)
                self._send_json(200, snap)
            elif path == "/api/v1/watcher":
                self._send_json(200, {"status": "ok", **self.server.watcher.status(), "rules": self.server.watcher.list_rules()})
            elif path.startswith("/api/v1/transcribe/status/"):
                jid = urllib.parse.unquote(path.split("/api/v1/transcribe/status/", 1)[1]).strip()
                with _TX_JOBS_LOCK:
                    job = dict(_TX_JOBS.get(jid) or {})
                if not job:
                    self._send_json(404, {"error": f"Unknown transcription job: {jid}"})
                    return
                if job.get("state") == "running":
                    job["elapsed_seconds"] = round(time.time() - float(job.get("started_at") or time.time()), 1)
                self._send_json(200, job)
            else:
                self._send_json(404, {"error": f"Unknown GET endpoint: {path}"})
        except PermissionError as exc:
            self._send_json(403, {"error": str(exc)})
        except LookupError as exc:
            self._send_json(404, {"error": str(exc)})
        except Exception as exc:
            self._send_json(500, {"error": str(exc)})

    def do_POST(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        if not self._check_auth():
            return
        try:
            body = self._read_json_body()
            if path == "/api/v1/hosting":
                mode = str(body.get("mode") or "local_only")
                self._send_json(200, set_hosting_mode(mode, rotate_token=bool(body.get("rotate_token", False)), state_dir=self.server.state_dir))
            elif path == "/api/v1/app/install":
                res = install_local_desktop_app(
                    state_dir=self.server.state_dir,
                    create_desktop_shortcut=bool(body.get("create_desktop_shortcut", True)),
                )
                self._send_json(200, res)
            elif path == "/api/v1/app/dismiss-install":
                self._send_json(200, dismiss_app_install(state_dir=self.server.state_dir))
            elif path == "/api/v1/app/open":
                res = open_dashboard_window(state_dir=self.server.state_dir, allow_delegate=bool(body.get("allow_delegate", True)))
                self._send_json(200, res)
            elif path == "/api/v1/vault/import":
                src = str(body.get("source_path") or "").strip()
                if not src:
                    self._send_json(400, {"error": "source_path is required."})
                    return
                res = self.server.vault.import_ftr_source(
                    src,
                    title=body.get("title"),
                    case_number=body.get("case_number"),
                    department=body.get("department"),
                    judge=body.get("judge"),
                    labels=body.get("labels"),
                    notes=body.get("notes"),
                    extract_channels=bool(body.get("extract_channels", True)),
                    resource_profile=str(body.get("resource_profile") or "balanced"),
                )
                self._send_json(200, res)
            elif path.startswith("/api/v1/vault/clip/"):
                hid = urllib.parse.unquote(path[len("/api/v1/vault/clip/") :])
                raw = self.server.vault.get_hearing_raw(hid)
                if not raw:
                    raise LookupError(f"Hearing {hid!r} not found.")
                pub = self.server.vault.get_hearing(hid) or {}
                ch_idx = body.get("channel_index")
                stems = pub.get("channel_stems") or {}
                stem_entry = stems.get(str(ch_idx)) if ch_idx is not None else None
                stem_p = stem_entry.get("path") if isinstance(stem_entry, dict) else stem_entry
                src_audio = stem_p or raw.get("audio_path")
                s_sec = resolve_time_or_wallclock(
                    body.get("start_time", 0),
                    hearing_start_iso=str(raw.get("wall_clock_start") or ""),
                    duration_seconds=float(raw.get("duration_seconds") or 0.0),
                )
                e_sec = resolve_time_or_wallclock(
                    body.get("end_time", s_sec + 15),
                    hearing_start_iso=str(raw.get("wall_clock_start") or ""),
                    duration_seconds=float(raw.get("duration_seconds") or 0.0),
                )
                fmt = str(body.get("output_format") or "mp3").lower().lstrip(".")
                clip_dir = get_exports_dir() / "clips"
                clip_dir.mkdir(parents=True, exist_ok=True)
                fname = f"clip_{hid[:10]}_{int(s_sec)}s_{int(e_sec)}s.{fmt}"
                clip_res = extract_clip(
                    src_audio,
                    start_seconds=s_sec,
                    end_seconds=e_sec,
                    output_path=clip_dir / fname,
                    output_format=fmt,
                    normalize=bool(body.get("normalize", False)),
                )
                out_p = Path(clip_res["output_path"])
                self._send_json(
                    200,
                    {
                        "status": "ok",
                        "filename": out_p.name,
                        "download_url": f"/api/v1/downloads/{urllib.parse.quote(out_p.name)}",
                        **clip_res,
                    },
                )
            elif path == "/api/v1/inspect":
                src = str(body.get("source_path") or "").strip()
                if not src:
                    self._send_json(400, {"error": "source_path is required."})
                    return
                res = discover_ftr_session(
                    src,
                    measure_channels=bool(body.get("measure_channels", True)),
                    resource_profile=str(body.get("resource_profile") or "balanced"),
                )
                self._send_json(200, res)
            elif path == "/api/v1/convert":
                src = str(body.get("source_path") or "").strip()
                if not src:
                    self._send_json(400, {"error": "source_path is required."})
                    return
                res = convert_ftr_source(
                    src,
                    output_dir=body.get("output_dir"),
                    output_format=str(body.get("output_format") or "wav"),
                    separate_channels=bool(body.get("separate_channels", False)),
                    also_create_mix=bool(body.get("also_create_mix", True)),
                    channels=body.get("channels"),
                    include_silent_channels=bool(body.get("include_silent_channels", False)),
                    mono=bool(body.get("mono", False)),
                    normalize=bool(body.get("normalize", True)),
                    sample_rate=body.get("sample_rate"),
                    start_time=body.get("start_time"),
                    end_time=body.get("end_time"),
                    resource_profile=str(body.get("resource_profile") or "balanced"),
                )
                self._send_json(200, res)
            elif path == "/api/v1/transcribe":
                hid = str(body.get("hearing_id") or "").strip()
                tx_kwargs = dict(
                    channel_mode=str(body.get("channel_mode") or "smart_best"),
                    profile=str(body.get("profile") or "dual"),
                    precision=str(body.get("precision") or "auto"),
                    language=str(body.get("language") or "en"),
                    enable_whisper=bool(body.get("enable_whisper", False)),
                    roster=body.get("roster"),
                    resource_profile=str(body.get("resource_profile") or "balanced"),
                )
                if bool(body.get("async", False)):
                    jid = f"tx_{secrets.token_hex(6)}"
                    with _TX_JOBS_LOCK:
                        _TX_JOBS[jid] = {
                            "job_id": jid,
                            "hearing_id": hid,
                            "state": "running",
                            "started_at": time.time(),
                            "elapsed_seconds": 0.0,
                            "result": None,
                            "error": None,
                        }

                    def _bg_transcribe(job_id: str, hearing_id: str, kw: dict[str, Any]) -> None:
                        try:
                            out = transcribe_vault_hearing(self.server.vault, self.server.policy, hearing_id, **kw)
                            with _TX_JOBS_LOCK:
                                _TX_JOBS[job_id]["state"] = "done"
                                _TX_JOBS[job_id]["elapsed_seconds"] = round(
                                    time.time() - float(_TX_JOBS[job_id]["started_at"]), 1
                                )
                                _TX_JOBS[job_id]["result"] = out
                        except Exception as exc:
                            with _TX_JOBS_LOCK:
                                _TX_JOBS[job_id]["state"] = "error"
                                _TX_JOBS[job_id]["elapsed_seconds"] = round(
                                    time.time() - float(_TX_JOBS[job_id]["started_at"]), 1
                                )
                                _TX_JOBS[job_id]["error"] = str(exc)

                    threading.Thread(target=_bg_transcribe, args=(jid, hid, tx_kwargs), daemon=True).start()
                    self._send_json(202, {"status": "accepted", "job_id": jid, "hearing_id": hid, "state": "running"})
                else:
                    res = transcribe_vault_hearing(self.server.vault, self.server.policy, hid, **tx_kwargs)
                    self._send_json(200, res)
            elif path == "/api/v1/analyze":
                hid = str(body.get("hearing_id") or "").strip()
                self._send_json(200, analyze_hearing(self.server.vault, self.server.policy, hid))
            elif path == "/api/v1/transcript/edit":
                res = edit_and_sync_transcript(
                    self.server.vault,
                    self.server.policy,
                    str(body.get("hearing_id") or ""),
                    turn_edits=body.get("turn_edits"),
                    find_text=body.get("find_text"),
                    replace_text=body.get("replace_text"),
                    case_sensitive=bool(body.get("case_sensitive", False)),
                    whole_word=bool(body.get("whole_word", False)),
                    rename_speaker_from=body.get("rename_speaker_from"),
                    rename_speaker_to=body.get("rename_speaker_to"),
                    reason=str(body.get("reason") or "FTR Studio edit"),
                )
                self._send_json(200, res)
            elif path == "/api/v1/transcript/reset":
                self._send_json(200, reset_transcript_to_original(self.server.vault, self.server.policy, str(body.get("hearing_id") or "")))
            elif path == "/api/v1/transcript/reanalyze":
                self._send_json(200, reanalyze_speakers_in_transcript(self.server.vault, self.server.policy, str(body.get("hearing_id") or "")))
            elif path == "/api/v1/transcript/answer-question":
                res = answer_verification_question(
                    self.server.vault,
                    self.server.policy,
                    str(body.get("hearing_id") or ""),
                    question_id=str(body.get("question_id") or ""),
                    kind=str(body.get("kind") or ""),
                    answer=str(body.get("answer") or ""),
                    target_speaker=str(body.get("target_speaker") or ""),
                    find_text=str(body.get("find_text") or ""),
                    dismiss=bool(body.get("dismiss", False)),
                )
                self._send_json(200, res)
            elif path == "/api/v1/transcript/ai-modify":
                res = ai_modify_transcript(
                    self.server.vault,
                    self.server.policy,
                    str(body.get("hearing_id") or ""),
                    instruction=str(body.get("instruction") or ""),
                    apply=bool(body.get("apply", False)),
                    provided_plan=body.get("plan"),
                )
                self._send_json(200, res)
            elif path == "/api/v1/transcript/import":
                res = import_external_transcript(
                    self.server.vault,
                    self.server.policy,
                    str(body.get("hearing_id") or ""),
                    str(body.get("source_path") or ""),
                )
                self._send_json(200, res)
            elif path == "/api/v1/search-folders":
                res = self.server.vault.add_search_folder(
                    str(body.get("folder_path") or ""), name=body.get("name"), priority=int(body.get("priority") or 10)
                )
                self._send_json(200, res)
            elif path == "/api/v1/scanner/start":
                req_roots = [str(x).strip() for x in (body.get("roots") or []) if str(x).strip()]
                if not req_roots:
                    sf = [str(f.get("path") or "") for f in self.server.vault.list_search_folders() if f.get("path")]
                    req_roots = [r["path"] for r in default_scan_roots(extra_folders=sf)]
                query = str(body.get("query") or "").strip()
                include_zips = bool(body.get("include_zips", True))
                include_ftr_audio = bool(body.get("include_ftr_audio", True))
                max_depth = max(1, min(14, int(body.get("max_depth") or 8)))
                existing = {
                    str(h.get("source_path") or "")
                    for h in self.server.vault.list_hearings(limit=2000)
                    if h.get("source_path")
                }
                sid = f"scan_{secrets.token_hex(6)}"
                cancel_ev = threading.Event()
                with _SCAN_JOBS_LOCK:
                    _SCAN_JOBS[sid] = {
                        "scan_id": sid,
                        "state": "running",
                        "started_at": time.time(),
                        "elapsed_seconds": 0.0,
                        "dirs_scanned": 0,
                        "files_checked": 0,
                        "sessions_found": 0,
                        "current_dir": "",
                        "result": None,
                        "error": None,
                        "_cancel": cancel_ev,
                    }

                def _bg_scan(scan_id: str) -> None:
                    def _on_prog(p: dict[str, Any]) -> None:
                        with _SCAN_JOBS_LOCK:
                            j = _SCAN_JOBS.get(scan_id)
                            if j:
                                j["dirs_scanned"] = p.get("dirs_scanned", 0)
                                j["files_checked"] = p.get("files_checked", 0)
                                j["sessions_found"] = p.get("sessions_found", 0)
                                j["current_dir"] = p.get("current_dir", "")

                    try:
                        out = scan_for_ftr_recordings(
                            req_roots,
                            query=query,
                            max_depth=max_depth,
                            include_zips=include_zips,
                            include_ftr_audio=include_ftr_audio,
                            existing_source_paths=existing,
                            progress_cb=_on_prog,
                            cancel_event=cancel_ev,
                        )
                        with _SCAN_JOBS_LOCK:
                            j = _SCAN_JOBS[scan_id]
                            j["state"] = "cancelled" if out.get("status") == "cancelled" else "done"
                            j["elapsed_seconds"] = round(time.time() - float(j["started_at"]), 1)
                            j["dirs_scanned"] = out.get("dirs_scanned", 0)
                            j["files_checked"] = out.get("files_checked", 0)
                            j["sessions_found"] = out.get("session_count", 0)
                            j["result"] = out
                    except Exception as exc:
                        with _SCAN_JOBS_LOCK:
                            j = _SCAN_JOBS[scan_id]
                            j["state"] = "error"
                            j["elapsed_seconds"] = round(time.time() - float(j["started_at"]), 1)
                            j["error"] = str(exc)

                threading.Thread(target=_bg_scan, args=(sid,), daemon=True).start()
                self._send_json(202, {"status": "accepted", "scan_id": sid, "state": "running", "roots": req_roots})
            elif path == "/api/v1/scanner/cancel":
                sid = str(body.get("scan_id") or "").strip()
                with _SCAN_JOBS_LOCK:
                    j = _SCAN_JOBS.get(sid)
                    if j and j.get("_cancel"):
                        j["_cancel"].set()
                self._send_json(200, {"status": "ok", "scan_id": sid})
            elif path == "/api/v1/search-folders/scan":
                fp = str(body.get("folder_path") or "").strip()
                res = scan_ftr_search_folder(fp) if fp else self.server.watcher.run_once(dry_run=True)
                self._send_json(200, res)
            elif path == "/api/v1/watcher/rules":
                rule = self.server.watcher.add_rule(
                    name=str(body.get("name") or ""),
                    events=list(body.get("events") or ["session_added"]),
                    actions=list(body.get("actions") or ["import"]),
                    location_filter=str(body.get("location_filter") or ""),
                    output_format=str(body.get("output_format") or "wav"),
                )
                self._send_json(200, rule)
            elif path == "/api/v1/watcher/run":
                self._send_json(200, self.server.watcher.run_once(folder_path=body.get("folder_path"), dry_run=bool(body.get("dry_run", False))))
            else:
                self._send_json(404, {"error": f"Unknown POST endpoint: {path}"})
        except PermissionError as exc:
            self._send_json(403, {"error": str(exc)})
        except LookupError as exc:
            self._send_json(404, {"error": str(exc)})
        except Exception as exc:
            self._send_json(400, {"error": str(exc)})

    def do_PATCH(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        if not self._check_auth():
            return
        try:
            body = self._read_json_body()
            if parsed.path.startswith("/api/v1/vault/hearing/"):
                hid = urllib.parse.unquote(parsed.path[len("/api/v1/vault/hearing/") :])
                res = self.server.vault.update_hearing_metadata(
                    hid,
                    title=body.get("title"),
                    case_number=body.get("case_number"),
                    department=body.get("department"),
                    judge=body.get("judge"),
                    notes=body.get("notes"),
                    labels=body.get("labels"),
                    channels=body.get("channels"),
                )
                self._send_json(200, res)
                return
            self._send_json(404, {"error": f"Unknown PATCH endpoint: {parsed.path}"})
        except Exception as exc:
            self._send_json(400, {"error": str(exc)})


def start_hosting_server(
    *,
    host: str | None = None,
    port: int | None = None,
    state_dir: Path | str | None = None,
    background: bool = True,
    register_server_manager: bool = True,
) -> dict[str, Any]:
    sdir = get_state_dir(state_dir)
    cfg = load_hosting_config(sdir)
    bind_host = host or cfg["host"]
    bind_port = int(cfg["port"] if port is None else port)

    apply_current_process_identity(SERVICE_ID, SERVICE_NAME)

    with _SERVER_LOCK:
        if _RUNNING_SERVER.get("httpd") is not None:
            return get_hosting_status(sdir)
        httpd = FtrStudioHTTPServer((bind_host, bind_port), state_dir=sdir)
        actual_port = int(httpd.server_address[1])
        _RUNNING_SERVER.update({"httpd": httpd, "port": actual_port, "host": bind_host})

    if register_server_manager:
        register_async(port=actual_port, pid=os.getpid())

    if background:
        th = threading.Thread(target=httpd.serve_forever, daemon=True, name="roshi-ftr-http")
        th.start()
        _RUNNING_SERVER["thread"] = th
        return get_hosting_status(sdir)

    try:
        httpd.serve_forever()
    finally:
        httpd.server_close()
        with _SERVER_LOCK:
            _RUNNING_SERVER["httpd"] = None
    return get_hosting_status(sdir)


def stop_hosting_server() -> dict[str, Any]:
    with _SERVER_LOCK:
        httpd = _RUNNING_SERVER.get("httpd")
        if httpd is not None:
            httpd.shutdown()
            httpd.server_close()
            _RUNNING_SERVER["httpd"] = None
            _RUNNING_SERVER["thread"] = None
    return get_hosting_status()


def start_detached_hosting_process(*, port: int = DEFAULT_PORT, state_dir: Path | str | None = None) -> dict[str, Any]:
    sdir = get_state_dir(state_dir)
    venv_dir = Path(sys.executable).resolve().parent.parent
    exe_path, extra_env = ensure_branded_launcher(
        plugin_id=SERVICE_ID,
        display_name=SERVICE_NAME,
        venv_dir=venv_dir,
        logo_png_path=ASSETS_DIR / "logo.png",
        version=__version__,
    )
    env = os.environ.copy()
    env.update(extra_env)
    env["PYTHONPATH"] = str(REPO_ROOT) + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    cmd = [str(exe_path), "-m", "ftr_mcp.cli", "dashboard", "--host", "127.0.0.1", "--port", str(int(port))]
    kw: dict[str, Any] = {"env": env, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL, "stdin": subprocess.DEVNULL}
    if sys.platform == "win32":
        kw["creationflags"] = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) | getattr(subprocess, "DETACHED_PROCESS", 0)
    else:
        kw["start_new_session"] = True
    proc = subprocess.Popen(cmd, **kw)
    for _ in range(30):
        time.sleep(0.15)
        try:
            with socket.create_connection(("127.0.0.1", int(port)), timeout=0.25):
                return {"status": "started", "pid": proc.pid, "port": int(port), "canonical_url": CANONICAL_URL}
        except OSError:
            continue
    return {"status": "starting", "pid": proc.pid, "port": int(port), "canonical_url": CANONICAL_URL}
