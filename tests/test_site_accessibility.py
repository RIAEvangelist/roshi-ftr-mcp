"""WAI-ARIA, skip-link, keyboard focus & auto-locale tests for site/ and Studio HTML."""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

from ftr_mcp.dashboard_studio import render_ftr_studio_html

SITE_PAGES = (
    "index.html",
    "player.html",
    "converter.html",
    "transcription.html",
    "tools.html",
    "privacy.html",
)


def test_site_html_wai_aria_and_skip_links() -> None:
    repo = Path(__file__).resolve().parent.parent
    site_dir = repo / "site"
    css = (site_dir / "styles.css").read_text(encoding="utf-8")
    assert ".skip-link" in css
    assert ":focus-visible" in css
    assert ".sr-only" in css

    for page in SITE_PAGES:
        html = (site_dir / page).read_text(encoding="utf-8")
        assert '<html lang="en">' in html, page
        assert 'class="skip-link" href="#main-content"' in html, page
        assert "<header>" in html, page
        assert '<nav class="nav" aria-label="Primary">' in html, page
        assert '<main id="main-content" class="container" tabindex="-1">' in html, page
        for key in (
            "skip_to_content",
            "nav_overview",
            "nav_player",
            "nav_converter",
            "nav_transcription",
            "nav_tools",
            "nav_privacy",
        ):
            assert f'data-i18n="{key}"' in html, f"{page} missing {key}"


def test_site_app_js_auto_locale_and_zero_inner_html(tmp_path: Path) -> None:
    repo = Path(__file__).resolve().parent.parent
    app_js = repo / "site" / "app.js"
    js_text = app_js.read_text(encoding="utf-8")
    assert "innerHTML" not in js_text
    assert "navigator.languages" in js_text
    assert "Intl.Locale" in js_text
    assert 'aria-live' in js_text

    chk = subprocess.run(["node", "--check", str(app_js)], capture_output=True, text=True)
    assert chk.returncode == 0, chk.stderr

    probe_js = tmp_path / "probe_i18n.mjs"
    probe_js.write_text(
        f"""
import assert from 'node:assert/strict';
import {{ readFileSync }} from 'node:fs';
import vm from 'node:vm';

const code = readFileSync({json.dumps(str(app_js))}, 'utf8');
const ctx = {{ globalThis: {{}}, URLSearchParams, Intl }};
ctx.globalThis = ctx;
vm.runInNewContext(code, ctx);
const api = ctx.RoshiFtrSiteI18n;
assert.equal(api.SUPPORTED_LOCALES.length, 10);
assert.equal(api.resolveInitialLocale({{ search: '?lang=es-MX', navigatorLanguages: ['fr-FR'] }}), 'es');
assert.equal(api.resolveInitialLocale({{ search: '', storageLang: 'ar-EG', navigatorLanguages: ['en-US'] }}), 'ar');
assert.equal(api.resolveInitialLocale({{ search: '', storageLang: '', navigatorLanguages: ['ja-JP', 'en-US'] }}), 'ja');
assert.equal(api.resolveInitialLocale({{ search: '?lang=zz-INVALID', navigatorLanguages: ['pt-BR'] }}), 'pt');
assert.equal(api.resolveInitialLocale({{ search: '', navigatorLanguages: ['xx-UNKNOWN'] }}), 'en');
print('OK');
""".replace("print('OK');", "console.log('OK');"),
        encoding="utf-8",
    )
    run = subprocess.run(["node", str(probe_js)], capture_output=True, text=True)
    assert run.returncode == 0, run.stderr
    assert "OK" in run.stdout


def test_studio_html_skip_link_aria_and_locale_sync(tmp_path: Path) -> None:
    html = render_ftr_studio_html()
    assert 'class="skip-link" href="#main-content"' in html
    assert '<main id="main-content" class="studio-pane" tabindex="-1">' in html
    assert 'aria-current="page"' in html
    assert "syncStudioDocumentLocale" in html
    assert ":focus-visible" in html
    scripts = re.findall(r"<script>(.*?)</script>", html, re.S)
    assert len(scripts) >= 1
    for idx, src in enumerate(scripts):
        p = tmp_path / f"studio_{idx}.js"
        p.write_text(src, encoding="utf-8")
        proc = subprocess.run(["node", "--check", str(p)], capture_output=True, text=True)
        assert proc.returncode == 0, proc.stderr
