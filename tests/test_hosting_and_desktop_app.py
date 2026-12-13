"""HTTP Server, Range Streaming (mix + isolated channel stems), Desktop App PWA & LAN Bearer tests."""

from __future__ import annotations

import json
import re
import subprocess
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from ftr_mcp.desktop_app import _candidate_match_keys, build_manifest_json
from ftr_mcp.hosting import load_hosting_config, manage_hosting_action, start_hosting_server, stop_hosting_server


def _req(url: str, *, method: str = "GET", body: dict | None = None, headers: dict | None = None) -> tuple[int, dict, bytes]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    hdrs = dict(headers or {})
    if data is not None:
        hdrs.setdefault("Content-Type", "application/json")
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    try:
        with opener.open(req, timeout=15.0) as resp:
            return resp.status, dict(resp.headers), resp.read()
    except urllib.error.HTTPError as err:
        return err.code, dict(err.headers), err.read()


def test_desktop_app_keys_no_short_false_positives() -> None:
    keys = _candidate_match_keys("Roshi's FTR Studio", "Roshi FTR", "roshi.ftr.local")
    assert all(len(k) >= 7 for k in keys)
    assert "ftr" not in keys
    assert build_manifest_json()["id"] == "https://roshi.ftr.local/"


def test_studio_http_server_and_js_syntax(synthetic_ftr_session: Path, tmp_path: Path) -> None:
    st = start_hosting_server(host="127.0.0.1", port=0, background=True, register_server_manager=False)
    port = int(st["port"])
    base = f"http://127.0.0.1:{port}"
    try:
        code, _hdrs, health_raw = _req(f"{base}/api/v1/health")
        assert code == 200
        assert json.loads(health_raw)["canonical_url"] == "https://roshi.ftr.local/"

        # Rendered HTML & inline JS node --check
        code, _hdrs, html_raw = _req(f"{base}/")
        assert code == 200
        html_str = html_raw.decode("utf-8")
        assert "mokugyo.png" in html_str
        scripts = re.findall(r"<script>(.*?)</script>", html_str, re.S)
        assert len(scripts) >= 1
        for i, js in enumerate(scripts):
            jsp = tmp_path / f"check_{i}.js"
            jsp.write_text(js, encoding="utf-8")
            proc = subprocess.run(["node", "--check", str(jsp)], capture_output=True, text=True)
            assert proc.returncode == 0, proc.stderr

        # Assets & PWA manifest
        for path in ("/manifest.webmanifest", "/sw.js", "/assets/logo.png", "/assets/mokugyo.png"):
            c, _, _ = _req(f"{base}{path}")
            assert c == 200, path

        # Import FTR session via HTTP API and test Range 206 streaming on mix + channel 1
        c, _, imp_raw = _req(
            f"{base}/api/v1/vault/import",
            method="POST",
            body={"source_path": str(synthetic_ftr_session), "extract_channels": True},
        )
        assert c == 200
        hid = json.loads(imp_raw)["hearing_id"]

        c, _, studio_raw = _req(f"{base}/api/v1/vault/hearing/{hid}")
        assert c == 200
        studio = json.loads(studio_raw)
        assert len(studio["channels"]) == 4

        c_rng, h_rng, b_rng = _req(f"{base}/api/v1/vault/audio/{hid}", headers={"Range": "bytes=0-127"})
        assert c_rng == 206
        assert len(b_rng) == 128

        c_ch, _, b_ch = _req(f"{base}/api/v1/vault/audio/{hid}/channel/1", headers={"Range": "bytes=0-63"})
        assert c_ch == 206
        assert len(b_ch) == 64

        # Clip export
        c_clip, _, clip_raw = _req(
            f"{base}/api/v1/vault/clip/{hid}",
            method="POST",
            body={"start_time": "0", "end_time": "1.2", "output_format": "mp3", "channel_index": 1},
        )
        assert c_clip == 200
        dl_url = json.loads(clip_raw)["download_url"]
        c_dl, _, b_dl = _req(f"{base}{dl_url}")
        assert c_dl == 200 and len(b_dl) > 100
    finally:
        stop_hosting_server()


def test_hosting_intranet_bearer_token() -> None:
    st = manage_hosting_action("enable_intranet")
    assert st["mode"] == "intranet"
    assert st["token_configured"] is True
    cfg = load_hosting_config()
    assert len(cfg["bearer_token"]) >= 20
    st2 = manage_hosting_action("disable_intranet")
    assert st2["mode"] == "local_only"


def test_docx_preview_html_and_shattered_turn_stitching(tmp_path: Path) -> None:
    import zipfile

    from ftr_mcp.hosting import render_docx_preview_html
    from ftr_mcp.transcription_bridge import _stitch_shattered_turns

    docx_p = tmp_path / "sample_COURT.docx"
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        "<w:body><w:p><w:r><w:t>COURT TRANSCRIPT WORKING DRAFT &lt;test&gt;</w:t></w:r></w:p></w:body>"
        "</w:document>"
    )
    with zipfile.ZipFile(docx_p, "w") as zf:
        zf.writestr("word/document.xml", xml)
    html_out = render_docx_preview_html(docx_p)
    assert "COURT TRANSCRIPT WORKING DRAFT" in html_out
    assert "&lt;test&gt;" in html_out

    shattered = [
        {"turn_id": "T0001", "cluster_id": "D1", "speaker": "THE COURT", "start_ms": 0, "end_ms": 800, "text": "Good", "channel_index": 8, "channel_margin_db": 10.0},
        {"turn_id": "T0002", "cluster_id": "D2", "speaker": "COUNSEL", "start_ms": 820, "end_ms": 2000, "text": "morning to all. I see Mr.", "channel_index": 8, "channel_margin_db": 10.0},
        {"turn_id": "T0003", "cluster_id": "D1", "speaker": "THE COURT", "start_ms": 2100, "end_ms": 5000, "text": "Smith is present in court today.", "channel_index": 8, "channel_margin_db": 10.0},
    ]
    stitched = _stitch_shattered_turns(shattered)
    assert len(stitched) == 1
    assert stitched[0]["text"] == "Good morning to all. I see Mr. Smith is present in court today."
    assert stitched[0]["speaker"] == "THE COURT"
