"""Interactive FTR Player Studio & Courtroom Transcription Workbench HTML/CSS/JS UI.

Served at canonical `https://roshi.ftr.local/` with:
  - 58px Sanctuary icon rail + 3-column resizable/minimizable Studio grid (`100dvh`, zero outer scroll)
  - Theater Mode (`T`), Immersive Fullscreen (`F` + `fullscreenchange`), Compact FTR Monitor toggle
  - Authentic 1-8+ Channel FTR Web Audio Mixer (`Solo`, `Mute`, `Gain 0-200%`, live VU meters,
    Stereo Spatial vs Mono mix, `Ctrl+1..8` / `Ctrl+0`, master volume, `0.5x-2.0x` pitch-preserved speed)
  - Clickable courtroom wall-clock (`TUTC`/`TLOC`) + elapsed clock + canvas waveform with session
    break ticks, clerk log-note markers, and Range In/Out clip export
  - Synchronized click-to-jump Transcript Turns + 28-Line Court Record Preview + inline edits,
    AI Modify, Find & Replace, Rename Speaker, Highlight-to-Listen, and Unsure Speaker Review
  - Native FTR Converter & Channel Splitter view, FTR Search Folders & Watch Automation, Policy view,
    Hosting/LAN Bearer toggle view, and Zen Mokugyo & Mallet Loader (`mokugyo.png`/`mokugyo-mallet.png`)
"""

from __future__ import annotations

import html as _html

from . import CANONICAL_URL, SERVICE_BLURB, SERVICE_NAME, __version__
from .desktop_app import render_app_install_widget

_STUDIO_CSS = r"""
  :root {
    --bg: #08101c;
    --panel: rgba(15, 27, 46, 0.94);
    --panel-solid: #0f1b2e;
    --card: #132238;
    --card-hover: #182c48;
    --line: rgba(148, 163, 184, 0.16);
    --line-strong: rgba(212, 168, 83, 0.34);
    --gold: #d4a853;
    --gold-bright: #fde68a;
    --cyan: #38bdf8;
    --green: #34d399;
    --amber: #f59e0b;
    --red: #f87171;
    --ink: #e6eef8;
    --muted: #93a7c2;
    --mono: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
    --sans: "Segoe UI", system-ui, -apple-system, sans-serif;
    --left-pane-w: 296px;
    --right-pane-w: 318px;
  }

  * { box-sizing: border-box; }
  html, body { height: 100%; margin: 0; color-scheme: dark; }
  body {
    font-family: var(--sans);
    background:
      radial-gradient(ellipse at 18% 8%, rgba(56, 189, 248, 0.08), transparent 46%),
      radial-gradient(ellipse at 85% 92%, rgba(212, 168, 83, 0.07), transparent 45%),
      var(--bg);
    color: var(--ink);
    overflow: hidden;
  }

  * { scrollbar-width: thin; scrollbar-color: rgba(147, 167, 194, 0.32) transparent; }
  @supports not (scrollbar-color: auto) {
    *::-webkit-scrollbar { width: 8px; height: 8px; }
    *::-webkit-scrollbar-thumb { background: rgba(147, 167, 194, 0.28); border-radius: 999px; }
  }

  button, input, select, textarea { font-family: inherit; color: inherit; }
  button {
    cursor: pointer; border: 1px solid var(--line); background: rgba(19, 34, 56, 0.85);
    border-radius: 8px; padding: 6px 11px; font-size: 0.81rem; font-weight: 600;
    transition: border-color 120ms, background 120ms, transform 80ms; min-height: 28px;
  }
  button:hover:not(:disabled) { border-color: rgba(56, 189, 248, 0.55); background: rgba(26, 48, 78, 0.95); }
  button:focus-visible, input:focus-visible, select:focus-visible, [tabindex]:focus-visible, a:focus-visible {
    outline: 2px solid var(--cyan); outline-offset: 2px;
  }
  .skip-link {
    position: absolute; top: -48px; inset-inline-start: 14px; z-index: 200;
    padding: 7px 14px; border-radius: 8px; background: var(--gold-bright);
    color: #060d18; font-weight: 700; font-size: 0.85rem; text-decoration: none;
    box-shadow: 0 4px 16px rgba(0, 0, 0, 0.5); transition: top 120ms ease;
  }
  .skip-link:focus, .skip-link:focus-visible { top: 10px; }
  button:disabled { opacity: 0.45; cursor: not-allowed; }
  button.primary {
    background: linear-gradient(135deg, rgba(212, 168, 83, 0.22), rgba(56, 189, 248, 0.16));
    border-color: rgba(212, 168, 83, 0.65); color: var(--gold-bright);
  }
  button.primary:hover:not(:disabled) { border-color: var(--gold-bright); }
  button.sm { padding: 4px 8px; font-size: 0.76rem; min-height: 26px; }
  button.active, button[aria-pressed="true"] {
    border-color: var(--cyan); background: rgba(56, 189, 248, 0.18); color: #fff;
  }

  .app-shell { display: flex; height: 100dvh; width: 100vw; overflow: hidden; }

  /* 58px Sanctuary Icon Rail */
  .icon-rail {
    width: 58px; flex: 0 0 58px; display: flex; flex-direction: column; align-items: center;
    padding: 10px 6px; gap: 8px; background: rgba(6, 12, 22, 0.96);
    border-right: 1px solid var(--line); z-index: 20;
  }
  .rail-brand {
    width: 40px; height: 40px; border-radius: 10px; display: flex; align-items: center;
    justify-content: center; margin-bottom: 4px; background: rgba(19, 34, 56, 0.7);
    border: 1px solid rgba(212, 168, 83, 0.32);
  }
  .rail-brand img { width: 32px; height: 32px; object-fit: contain; }
  .rail-btn {
    width: 42px; height: 42px; padding: 0; border-radius: 10px; display: flex; flex-direction: column;
    align-items: center; justify-content: center; gap: 2px; border: 1px solid transparent;
    background: transparent; color: var(--muted); font-size: 0.60rem; font-weight: 700;
  }
  .rail-btn span.ico { font-size: 1.05rem; line-height: 1; }
  .rail-btn:hover { background: rgba(56, 189, 248, 0.1); color: var(--ink); border-color: transparent; }
  .rail-btn.active { background: rgba(212, 168, 83, 0.16); color: var(--gold-bright); border-color: rgba(212, 168, 83, 0.45); }
  .rail-spacer { flex: 1; }
  .rail-dot { width: 8px; height: 8px; border-radius: 50%; background: var(--green); box-shadow: 0 0 8px var(--green); }

  .main-stage { flex: 1 1 auto; min-width: 0; min-height: 0; display: flex; flex-direction: column; overflow: hidden; }
  .view-panel { display: none; flex: 1 1 auto; min-height: 0; flex-direction: column; overflow: hidden; }
  .view-panel.active { display: flex; }

  /* Workspace Header Bar */
  .studio-topbar {
    flex: 0 0 auto; display: flex; align-items: center; justify-content: space-between;
    gap: 10px; padding: 7px 14px; border-bottom: 1px solid var(--line);
    background: rgba(11, 21, 36, 0.94); min-height: 44px;
  }
  .topbar-left { display: flex; align-items: center; gap: 10px; min-width: 0; flex: 1; }
  .topbar-title { font-size: 0.95rem; font-weight: 700; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; max-width: 420px; }
  .pill {
    display: inline-flex; align-items: center; gap: 5px; padding: 2px 8px; border-radius: 999px;
    font-size: 0.72rem; font-weight: 600; border: 1px solid var(--line); background: rgba(19, 34, 56, 0.8);
    color: var(--muted); white-space: nowrap;
  }
  .pill.gold { border-color: rgba(212, 168, 83, 0.45); color: var(--gold-bright); background: rgba(212, 168, 83, 0.12); }
  .pill.cyan { border-color: rgba(56, 189, 248, 0.45); color: #bae6fd; background: rgba(56, 189, 248, 0.12); }
  .pill.green { border-color: rgba(52, 211, 153, 0.45); color: #a7f3d0; background: rgba(52, 211, 153, 0.12); }
  .pill.red { border-color: rgba(248, 113, 113, 0.55); color: #fecaca; background: rgba(248, 113, 113, 0.14); }
  .topbar-controls { display: flex; align-items: center; gap: 6px; flex-wrap: nowrap; }

  /* 3-Column Resizable Studio Grid */
  .studio-grid {
    flex: 1 1 auto; min-height: 0; display: grid;
    grid-template-columns: var(--left-pane-w) 6px minmax(0, 1fr) 6px var(--right-pane-w);
    grid-template-rows: minmax(0, 1fr); overflow: hidden; position: relative;
  }
  .studio-grid > .explorer { grid-column: 1; grid-row: 1; }
  .studio-grid > #resizer-left { grid-column: 2; grid-row: 1; }
  .studio-grid > .studio-pane { grid-column: 3; grid-row: 1; }
  .studio-grid > #resizer-right { grid-column: 4; grid-row: 1; }
  .studio-grid > .inspector-rail { grid-column: 5; grid-row: 1; }

  .studio-grid[data-left-collapsed="true"] { grid-template-columns: 0px 0px minmax(0, 1fr) 6px var(--right-pane-w); }
  .studio-grid[data-right-collapsed="true"] { grid-template-columns: var(--left-pane-w) 6px minmax(0, 1fr) 0px 0px; }
  .studio-grid[data-left-collapsed="true"][data-right-collapsed="true"],
  body[data-view-mode="theater"] .studio-grid,
  body[data-view-mode="immersive"] .studio-grid {
    grid-template-columns: 0px 0px minmax(0, 1fr) 0px 0px;
  }
  .studio-grid[data-left-collapsed="true"] .explorer,
  .studio-grid[data-left-collapsed="true"] #resizer-left,
  body[data-view-mode="theater"] .explorer,
  body[data-view-mode="theater"] #resizer-left,
  body[data-view-mode="immersive"] .explorer,
  body[data-view-mode="immersive"] #resizer-left { display: none; }

  .studio-grid[data-right-collapsed="true"] .inspector-rail,
  .studio-grid[data-right-collapsed="true"] #resizer-right,
  body[data-view-mode="theater"] .inspector-rail,
  body[data-view-mode="theater"] #resizer-right,
  body[data-view-mode="immersive"] .inspector-rail,
  body[data-view-mode="immersive"] #resizer-right { display: none; }

  body[data-view-mode="immersive"] .icon-rail { display: none; }
  body[data-view-mode="immersive"] .studio-topbar { padding: 5px 12px; }
  body.compact-ftr .transcript-section { display: none; }

  .pane-resizer {
    position: relative; cursor: col-resize; background: transparent; user-select: none; touch-action: none;
  }
  .pane-resizer::after {
    content: ""; position: absolute; top: 0; bottom: 0; left: 2px; width: 2px;
    background: var(--line); transition: background 120ms, width 120ms;
  }
  .pane-resizer:hover::after, .pane-resizer:focus-visible::after, .pane-resizer.dragging::after {
    background: var(--cyan); width: 3px; left: 1.5px;
  }
  body.is-resizing { cursor: col-resize; user-select: none; }

  .immersive-exit-pill {
    position: fixed; top: 10px; right: 16px; z-index: 950; display: none;
    background: rgba(8, 16, 28, 0.92); border: 1px solid var(--gold); color: var(--gold-bright);
    padding: 6px 12px; border-radius: 999px; font-size: 0.78rem; box-shadow: 0 8px 24px rgba(0, 0, 0, 0.55);
  }
  body[data-view-mode="immersive"] .immersive-exit-pill { display: inline-flex; }

  /* Left Pane: Vault Explorer */
  .explorer {
    display: flex; flex-direction: column; min-height: 0; background: rgba(11, 20, 35, 0.96);
    border-right: 1px solid var(--line); overflow: hidden;
  }
  .pane-head {
    display: flex; align-items: center; justify-content: space-between; gap: 6px;
    padding: 9px 11px; border-bottom: 1px solid var(--line); flex: 0 0 auto;
  }
  .pane-head h2 { margin: 0; font-size: 0.82rem; text-transform: uppercase; letter-spacing: 0.06em; color: var(--gold); }
  .search-box { padding: 8px 10px; border-bottom: 1px solid var(--line); display: flex; flex-direction: column; gap: 6px; }
  .search-row { display: flex; gap: 6px; }
  input[type="text"], input[type="search"], select, textarea {
    background: rgba(8, 16, 28, 0.85); border: 1px solid var(--line); border-radius: 7px;
    padding: 6px 9px; font-size: 0.81rem; width: 100%;
  }
  .vault-list { flex: 1 1 auto; overflow-y: auto; padding: 8px 8px 56px; display: flex; flex-direction: column; gap: 6px; }
  .hearing-card {
    text-align: left; width: 100%; padding: 9px 10px; border-radius: 10px;
    border: 1px solid var(--line); background: var(--card); display: flex; flex-direction: column; gap: 4px;
  }
  .hearing-card:hover { background: var(--card-hover); border-color: rgba(56, 189, 248, 0.4); }
  .hearing-card.selected { border-color: var(--gold); background: rgba(212, 168, 83, 0.11); }
  .hc-title { font-size: 0.84rem; font-weight: 700; color: var(--ink); line-height: 1.25; }
  .hc-meta { font-size: 0.73rem; color: var(--muted); display: flex; justify-content: space-between; gap: 6px; }
  .hc-badges { display: flex; flex-wrap: wrap; gap: 4px; margin-top: 2px; }

  /* Center Stage */
  .studio-pane { display: flex; flex-direction: column; min-width: 0; min-height: 0; overflow: hidden; }
  .player-deck {
    flex: 0 0 auto; padding: 10px 14px; border-bottom: 1px solid var(--line);
    background: linear-gradient(180deg, rgba(16, 29, 50, 0.96), rgba(11, 21, 36, 0.94));
    display: flex; flex-direction: column; gap: 8px;
  }
  .clocks-row { display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap; }
  .clock-group { display: flex; align-items: baseline; gap: 14px; }
  .wall-clock-btn {
    background: rgba(8, 16, 28, 0.8); border: 1px solid rgba(56, 189, 248, 0.35); border-radius: 8px;
    padding: 3px 9px; font-family: var(--mono); font-size: 0.96rem; font-weight: 700; color: var(--cyan);
  }
  .elapsed-clock { font-family: var(--mono); font-size: 0.88rem; color: var(--gold-bright); }
  .dur-clock { font-family: var(--mono); font-size: 0.78rem; color: var(--muted); }

  .transport-bar { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
  .wave-wrap { position: relative; height: 76px; border-radius: 10px; background: rgba(7, 14, 25, 0.9); border: 1px solid var(--line); overflow: hidden; }
  #ftr-waveform-canvas { width: 100%; height: 100%; display: block; cursor: pointer; }
  .wave-legend { display: flex; align-items: center; justify-content: space-between; font-size: 0.72rem; color: var(--muted); gap: 8px; }
  .marker-pills { display: flex; gap: 5px; flex-wrap: wrap; overflow: hidden; max-height: 24px; }

  .transcript-section { flex: 1 1 auto; min-height: 0; display: flex; flex-direction: column; overflow: hidden; }
  .workbench-bar {
    flex: 0 0 auto; display: flex; align-items: center; justify-content: space-between; gap: 8px;
    padding: 7px 14px; border-bottom: 1px solid var(--line); background: rgba(13, 24, 41, 0.9); flex-wrap: wrap;
  }
  .tabs-row { display: flex; gap: 4px; flex-wrap: wrap; }
  .turn-card { position: relative; overflow: hidden; }
  .turn-card.playing::after, .court-line.playing::after {
    content: ""; position: absolute; left: 0; bottom: 0; height: 2.5px;
    width: var(--turn-progress, 0%); background: linear-gradient(90deg, var(--cyan), var(--gold));
    pointer-events: none;
  }
  .court-line { position: relative; }
  .now-speaking-pill {
    display: inline-flex; align-items: center; gap: 6px; padding: 3px 10px; border-radius: 999px;
    font-size: 0.72rem; font-weight: 600; background: rgba(56, 189, 248, 0.14);
    border: 1px solid rgba(56, 189, 248, 0.4); color: var(--cyan); cursor: pointer; max-width: 240px;
    white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
  }
  .now-speaking-pill:hover { border-color: var(--gold); color: var(--gold-bright); }
  .vq-bar {
    display: none; flex-direction: column; gap: 8px; padding: 10px 14px;
    background: rgba(15, 27, 46, 0.96); border-bottom: 1px solid rgba(212, 168, 83, 0.38);
    max-height: 260px; overflow: auto; flex-shrink: 0;
  }
  .vq-bar.open { display: flex; }
  .vq-head { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
  .vq-head strong { font-size: 0.80rem; color: var(--gold-bright); }
  .vq-card {
    display: flex; flex-direction: column; gap: 6px; padding: 9px 11px; border-radius: 10px;
    background: rgba(8, 16, 28, 0.75); border: 1px solid var(--line);
  }
  .vq-prompt { font-size: 0.80rem; font-weight: 600; color: var(--ink); }
  .vq-quote { font-size: 0.75rem; color: var(--muted); font-style: italic; }
  .vq-opts { display: flex; flex-wrap: wrap; gap: 5px; align-items: center; }
  .vq-opt-btn {
    padding: 3px 9px; border-radius: 999px; font-size: 0.73rem; font-weight: 600;
    border: 1px solid rgba(212, 168, 83, 0.42); background: rgba(212, 168, 83, 0.12);
    color: var(--gold-bright); cursor: pointer;
  }
  .vq-opt-btn:hover { background: var(--gold-bright); color: #08101c; }
  .vq-custom-row { display: flex; gap: 6px; align-items: center; flex-wrap: wrap; }
  .vq-custom-row input { flex: 1; min-width: 180px; padding: 4px 8px; font-size: 0.76rem; }
  .transcript-scroll { flex: 1 1 auto; min-height: 0; overflow-y: auto; padding: 12px 16px; position: relative; }

  .turn-card {
    padding: 9px 12px; border-radius: 10px; border: 1px solid var(--line); background: rgba(19, 34, 56, 0.65);
    margin-bottom: 8px; cursor: pointer; transition: border-color 120ms, background 120ms;
    border-left: 3px solid var(--cyan);
  }
  .turn-card:hover { background: rgba(24, 44, 72, 0.85); border-color: rgba(56, 189, 248, 0.45); }
  .turn-card.playing {
    border-color: var(--gold); background: rgba(212, 168, 83, 0.14);
    box-shadow: inset 0 0 0 1px rgba(212, 168, 83, 0.28);
  }
  .turn-head { display: flex; align-items: center; justify-content: space-between; gap: 8px; margin-bottom: 4px; font-size: 0.76rem; }
  .turn-speaker { font-weight: 700; color: var(--gold-bright); }
  .turn-times { font-family: var(--mono); color: var(--muted); font-size: 0.72rem; }
  .turn-body { font-size: 0.88rem; line-height: 1.5; color: var(--ink); }

  .court-page {
    background: rgba(11, 20, 35, 0.95); border: 1px solid var(--line); border-radius: 10px;
    padding: 14px 16px; margin-bottom: 14px; font-family: var(--mono); font-size: 0.79rem;
  }
  .court-page-hdr { color: var(--gold); font-weight: 700; margin-bottom: 8px; border-bottom: 1px solid var(--line); padding-bottom: 4px; }
  .court-line { padding: 1px 4px; border-radius: 4px; white-space: pre-wrap; cursor: pointer; }
  .court-line:hover { background: rgba(56, 189, 248, 0.12); }
  .court-line.playing { background: rgba(212, 168, 83, 0.22); color: #fff; }

  /* Right Inspector Rail: Multi-Channel FTR Mixer + AI + Unsure */
  .inspector-rail {
    display: flex; flex-direction: column; min-height: 0; background: rgba(11, 20, 35, 0.96);
    border-left: 1px solid var(--line); overflow: hidden;
  }
  .inspector-scroll { flex: 1 1 auto; overflow-y: auto; padding: 10px 10px 64px; display: flex; flex-direction: column; gap: 12px; }
  .card-box {
    background: var(--card); border: 1px solid var(--line); border-radius: 11px; padding: 10px 11px;
    display: flex; flex-direction: column; gap: 8px;
  }
  .card-box h3 { margin: 0; font-size: 0.80rem; text-transform: uppercase; letter-spacing: 0.05em; color: var(--gold); display: flex; justify-content: space-between; align-items: center; }

  .ch-strip {
    padding: 8px; border-radius: 9px; border: 1px solid var(--line); background: rgba(8, 16, 28, 0.72);
    display: flex; flex-direction: column; gap: 6px;
  }
  .ch-strip.silent { opacity: 0.62; }
  .ch-top { display: flex; align-items: center; justify-content: space-between; gap: 6px; }
  .ch-idx { font-family: var(--mono); font-size: 0.74rem; font-weight: 700; color: var(--cyan); min-width: 34px; }
  .ch-label-inp { flex: 1; padding: 3px 6px !important; font-size: 0.78rem !important; min-height: 24px; }
  .ch-controls { display: flex; align-items: center; gap: 5px; }
  .ch-gain { flex: 1; accent-color: var(--gold); }
  .vu-track { height: 5px; border-radius: 999px; background: rgba(148, 163, 184, 0.16); overflow: hidden; }
  .vu-fill { height: 100%; width: 0%; background: linear-gradient(90deg, var(--green), var(--gold), var(--red)); transition: width 60ms linear; }

  /* Full Page Non-Studio Panels */
  .subview-scroll { flex: 1 1 auto; overflow-y: auto; padding: 18px 22px; }
  .subview-container { max-width: 1100px; margin: 0 auto; display: flex; flex-direction: column; gap: 16px; }
  .grid-2 { display: grid; grid-template-columns: repeat(auto-fit, minmax(320px, 1fr)); gap: 14px; }

  /* Highlight-to-Listen Popover */
  .hl-popover {
    position: fixed; z-index: 700; display: none; align-items: center; gap: 6px; padding: 6px 10px;
    border-radius: 10px; background: rgba(8, 16, 28, 0.96); border: 1px solid var(--gold);
    box-shadow: 0 12px 28px rgba(0, 0, 0, 0.6);
  }
  .hl-popover.open { display: flex; }

  /* Zen Mokugyo & Mallet Loader */
  .mokugyo-overlay {
    position: fixed; inset: 0; z-index: 980; display: none; align-items: center; justify-content: center;
    flex-direction: column; gap: 14px; background: rgba(5, 10, 19, 0.80); backdrop-filter: blur(6px);
  }
  .mokugyo-overlay.open { display: flex; }
  .mokugyo-stage { position: relative; width: 120px; height: 110px; display: flex; align-items: center; justify-content: center; }
  .mokugyo-fish { width: 88px; height: 88px; object-fit: contain; animation: mokuPulse 1.1s ease-in-out infinite; }
  .mokugyo-mallet {
    position: absolute; top: -6px; right: 2px; width: 58px; height: 58px; object-fit: contain;
    transform-origin: 85% 85%; animation: mokuStrike 0.95s ease-in-out infinite;
  }
  @keyframes mokuStrike {
    0%, 100% { transform: rotate(22deg); }
    45% { transform: rotate(-16deg); }
  }
  @keyframes mokuPulse {
    0%, 100% { transform: scale(1); }
    48% { transform: scale(0.95); filter: drop-shadow(0 0 14px rgba(212, 168, 83, 0.55)); }
  }

  /* Native Modal Dialogs */
  dialog.studio-dialog {
    width: min(560px, calc(100vw - 28px)); border-radius: 14px; padding: 18px 20px;
    background: var(--panel-solid); border: 1px solid rgba(212, 168, 83, 0.45);
    color: var(--ink); box-shadow: 0 22px 60px rgba(0, 0, 0, 0.7); overscroll-behavior: contain;
  }
  dialog.studio-dialog::backdrop { overflow: hidden; background: rgba(4, 9, 18, 0.78); backdrop-filter: blur(4px); overscroll-behavior: contain; }
  dialog.doc-viewer-dialog {
    width: min(1080px, calc(100vw - 32px));
    height: min(88vh, 860px);
    max-width: none; max-height: none;
    padding: 0; overflow: hidden;
  }
  dialog.doc-viewer-dialog[open] { display: flex; flex-direction: column; }
  .doc-viewer-head {
    display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap;
    padding: 12px 16px; border-bottom: 1px solid var(--line);
    background: rgba(7, 14, 26, 0.96);
  }
  .doc-viewer-title-wrap { display: flex; flex-direction: column; gap: 2px; min-width: 0; }
  .doc-viewer-title { margin: 0; font-size: 0.98rem; color: var(--gold-bright); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .doc-viewer-meta { font-size: 0.73rem; color: var(--muted); }
  .doc-viewer-actions { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
  .doc-viewer-tabs {
    display: flex; align-items: center; gap: 5px; flex-wrap: wrap;
    padding: 8px 16px; border-bottom: 1px solid var(--line);
    background: rgba(11, 20, 36, 0.9);
  }
  .doc-viewer-tab {
    padding: 4px 10px; border-radius: 999px; font-size: 0.74rem; font-weight: 600;
    border: 1px solid var(--line); background: rgba(255, 255, 255, 0.04); color: var(--muted); cursor: pointer;
  }
  .doc-viewer-tab:hover { color: var(--ink); border-color: rgba(212, 168, 83, 0.45); }
  .doc-viewer-tab.active { color: #09111f; background: var(--gold-bright); border-color: var(--gold-bright); }
  .doc-viewer-stage {
    flex: 1; min-height: 0; position: relative; overflow: auto;
    background: #101722; display: flex; flex-direction: column;
  }
  .doc-viewer-frame { width: 100%; height: 100%; border: 0; flex: 1; background: #141923; }
  .doc-viewer-pre {
    margin: 0; padding: 20px 24px; flex: 1; overflow: auto;
    font-family: ui-monospace, "Cascadia Code", "Courier New", monospace;
    font-size: 0.82rem; line-height: 1.55; color: #e2e8f0; white-space: pre-wrap; word-break: break-word;
  }
  .doc-viewer-md {
    max-width: 860px; width: 100%; margin: 18px auto; padding: 26px 32px;
    background: #fcfbf7; color: #0f172a; border-radius: 8px;
    box-shadow: 0 12px 32px rgba(0,0,0,0.45); font-family: Georgia, serif; line-height: 1.62; font-size: 0.93rem;
  }
  .doc-viewer-md h1, .doc-viewer-md h2, .doc-viewer-md h3 { margin: 14px 0 8px; color: #0b1320; }
  .doc-viewer-md pre { background: #eef2f7; padding: 10px 12px; border-radius: 6px; overflow: auto; font-size: 0.8rem; }
  .doc-viewer-md code { background: #eef2f7; padding: 1px 4px; border-radius: 4px; font-size: 0.85em; }
  .doc-viewer-md hr { border: 0; border-top: 1px solid #cbd5e1; margin: 16px 0; }
  .export-pill-btn {
    cursor: pointer; border: 1px solid rgba(56, 189, 248, 0.35); background: rgba(56, 189, 248, 0.12);
    color: var(--cyan); font-size: 0.72rem; font-weight: 600; padding: 3px 9px; border-radius: 999px;
  }
  .export-pill-btn:hover { background: rgba(212, 168, 83, 0.22); border-color: var(--gold); color: var(--gold-bright); }
  .scanner-root-chip {
    display: inline-flex; align-items: center; gap: 6px; padding: 5px 10px; border-radius: 999px;
    border: 1px solid var(--line); background: rgba(15, 27, 46, 0.8); font-size: 0.76rem; cursor: pointer;
  }
  .scanner-root-chip:hover { border-color: rgba(212, 168, 83, 0.5); }
  .dlg-head { display: flex; justify-content: space-between; align-items: center; margin-bottom: 12px; }
  .dlg-head h3 { margin: 0; font-size: 1.0rem; color: var(--gold-bright); }
  .field { display: flex; flex-direction: column; gap: 4px; margin-bottom: 10px; }
  .field label { font-size: 0.76rem; font-weight: 600; color: var(--muted); }
  .toast-bar {
    position: fixed; bottom: 16px; left: 76px; z-index: 880; padding: 9px 14px; border-radius: 10px;
    background: rgba(15, 27, 46, 0.96); border: 1px solid var(--cyan); color: #fff;
    font-size: 0.82rem; display: none; max-width: 480px; box-shadow: 0 10px 26px rgba(0, 0, 0, 0.5);
  }
  .toast-bar.open { display: block; }
  .toast-bar.err { border-color: var(--red); color: #fecaca; }
  @media (min-width: 781px) {
    body:not([data-view-mode="immersive"]) .roshi-install-pill { left: 68px; right: auto; bottom: 12px; padding: 6px 12px; font-size: 0.75rem; min-height: 30px; }
  }

  @media (max-width: 1080px) {
    .studio-grid { grid-template-columns: 260px 6px minmax(0, 1fr) 0px 0px; }
    .studio-grid .inspector-rail, .studio-grid #resizer-right { display: none; }
  }
  @media (max-width: 780px) {
    body { overflow-y: auto; }
    .app-shell { flex-direction: column; height: auto; min-height: 100dvh; }
    .icon-rail { width: 100%; flex-direction: row; height: auto; justify-content: space-around; border-right: none; border-bottom: 1px solid var(--line); }
    .studio-grid { grid-template-columns: 1fr !important; }
    .pane-resizer { display: none !important; }
    .studio-grid .inspector-rail { display: flex !important; }
  }
"""

_STUDIO_JS = r"""
    const LAYOUT_KEYS = {
      leftCol: 'roshiFtrLeftCollapsed',
      rightCol: 'roshiFtrRightCollapsed',
      leftW: 'roshiFtrLeftW',
      rightW: 'roshiFtrRightW'
    };
    let leftCollapsed = (() => { try { return localStorage.getItem(LAYOUT_KEYS.leftCol) === '1'; } catch { return false; } })();
    let rightCollapsed = (() => { try { return localStorage.getItem(LAYOUT_KEYS.rightCol) === '1'; } catch { return false; } })();
    let viewMode = 'normal';
    let compactFtr = false;
    let preTheater = null;

    let vaultHearings = [];
    let currentHearingId = '';
    let currentStudio = null;
    let transcriptTab = 'turns';
    let lastActiveTurn = -1;
    let selectionInSec = null;
    let selectionOutSec = null;
    let highlightWindow = null;
    let segmentStopAt = null;
    let segmentLoopStart = null;
    let rafId = null;

    // Multi-channel synchronized player state (Web Audio + HTMLAudio stems or single mix)
    let mixAudio = new Audio();
    mixAudio.preload = 'metadata';
    let playbackRate = 1.0;
    let masterVol = 1.0;
    let spatialPan = true;
    let channelTracks = []; // { index, label, is_active, audio, panNode, gainNode, analyser, solo, muted, gain }
    let audioCtx = null;
    let masterGainNode = null;
    let usingStems = false;
    let playbackPlaying = false;
    let waveformBins = [];
    let waveformDur = 0;

    function authHeaders() {
      const tok = sessionStorage.getItem('roshiFtrBearer') || localStorage.getItem('roshiFtrBearer') || '';
      return tok ? { 'Authorization': 'Bearer ' + tok } : {};
    }

    async function apiJson(url, opts) {
      const o = opts ? { ...opts } : {};
      o.headers = { ...authHeaders(), ...(o.headers || {}) };
      const resp = await fetch(url, o);
      const data = await resp.json().catch(() => ({}));
      if (resp.status === 401) {
        const entered = window.prompt('Intranet Bearer token required for LAN access:');
        if (entered) {
          sessionStorage.setItem('roshiFtrBearer', entered.trim());
          return apiJson(url, opts);
        }
      }
      if (!resp.ok) {
        throw new Error(data.error || data.message || ('HTTP ' + resp.status));
      }
      return data;
    }

    function showToast(msg, isErr) {
      const el = document.getElementById('toast-bar');
      if (!el) return;
      el.textContent = msg;
      el.className = 'toast-bar open' + (isErr ? ' err' : '');
      clearTimeout(el._tid);
      el._tid = setTimeout(() => { el.classList.remove('open'); }, 4500);
    }

    function showMokugyo(msg) {
      const el = document.getElementById('mokugyo-overlay');
      const lbl = document.getElementById('mokugyo-msg');
      if (lbl) lbl.textContent = msg || 'Working…';
      if (el) el.classList.add('open');
    }
    function hideMokugyo() {
      const el = document.getElementById('mokugyo-overlay');
      if (el) el.classList.remove('open');
    }

    function fmtTime(sec) {
      sec = Math.max(0, Number(sec) || 0);
      const h = Math.floor(sec / 3600);
      const m = Math.floor((sec % 3600) / 60);
      const s = sec % 60;
      const wholeS = Math.floor(s);
      const tenths = Math.floor((s - wholeS) * 10);
      return String(h).padStart(2, '0') + ':' + String(m).padStart(2, '0') + ':' + String(wholeS).padStart(2, '0') + '.' + tenths;
    }

    function fmtWallClockAt(sec) {
      const h = currentStudio && currentStudio.hearing;
      if (!h || !h.wall_clock_start) return '--:--:--';
      try {
        const baseMs = Date.parse(h.wall_clock_start);
        if (!Number.isFinite(baseMs)) return '--:--:--';
        const tzOff = Number(h.timezone_offset_seconds || 0) * 1000;
        const d = new Date(baseMs + (Number(sec) || 0) * 1000 + tzOff);
        return d.toISOString().slice(11, 19);
      } catch { return '--:--:--'; }
    }

    function syncStudioDocumentLocale() {
      const root = document.documentElement;
      if (!root) return;
      let lang = '';
      try {
        const q = new URLSearchParams(window.location.search || '').get('lang') || '';
        if (q.trim()) lang = q.trim();
      } catch {}
      if (!lang && Array.isArray(navigator.languages) && navigator.languages.length) {
        lang = String(navigator.languages[0] || '');
      }
      if (!lang && navigator.language) lang = String(navigator.language);
      let base = 'en';
      if (lang) {
        try {
          base = (typeof Intl !== 'undefined' && Intl.Locale)
            ? (new Intl.Locale(lang).language || 'en')
            : lang.toLowerCase().split(/[-_]/)[0];
        } catch {
          base = lang.toLowerCase().split(/[-_]/)[0] || 'en';
        }
      }
      root.setAttribute('lang', base || 'en');
      root.setAttribute('dir', base === 'ar' ? 'rtl' : 'ltr');
    }
    syncStudioDocumentLocale();

    function switchWorkspace(name) {
      document.querySelectorAll('.rail-btn').forEach((b) => {
        const active = b.dataset.view === name;
        b.classList.toggle('active', active);
        if (active) b.setAttribute('aria-current', 'page');
        else b.removeAttribute('aria-current');
      });
      document.querySelectorAll('.view-panel').forEach((p) => {
        p.classList.toggle('active', p.id === 'panel-' + name);
      });
      if (name === 'studio') drawWaveformTimeline();
      if (name === 'folders') loadSearchFoldersAndWatch();
      if (name === 'policy') loadPolicyStatus();
      if (name === 'hosting') loadHostingStatus();
    }

    function syncLayoutUI() {
      const grid = document.getElementById('studio-grid');
      if (grid) {
        grid.setAttribute('data-left-collapsed', leftCollapsed ? 'true' : 'false');
        grid.setAttribute('data-right-collapsed', rightCollapsed ? 'true' : 'false');
      }
      if (viewMode === 'normal') document.body.removeAttribute('data-view-mode');
      else document.body.setAttribute('data-view-mode', viewMode);
      document.body.classList.toggle('compact-ftr', compactFtr);

      const bL = document.getElementById('btn-layout-left');
      const bR = document.getElementById('btn-layout-right');
      const bC = document.getElementById('btn-layout-compact');
      const bT = document.getElementById('btn-layout-theater');
      const bF = document.getElementById('btn-layout-fullscreen');
      if (bL) bL.setAttribute('aria-pressed', (!leftCollapsed && viewMode === 'normal') ? 'true' : 'false');
      if (bR) bR.setAttribute('aria-pressed', (!rightCollapsed && viewMode === 'normal') ? 'true' : 'false');
      if (bC) bC.setAttribute('aria-pressed', compactFtr ? 'true' : 'false');
      if (bT) bT.setAttribute('aria-pressed', viewMode === 'theater' ? 'true' : 'false');
      if (bF) bF.setAttribute('aria-pressed', viewMode === 'immersive' ? 'true' : 'false');
      requestAnimationFrame(drawWaveformTimeline);
    }

    function exitSpecialMode() {
      if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
      viewMode = 'normal';
      if (preTheater) {
        leftCollapsed = preTheater.left;
        rightCollapsed = preTheater.right;
        preTheater = null;
      }
      syncLayoutUI();
    }

    function toggleLeftPane() {
      if (viewMode !== 'normal') { exitSpecialMode(); leftCollapsed = false; }
      else leftCollapsed = !leftCollapsed;
      try { localStorage.setItem(LAYOUT_KEYS.leftCol, leftCollapsed ? '1' : '0'); } catch {}
      syncLayoutUI();
    }

    function toggleRightPane() {
      if (viewMode !== 'normal') { exitSpecialMode(); rightCollapsed = false; }
      else rightCollapsed = !rightCollapsed;
      try { localStorage.setItem(LAYOUT_KEYS.rightCol, rightCollapsed ? '1' : '0'); } catch {}
      syncLayoutUI();
    }

    function toggleCompactMode() {
      compactFtr = !compactFtr;
      syncLayoutUI();
    }

    function toggleTheaterMode() {
      if (viewMode === 'theater') { exitSpecialMode(); return; }
      if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
      if (!preTheater) preTheater = { left: leftCollapsed, right: rightCollapsed };
      viewMode = 'theater';
      syncLayoutUI();
    }

    function toggleImmersiveMode() {
      if (viewMode === 'immersive' || document.fullscreenElement) { exitSpecialMode(); return; }
      if (!preTheater) preTheater = { left: leftCollapsed, right: rightCollapsed };
      viewMode = 'immersive';
      syncLayoutUI();
      if (document.documentElement && document.documentElement.requestFullscreen) {
        document.documentElement.requestFullscreen().catch(() => {});
      }
    }

    document.addEventListener('fullscreenchange', () => {
      if (!document.fullscreenElement && viewMode === 'immersive') exitSpecialMode();
    });

    function initResizers() {
      const grid = document.getElementById('studio-grid');
      if (!grid) return;
      try {
        const lw = Number(localStorage.getItem(LAYOUT_KEYS.leftW));
        const rw = Number(localStorage.getItem(LAYOUT_KEYS.rightW));
        if (lw >= 220 && lw <= 460) grid.style.setProperty('--left-pane-w', lw + 'px');
        if (rw >= 240 && rw <= 480) grid.style.setProperty('--right-pane-w', rw + 'px');
      } catch {}

      function bind(id, side) {
        const el = document.getElementById(id);
        if (!el) return;
        const cssVar = side === 'left' ? '--left-pane-w' : '--right-pane-w';
        const key = side === 'left' ? LAYOUT_KEYS.leftW : LAYOUT_KEYS.rightW;
        const minW = side === 'left' ? 220 : 240;
        const maxW = side === 'left' ? 460 : 480;
        const defW = side === 'left' ? 296 : 318;

        el.addEventListener('dblclick', () => {
          grid.style.setProperty(cssVar, defW + 'px');
          try { localStorage.setItem(key, String(defW)); } catch {}
          drawWaveformTimeline();
        });
        el.addEventListener('keydown', (ev) => {
          if (ev.key !== 'ArrowLeft' && ev.key !== 'ArrowRight') return;
          ev.preventDefault();
          const cur = parseFloat(getComputedStyle(grid).getPropertyValue(cssVar)) || defW;
          const step = ev.shiftKey ? 32 : 16;
          const delta = (ev.key === 'ArrowRight' ? 1 : -1) * (side === 'left' ? 1 : -1) * step;
          const next = Math.max(minW, Math.min(maxW, Math.round(cur + delta)));
          grid.style.setProperty(cssVar, next + 'px');
          try { localStorage.setItem(key, String(next)); } catch {}
          drawWaveformTimeline();
        });
        el.addEventListener('pointerdown', (ev) => {
          ev.preventDefault();
          const startX = ev.clientX;
          const startW = parseFloat(getComputedStyle(grid).getPropertyValue(cssVar)) || defW;
          el.classList.add('dragging');
          document.body.classList.add('is-resizing');
          try { el.setPointerCapture(ev.pointerId); } catch {}
          const onMove = (me) => {
            const dx = me.clientX - startX;
            const raw = side === 'left' ? (startW + dx) : (startW - dx);
            const clamped = Math.max(minW, Math.min(maxW, Math.round(raw)));
            grid.style.setProperty(cssVar, clamped + 'px');
            drawWaveformTimeline();
          };
          const onUp = () => {
            el.classList.remove('dragging');
            document.body.classList.remove('is-resizing');
            window.removeEventListener('pointermove', onMove);
            window.removeEventListener('pointerup', onUp);
            const finalW = parseFloat(getComputedStyle(grid).getPropertyValue(cssVar)) || defW;
            try { localStorage.setItem(key, String(Math.round(finalW))); } catch {}
            drawWaveformTimeline();
          };
          window.addEventListener('pointermove', onMove);
          window.addEventListener('pointerup', onUp);
        });
      }
      bind('resizer-left', 'left');
      bind('resizer-right', 'right');
      syncLayoutUI();
    }

    function teardownAudioEngine() {
      playbackPlaying = false;
      if (rafId) { cancelAnimationFrame(rafId); rafId = null; }
      mixAudio.pause();
      mixAudio.removeAttribute('src');
      channelTracks.forEach((tr) => {
        if (tr.audio) { tr.audio.pause(); tr.audio.removeAttribute('src'); }
      });
      channelTracks = [];
      usingStems = false;
    }

    function ensureWebAudioGraph() {
      if (audioCtx) {
        if (audioCtx.state === 'suspended') audioCtx.resume().catch(() => {});
        return audioCtx;
      }
      const AC = window.AudioContext || window.webkitAudioContext;
      if (!AC) return null;
      audioCtx = new AC();
      masterGainNode = audioCtx.createGain();
      masterGainNode.gain.value = masterVol;
      masterGainNode.connect(audioCtx.destination);
      return audioCtx;
    }

    function computeTrackPan(idx, total) {
      if (!spatialPan || total <= 1) return 0;
      return Math.max(-0.85, Math.min(0.85, ((idx / Math.max(1, total - 1)) * 2 - 1) * 0.78));
    }

    function applyChannelMixerGains() {
      const anySolo = channelTracks.some((t) => t.solo);
      channelTracks.forEach((tr, i) => {
        const active = !tr.muted && (!anySolo || tr.solo);
        const effGain = active ? (tr.gain * masterVol) : 0;
        if (tr.gainNode) tr.gainNode.gain.value = effGain;
        else if (tr.audio) tr.audio.volume = Math.max(0, Math.min(1, effGain));
        if (tr.panNode) tr.panNode.pan.value = computeTrackPan(i, channelTracks.length);
        const card = document.getElementById('ch-strip-' + tr.index);
        if (card) {
          const btnS = card.querySelector('.btn-solo');
          const btnM = card.querySelector('.btn-mute');
          if (btnS) btnS.setAttribute('aria-pressed', tr.solo ? 'true' : 'false');
          if (btnM) btnM.setAttribute('aria-pressed', tr.muted ? 'true' : 'false');
        }
      });
    }

    function currentPlayTime() {
      if (usingStems && channelTracks.length && channelTracks[0].audio) {
        return channelTracks[0].audio.currentTime || 0;
      }
      return mixAudio.currentTime || 0;
    }

    function currentDuration() {
      if (usingStems && channelTracks.length && channelTracks[0].audio && Number.isFinite(channelTracks[0].audio.duration) && channelTracks[0].audio.duration > 0) {
        return channelTracks[0].audio.duration;
      }
      if (Number.isFinite(mixAudio.duration) && mixAudio.duration > 0) return mixAudio.duration;
      return Math.max(1, waveformDur || 1);
    }

    function seekToSec(sec, autoPlay) {
      const dur = currentDuration();
      const target = Math.max(0, Math.min(dur, Number(sec) || 0));
      if (usingStems) {
        channelTracks.forEach((tr) => {
          if (tr.audio && Math.abs((tr.audio.currentTime || 0) - target) > 0.04) {
            try { tr.audio.currentTime = target; } catch {}
          }
        });
      } else if (mixAudio.src) {
        mixAudio.currentTime = target;
      }
      updatePlayheadUI();
      if (autoPlay && !playbackPlaying) togglePlayPause();
    }

    function setSpeed(rate) {
      playbackRate = Number(rate) || 1.0;
      mixAudio.playbackRate = playbackRate;
      mixAudio.preservesPitch = true;
      channelTracks.forEach((tr) => {
        if (tr.audio) { tr.audio.playbackRate = playbackRate; tr.audio.preservesPitch = true; }
      });
    }

    function togglePlayPause() {
      if (!currentStudio || !currentStudio.has_audio) return;
      ensureWebAudioGraph();
      const lead = usingStems && channelTracks.length ? channelTracks[0].audio : mixAudio;
      if (!lead || (!lead.src && !usingStems)) return;
      if (playbackPlaying) {
        playbackPlaying = false;
        if (usingStems) channelTracks.forEach((tr) => tr.audio && tr.audio.pause());
        else mixAudio.pause();
        const bo = document.getElementById('chk-backspace-pause');
        if (bo && bo.checked) seekToSec(Math.max(0, currentPlayTime() - 2.0), false);
      } else {
        playbackPlaying = true;
        if (usingStems) {
          const masterT = lead.currentTime || 0;
          channelTracks.forEach((tr) => {
            if (!tr.audio) return;
            tr.audio.playbackRate = playbackRate;
            tr.audio.preservesPitch = true;
            if (Math.abs((tr.audio.currentTime || 0) - masterT) > 0.05) {
              try { tr.audio.currentTime = masterT; } catch {}
            }
            tr.audio.play().catch(() => {});
          });
        } else {
          mixAudio.playbackRate = playbackRate;
          mixAudio.preservesPitch = true;
          mixAudio.play().catch(() => {});
        }
        startRenderLoop();
      }
      syncTransportBtn();
    }

    function syncTransportBtn() {
      const btn = document.getElementById('btn-play-pause');
      if (btn) btn.textContent = playbackPlaying ? '⏸ Pause' : '▶ Play';
    }

    function startRenderLoop() {
      if (rafId) cancelAnimationFrame(rafId);
      const tick = () => {
        const cur = currentPlayTime();
        if (segmentStopAt !== null && cur >= segmentStopAt) {
          if (segmentLoopStart !== null) seekToSec(segmentLoopStart, false);
          else { togglePlayPause(); segmentStopAt = null; }
        }
        if (usingStems && channelTracks.length > 1) {
          const leadT = cur;
          for (let i = 1; i < channelTracks.length; i++) {
            const a = channelTracks[i].audio;
            if (a && playbackPlaying && Math.abs((a.currentTime || 0) - leadT) > 0.12) {
              try { a.currentTime = leadT; } catch {}
            }
          }
        }
        updatePlayheadUI();
        updateVuMeters();
        if (playbackPlaying) rafId = requestAnimationFrame(tick);
        else rafId = null;
      };
      rafId = requestAnimationFrame(tick);
    }

    function updateVuMeters() {
      channelTracks.forEach((tr) => {
        const fill = document.getElementById('vu-fill-' + tr.index);
        if (!fill) return;
        if (!playbackPlaying || !tr.analyser) {
          fill.style.width = '0%';
          return;
        }
        const buf = new Uint8Array(tr.analyser.frequencyBinCount);
        tr.analyser.getByteTimeDomainData(buf);
        let peak = 0;
        for (let i = 0; i < buf.length; i++) {
          const v = Math.abs(buf[i] - 128) / 128;
          if (v > peak) peak = v;
        }
        fill.style.width = Math.min(100, Math.round(peak * 165)) + '%';
      });
    }

    function updatePlayheadUI() {
      const cur = currentPlayTime();
      const dur = currentDuration();
      const elClock = document.getElementById('elapsed-clock');
      const wallBtn = document.getElementById('wall-clock-btn');
      const durClock = document.getElementById('dur-clock');
      if (elClock) elClock.textContent = fmtTime(cur);
      if (wallBtn) wallBtn.textContent = fmtWallClockAt(cur);
      if (durClock) durClock.textContent = '/ ' + fmtTime(dur);
      drawWaveformTimeline();
      highlightActiveTurn(cur * 1000);
    }

    function drawWaveformTimeline() {
      const canvas = document.getElementById('ftr-waveform-canvas');
      if (!canvas) return;
      const rect = canvas.getBoundingClientRect();
      if (!rect.width || !rect.height) return;
      const dpr = Math.min(2, window.devicePixelRatio || 1);
      if (canvas.width !== Math.round(rect.width * dpr) || canvas.height !== Math.round(rect.height * dpr)) {
        canvas.width = Math.round(rect.width * dpr);
        canvas.height = Math.round(rect.height * dpr);
      }
      const ctx = canvas.getContext('2d');
      if (!ctx) return;
      ctx.save();
      ctx.scale(dpr, dpr);
      const w = rect.width, h = rect.height;
      ctx.clearRect(0, 0, w, h);

      const dur = currentDuration();
      const cur = Math.max(0, Math.min(dur, currentPlayTime()));
      const ratio = dur > 0 ? cur / dur : 0;

      if (selectionInSec !== null || selectionOutSec !== null) {
        const s0 = selectionInSec !== null ? selectionInSec : 0;
        const s1 = selectionOutSec !== null ? selectionOutSec : cur;
        const x0 = Math.max(0, (Math.min(s0, s1) / dur) * w);
        const x1 = Math.min(w, (Math.max(s0, s1) / dur) * w);
        ctx.fillStyle = 'rgba(212, 168, 83, 0.22)';
        ctx.fillRect(x0, 0, Math.max(2, x1 - x0), h);
      }

      if (highlightWindow && dur > 0) {
        const x0 = Math.max(0, (highlightWindow.startSec / dur) * w);
        const x1 = Math.min(w, (highlightWindow.endSec / dur) * w);
        ctx.fillStyle = 'rgba(56, 189, 248, 0.24)';
        ctx.fillRect(x0, 0, Math.max(3, x1 - x0), h);
      }

      const bins = waveformBins.length ? waveformBins : Array(120).fill(0.18);
      const step = w / bins.length;
      const barW = Math.max(1.4, step - 1.2);
      const mid = h * 0.56;
      for (let i = 0; i < bins.length; i++) {
        const amp = Math.max(0.05, Math.min(1.0, Number(bins[i]) || 0.08));
        const bh = Math.max(3, amp * h * 0.66);
        const bx = i * step + 0.5;
        const br = (i + 0.5) / bins.length;
        ctx.globalAlpha = br <= ratio ? 0.96 : 0.38;
        ctx.fillStyle = br <= ratio ? '#38bdf8' : '#64748b';
        ctx.fillRect(bx, mid - bh / 2, barW, bh);
      }
      ctx.globalAlpha = 1.0;

      // Session break ticks across chained 5-minute .trm segments
      const breaks = (currentStudio && currentStudio.hearing && currentStudio.hearing.session_breaks) || [];
      breaks.forEach((brk) => {
        const bSec = Number(brk.at_elapsed_seconds ?? brk.offset_seconds ?? 0);
        const tx = Math.max(2, Math.min(w - 2, (bSec / dur) * w));
        ctx.strokeStyle = 'rgba(56, 189, 248, 0.65)';
        ctx.setLineDash([3, 3]);
        ctx.beginPath();
        ctx.moveTo(tx, 0);
        ctx.lineTo(tx, h);
        ctx.stroke();
        ctx.setLineDash([]);
      });

      // Clerk Log Note Markers along bottom edge
      const markers = ((currentStudio && currentStudio.hearing && currentStudio.hearing.log_notes) || {}).markers || [];
      markers.forEach((mk) => {
        const mSec = mk.offset_seconds ?? mk.elapsed_seconds;
        if (mSec === null || mSec === undefined) return;
        const mx = Math.max(4, Math.min(w - 4, (Number(mSec) / dur) * w));
        ctx.fillStyle = '#34d399';
        ctx.fillRect(mx - 2, h - 7, 4, 7);
      });

      // Playhead beam
      const px = Math.max(1, Math.min(w - 1, ratio * w));
      ctx.fillStyle = '#fde68a';
      ctx.fillRect(px - 1, 0, 2, h);
      ctx.restore();
    }

    function setupAudioForStudio(payload) {
      teardownAudioEngine();
      const chans = (payload.channels || []).filter((c) => c.has_stem && c.stream_url);
      waveformBins = Array.isArray(payload.waveform) ? payload.waveform : [];
      waveformDur = Number((payload.hearing && payload.hearing.duration_seconds) || 0);

      if (chans.length > 0 && window.AudioContext) {
        usingStems = true;
        const ctx = ensureWebAudioGraph();
        chans.forEach((c, idx) => {
          const el = new Audio(c.stream_url);
          el.preload = 'metadata';
          el.crossOrigin = 'anonymous';
          el.playbackRate = playbackRate;
          el.preservesPitch = true;
          let srcNode = null, panNode = null, gainNode = null, analyser = null;
          try {
            srcNode = ctx.createMediaElementSource(el);
            panNode = ctx.createStereoPanner();
            gainNode = ctx.createGain();
            analyser = ctx.createAnalyser();
            analyser.fftSize = 128;
            srcNode.connect(panNode);
            panNode.connect(analyser);
            analyser.connect(gainNode);
            gainNode.connect(masterGainNode);
          } catch {}
          if (idx === 0) {
            el.addEventListener('loadedmetadata', () => updatePlayheadUI());
            el.addEventListener('ended', () => { playbackPlaying = false; syncTransportBtn(); });
          }
          channelTracks.push({
            index: c.index,
            label: c.label || ('Channel ' + c.index),
            is_active: !!c.is_active,
            rms_db: c.rms_db,
            stream_url: c.stream_url,
            audio: el,
            panNode, gainNode, analyser,
            solo: false,
            muted: c.is_active === false,
            gain: 1.0
          });
        });
        applyChannelMixerGains();
      } else if (payload.audio_url) {
        usingStems = false;
        mixAudio.src = payload.audio_url;
        mixAudio.playbackRate = playbackRate;
        mixAudio.preservesPitch = true;
        mixAudio.volume = masterVol;
        mixAudio.onloadedmetadata = () => updatePlayheadUI();
        mixAudio.onended = () => { playbackPlaying = false; syncTransportBtn(); };
      }
      renderChannelMixerUI();
      updatePlayheadUI();
    }

    function renderChannelMixerUI() {
      const wrap = document.getElementById('mixer-channels-wrap');
      if (!wrap) return;
      const chans = (currentStudio && currentStudio.channels) || [];
      if (!chans.length) {
        wrap.innerHTML = '<div style="font-size:0.78rem;color:var(--muted)">No FTR channel telemetry detected.</div>';
        return;
      }
      wrap.innerHTML = chans.map((c, idx) => {
        const tr = channelTracks.find((x) => x.index === c.index);
        const solo = tr ? tr.solo : false;
        const muted = tr ? tr.muted : (c.is_active === false);
        const gainPct = Math.round((tr ? tr.gain : 1.0) * 100);
        const rmsTxt = (c.rms_db !== undefined && c.rms_db !== null) ? (Number(c.rms_db).toFixed(1) + ' dB') : '';
        return (
          '<div id="ch-strip-' + c.index + '" class="ch-strip' + (c.is_active === false ? ' silent' : '') + '">' +
            '<div class="ch-top">' +
              '<span class="ch-idx">CH ' + c.index + '</span>' +
              '<input class="ch-label-inp" type="text" value="' + escAttr(c.label || ('Channel ' + c.index)) + '" ' +
                'onchange="renameChannelLabel(' + c.index + ', this.value)" title="Edit mic role/speaker label">' +
              '<span class="pill ' + (c.is_active === false ? '' : 'green') + '" style="font-size:0.65rem">' +
                (c.is_active === false ? 'SILENT' : 'ACTIVE') + (rmsTxt ? ' ' + rmsTxt : '') +
              '</span>' +
            '</div>' +
            '<div class="ch-controls">' +
              '<button type="button" class="sm btn-solo" aria-pressed="' + (solo ? 'true' : 'false') + '" ' +
                'onclick="toggleChannelSolo(' + c.index + ')" title="Solo Channel (Ctrl+' + (idx + 1) + ')">S</button>' +
              '<button type="button" class="sm btn-mute" aria-pressed="' + (muted ? 'true' : 'false') + '" ' +
                'onclick="toggleChannelMute(' + c.index + ')" title="Mute Channel">M</button>' +
              '<input class="ch-gain" type="range" min="0" max="200" value="' + gainPct + '" ' +
                'oninput="setChannelGain(' + c.index + ', this.value)" aria-label="Channel ' + c.index + ' Gain">' +
              (c.stream_url ? '<a class="pill" style="text-decoration:none" href="' + escAttr(c.stream_url) + '?download=1" title="Download stem">⬇</a>' : '') +
            '</div>' +
            '<div class="vu-track"><div id="vu-fill-' + c.index + '" class="vu-fill"></div></div>' +
          '</div>'
        );
      }).join('');
    }

    function toggleChannelSolo(idx) {
      const tr = channelTracks.find((x) => x.index === idx);
      if (!tr) return;
      tr.solo = !tr.solo;
      if (tr.solo) tr.muted = false;
      applyChannelMixerGains();
    }
    function toggleChannelMute(idx) {
      const tr = channelTracks.find((x) => x.index === idx);
      if (!tr) return;
      tr.muted = !tr.muted;
      if (tr.muted) tr.solo = false;
      applyChannelMixerGains();
    }
    function clearAllSolos() {
      channelTracks.forEach((tr) => { tr.solo = false; });
      applyChannelMixerGains();
    }
    function setChannelGain(idx, pct) {
      const tr = channelTracks.find((x) => x.index === idx);
      if (!tr) return;
      tr.gain = Math.max(0, Math.min(2.0, Number(pct) / 100));
      applyChannelMixerGains();
    }
    function setMasterVolume(pct) {
      masterVol = Math.max(0, Math.min(1.5, Number(pct) / 100));
      if (masterGainNode) masterGainNode.gain.value = masterVol;
      if (!usingStems) mixAudio.volume = Math.max(0, Math.min(1, masterVol));
    }
    function toggleSpatialPan() {
      spatialPan = !spatialPan;
      const b = document.getElementById('btn-spatial-pan');
      if (b) b.setAttribute('aria-pressed', spatialPan ? 'true' : 'false');
      applyChannelMixerGains();
    }

    async function renameChannelLabel(idx, newVal) {
      if (!currentHearingId || !currentStudio) return;
      const chans = (currentStudio.hearing.channels || []).map((c) => c.index === idx ? { ...c, label: newVal } : c);
      try {
        await apiJson('/api/v1/vault/hearing/' + encodeURIComponent(currentHearingId), {
          method: 'PATCH',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ channels: chans })
        });
        currentStudio.hearing.channels = chans;
        showToast('Saved Ch ' + idx + ' label: ' + newVal);
      } catch (e) { showToast(e.message, true); }
    }

    function escHtml(s) {
      return String(s || '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
    }
    function escAttr(s) { return escHtml(s).replace(/"/g, '&quot;'); }

    async function loadVaultList(query) {
      try {
        const data = query
          ? await apiJson('/api/v1/vault/search?q=' + encodeURIComponent(query))
          : await apiJson('/api/v1/vault/hearings');
        vaultHearings = data.hearings || data.results || [];
        renderVaultList();
        if (!currentHearingId && vaultHearings.length) {
          selectHearing(vaultHearings[0].hearing_id);
        } else if (!vaultHearings.length) {
          renderEmptyStudio();
        }
      } catch (e) { showToast('Vault load error: ' + e.message, true); }
    }

    function renderVaultList() {
      const box = document.getElementById('vault-list');
      if (!box) return;
      if (!vaultHearings.length) {
        box.innerHTML = '<div style="padding:14px;color:var(--muted);font-size:0.82rem">No hearings in local vault yet. Click <strong>+ Import FTR</strong> or scan an FTR Search Folder.</div>';
        return;
      }
      box.innerHTML = vaultHearings.map((h) => {
        const sel = h.hearing_id === currentHearingId ? ' selected' : '';
        const hasTx = !!(h.transcript_text && h.transcript_text.trim());
        return (
          '<button type="button" class="hearing-card' + sel + '" onclick="selectHearing(\'' + escAttr(h.hearing_id) + '\')">' +
            '<div class="hc-title">' + escHtml(h.title || 'Court Hearing') + '</div>' +
            '<div class="hc-meta"><span>' + escHtml(h.date_str || 'Undated') + '</span><span>' + fmtTime(h.duration_seconds || 0) + '</span></div>' +
            '<div class="hc-badges">' +
              (h.case_number ? '<span class="pill gold">' + escHtml(h.case_number) + '</span>' : '') +
              '<span class="pill cyan">' + (h.channels_count || 1) + 'ch · ' + (h.segment_count || 1) + 'seg</span>' +
              '<span class="pill ' + (hasTx ? 'green' : '') + '">' + (hasTx ? 'Transcript' : 'Audio Ready') + '</span>' +
            '</div>' +
          '</button>'
        );
      }).join('');
    }

    function renderEmptyStudio() {
      currentStudio = null;
      teardownAudioEngine();
      const titleEl = document.getElementById('studio-active-title');
      if (titleEl) titleEl.textContent = 'Select or import an FTR hearing';
      const body = document.getElementById('transcript-body');
      if (body) {
        body.innerHTML = '<div class="card-box" style="max-width:620px;margin:24px auto">' +
          '<h3>Welcome to Roshi\'s FTR Player Studio</h3>' +
          '<p style="margin:0;color:var(--muted);font-size:0.86rem;line-height:1.5">Import any single <code>.trm</code> recording or sequential courtroom folder of 5-minute segments to stream multi-channel tracks with Solo/Mute/Gain, jump via clerk log notes or courtroom wall-clock time, export WAV/MP3 stems, or transcribe with NVIDIA Nemotron-3.</p>' +
          '<div style="display:flex;gap:8px"><button type="button" class="primary" onclick="openImportDialog()">+ Import FTR / Audio</button><button type="button" onclick="switchWorkspace(\'converter\')">Open FTR Converter</button></div>' +
        '</div>';
      }
    }

    async function selectHearing(hid) {
      currentHearingId = hid;
      renderVaultList();
      showMokugyo('Loading FTR hearing studio…');
      try {
        currentStudio = await apiJson('/api/v1/vault/hearing/' + encodeURIComponent(hid));
        const h = currentStudio.hearing || {};
        document.getElementById('studio-active-title').textContent = h.title || 'Court Hearing';
        document.getElementById('pill-location').textContent = h.court_location || 'Courtroom';
        document.getElementById('pill-case').textContent = h.case_number || 'Unlinked Case';
        document.getElementById('pill-segs').textContent = (h.segment_count || 1) + ' segs · ' + (h.channels_count || 1) + 'ch';
        setupAudioForStudio(currentStudio);
        renderTranscriptPane();
        renderVerificationQuestions();
        renderRightInspectorDetails();
        renderExportsDropdown();
      } catch (e) {
        showToast('Failed to open hearing: ' + e.message, true);
      } finally {
        hideMokugyo();
      }
    }

    function switchTranscriptTab(tab) {
      transcriptTab = tab;
      document.querySelectorAll('.tx-tab').forEach((b) => {
        const active = b.dataset.tab === tab;
        b.classList.toggle('active', active);
        b.setAttribute('aria-selected', active ? 'true' : 'false');
      });
      renderTranscriptPane();
    }

    function renderTranscriptPane() {
      const body = document.getElementById('transcript-body');
      if (!body || !currentStudio) return;
      if (transcriptTab === 'court') {
        const pages = (currentStudio.court && currentStudio.court.pages) || [];
        body.innerHTML = pages.map((pg) => (
          '<div class="court-page"><div class="court-page-hdr">Page ' + pg.page_number + ' of ' + pg.total_pages + ' (' + currentStudio.court.lines_per_page + '-Line Draft)</div>' +
          pg.lines.map((ln) => '<div class="court-line" data-turn-idx="' + (ln.turn_index ?? '') + '" onclick="if(' + (ln.start_ms !== null) + ') seekToSec(' + ((ln.start_ms || 0) / 1000) + ', true)">' + escHtml(ln.formatted) + '</div>').join('') +
          '</div>'
        )).join('');
        return;
      }
      if (transcriptTab === 'logs') {
        const markers = ((currentStudio.hearing && currentStudio.hearing.log_notes) || {}).markers || [];
        if (!markers.length) {
          body.innerHTML = '<div style="color:var(--muted);padding:18px">No clerk log notes attached to this hearing yet. Place sidecar <code>.trs</code>/<code>.xml</code>/<code>.log</code> files beside your <code>.trm</code> files or attach one via API/CLI.</div>';
          return;
        }
        body.innerHTML = markers.map((mk) => {
          const mSec = mk.offset_seconds ?? mk.elapsed_seconds;
          const canSeek = mSec !== null && mSec !== undefined;
          return (
            '<div class="turn-card" onclick="if(' + canSeek + ') seekToSec(' + (Number(mSec) || 0) + ', true)">' +
              '<div class="turn-head"><span class="turn-speaker">' + escHtml(mk.speaker || 'CLERK NOTE') + '</span>' +
              '<span class="turn-times">' + escHtml(mk.timestamp_raw || '') + ' · ' + (canSeek ? fmtTime(mSec) : 'Jump N/A') + '</span></div>' +
              '<div class="turn-body">' + escHtml(mk.text || '') + '</div>' +
            '</div>'
          );
        }).join('');
        return;
      }
      if (transcriptTab === 'segments') {
        const h = currentStudio.hearing || {};
        const segs = h.segments || [];
        body.innerHTML = '<div class="card-box"><h3>Sequential FTR Segments & Provenance</h3>' +
          '<div style="font-size:0.8rem;color:var(--muted)">Wall Clock: ' + escHtml(h.wall_clock_start || '—') + ' → ' + escHtml(h.wall_clock_end || '—') + ' · Audio SHA-256: <code>' + escHtml((h.audio_sha256 || '').slice(0, 16)) + '…</code></div>' +
          segs.map((sg) => {
            const startS = Number(sg.elapsed_start ?? sg.offset_seconds ?? 0);
            const durS = Number(sg.duration_seconds || 0);
            const chCnt = sg.channels_count || sg.channels || h.channels_count || 1;
            const codec = sg.codec_name || sg.codec || 'ftr';
            const clk = sg.wall_clock_start || sg.local_start_iso || sg.utc_start_iso || '—';
            const sr = sg.sample_rate || 24000;
            return (
              '<div class="ch-strip" onclick="seekToSec(' + startS + ', true)" style="cursor:pointer">' +
                '<div class="ch-top"><strong>#' + (sg.segment_index + 1) + ' ' + escHtml(sg.filename || '') + '</strong>' +
                '<span class="pill cyan">' + fmtTime(startS) + ' (+' + fmtTime(durS) + ')</span></div>' +
                '<div style="font-size:0.75rem;color:var(--muted)">' + escHtml(codec) + ' · ' + chCnt + 'ch @ ' + sr + 'Hz · Clock: ' + escHtml(clk) + '</div>' +
              '</div>'
            );
          }).join('') +
        '</div>';
        return;
      }

      const turns = currentStudio.turns || [];
      if (!turns.length) {
        body.innerHTML = '<div class="card-box" style="margin:12px auto;max-width:540px">' +
          '<h3>No Transcript Yet</h3>' +
          '<p style="margin:0;font-size:0.84rem;color:var(--muted)">Audio is ready for multi-channel playback! Click <strong>Transcribe</strong> in the toolbar above to run NVIDIA Nemotron-3 + Parakeet/Whisper (per-channel or mixed), or import an existing SRT/VTT/JSON transcript.</p>' +
        '</div>';
        return;
      }
      body.innerHTML = turns.map((t, idx) => (
        '<div class="turn-card" data-turn-idx="' + idx + '" data-turn-id="' + escAttr(t.turn_id || '') + '" ' +
          'data-start-ms="' + (t.start_ms || 0) + '" data-end-ms="' + (t.end_ms || t.start_ms || 0) + '" ' +
          'onclick="seekToSec(' + ((t.start_ms || 0) / 1000) + ', true)">' +
          '<div class="turn-head">' +
            '<span class="turn-speaker">' + escHtml(t.speaker || 'Speaker 1') + (t.channel_index ? ' <span class="pill cyan">Ch ' + t.channel_index + '</span>' : '') + '</span>' +
            '<span class="turn-times">' + escHtml(t.wall_clock_display || '') + ' · ' + escHtml(t.start_display || '') +
              ' <button type="button" class="sm" onclick="event.stopPropagation();promptEditTurn(' + idx + ')">✎</button></span>' +
          '</div>' +
          '<div class="turn-body">' + escHtml(t.text || '') + '</div>' +
        '</div>'
      )).join('');
    }

    let vqPanelCollapsed = false;

    function toggleVerificationPanel() {
      vqPanelCollapsed = !vqPanelCollapsed;
      renderVerificationQuestions();
    }

    function renderVerificationQuestions() {
      const bar = document.getElementById('vq-bar');
      const pill = document.getElementById('btn-vq-toggle');
      const qs = (currentStudio && currentStudio.verification_questions) || [];
      if (pill) {
        if (qs.length) {
          pill.style.display = 'inline-flex';
          pill.textContent = '❓ Verify (' + qs.length + ')';
        } else {
          pill.style.display = 'none';
        }
      }
      if (!bar) return;
      if (!qs.length || vqPanelCollapsed) {
        bar.classList.remove('open');
        bar.innerHTML = '';
        return;
      }
      bar.classList.add('open');
      bar.innerHTML =
        '<div class="vq-head"><strong>❓ Quick Verification Questions (' + qs.length + ') — Listen &amp; confirm uncertain roles or spellings</strong>' +
        '<button type="button" class="sm" onclick="toggleVerificationPanel()">Hide</button></div>' +
        qs.map((q, idx) => (
          '<div class="vq-card" data-vq-idx="' + idx + '">' +
            '<div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap">' +
              '<span class="vq-prompt">' + escHtml(q.prompt) + '</span>' +
              '<div style="display:flex;gap:5px">' +
                '<button type="button" class="sm" onclick="playSpan(' + Number(q.clip_start_sec || 0) + ', ' + Number(q.clip_end_sec || 5) + ')">▶ Play Clip (' + escHtml(q.timestamp || '00:00') + ')</button>' +
                '<button type="button" class="sm" onclick="submitVerificationAnswer(' + idx + ', \'\', true)">Dismiss</button>' +
              '</div>' +
            '</div>' +
            (q.quote ? '<div class="vq-quote">“' + escHtml(q.quote) + '”</div>' : '') +
            '<div class="vq-opts">' +
              (q.options || []).map((opt) => (
                '<button type="button" class="vq-opt-btn" onclick="submitVerificationAnswer(' + idx + ', ' + escAttr(JSON.stringify(opt)) + ', false)">' + escHtml(opt) + '</button>'
              )).join('') +
            '</div>' +
            '<div class="vq-custom-row">' +
              '<input type="text" id="vq-inp-' + idx + '" placeholder="' + escAttr(q.placeholder || 'Type exact name, role, or spelling…') + '" onkeydown="if(event.key===\'Enter\') submitVerificationAnswer(' + idx + ', this.value, false)">' +
              '<button type="button" class="sm primary" onclick="submitVerificationAnswer(' + idx + ', document.getElementById(\'vq-inp-' + idx + '\').value, false)">Apply</button>' +
            '</div>' +
          '</div>'
        )).join('');
    }

    async function submitVerificationAnswer(idx, answerVal, dismiss) {
      const qs = (currentStudio && currentStudio.verification_questions) || [];
      const q = qs[idx];
      if (!q || !currentHearingId) return;
      const ans = String(answerVal || '').trim();
      if (!dismiss && !ans) { showToast('Select an option or type a value first.', true); return; }
      showMokugyo(dismiss ? 'Dismissing question…' : 'Applying confirmation & syncing Court PDF/DOCX…');
      try {
        const res = await apiJson('/api/v1/transcript/answer-question', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            hearing_id: currentHearingId,
            question_id: q.id,
            kind: q.kind,
            answer: ans,
            target_speaker: q.target_speaker || '',
            find_text: q.find_text || '',
            dismiss: !!dismiss
          })
        });
        currentStudio = res.studio || currentStudio;
        renderTranscriptPane();
        renderVerificationQuestions();
        renderRightInspectorDetails();
        renderExportsDropdown();
        showToast(dismiss ? 'Question dismissed.' : ('Confirmed: ' + ans + ' (synced all formats).'));
      } catch (e) {
        showToast('Verification update failed: ' + e.message, true);
      } finally {
        hideMokugyo();
      }
    }

    function scrollToActiveTurn(force) {
      if (lastActiveTurn < 0) return;
      const body = document.getElementById('transcript-body');
      if (!body) return;
      const target = body.querySelector('.turn-card[data-turn-idx="' + lastActiveTurn + '"], .court-line[data-turn-idx="' + lastActiveTurn + '"]');
      if (!target) return;
      const br = body.getBoundingClientRect();
      const tr = target.getBoundingClientRect();
      const inView = tr.top >= br.top + 12 && tr.bottom <= br.bottom - 12;
      if (force || !inView) {
        target.scrollIntoView({ behavior: 'smooth', block: 'center' });
      }
    }

    function updateNowSpeakingPill(activeIdx) {
      const pill = document.getElementById('now-speaking-pill');
      const txt = document.getElementById('now-speaking-text');
      if (!pill || !txt) return;
      const turns = (currentStudio && currentStudio.turns) || [];
      if (activeIdx < 0 || !turns[activeIdx]) {
        pill.style.display = 'none';
        return;
      }
      const t = turns[activeIdx];
      pill.style.display = 'inline-flex';
      txt.textContent = (t.speaker || 'Speaker') + (t.channel_index ? (' · Ch ' + t.channel_index) : '');
    }

    function highlightActiveTurn(curMs) {
      if (!currentStudio || !Array.isArray(currentStudio.turns)) return;
      const turns = currentStudio.turns;
      let activeIdx = -1;
      for (let i = 0; i < turns.length; i++) {
        const s = Number(turns[i].start_ms || 0), e = Math.max(s + 250, Number(turns[i].end_ms || s));
        if (curMs >= s && curMs <= e) { activeIdx = i; break; }
      }
      const turnChanged = activeIdx !== lastActiveTurn;
      lastActiveTurn = activeIdx;
      updateNowSpeakingPill(activeIdx);
      const body = document.getElementById('transcript-body');
      if (!body) return;
      body.querySelectorAll('.playing').forEach((el) => {
        if (Number(el.dataset.turnIdx) !== activeIdx) {
          el.classList.remove('playing');
          el.style.removeProperty('--turn-progress');
        }
      });
      if (activeIdx >= 0) {
        const t = turns[activeIdx];
        const s = Number(t.start_ms || 0);
        const e = Math.max(s + 250, Number(t.end_ms || s + 250));
        const pct = Math.max(0, Math.min(100, ((curMs - s) / (e - s)) * 100));
        const els = body.querySelectorAll('[data-turn-idx="' + activeIdx + '"]');
        els.forEach((el) => {
          el.classList.add('playing');
          el.style.setProperty('--turn-progress', pct.toFixed(1) + '%');
        });
        if (turnChanged && playbackPlaying && document.getElementById('follow-turn-cb')?.checked && els.length) {
          scrollToActiveTurn(false);
        }
      }
    }

    function jumpTurnDelta(delta) {
      const turns = (currentStudio && currentStudio.turns) || [];
      if (!turns.length) return;
      const next = Math.max(0, Math.min(turns.length - 1, (lastActiveTurn < 0 ? 0 : lastActiveTurn + delta)));
      seekToSec((turns[next].start_ms || 0) / 1000, true);
    }

    function setRangeIn() { selectionInSec = currentPlayTime(); updateRangeLabel(); drawWaveformTimeline(); }
    function setRangeOut() { selectionOutSec = currentPlayTime(); updateRangeLabel(); drawWaveformTimeline(); }
    function clearRange() { selectionInSec = null; selectionOutSec = null; updateRangeLabel(); drawWaveformTimeline(); }
    function updateRangeLabel() {
      const lbl = document.getElementById('range-lbl');
      if (!lbl) return;
      if (selectionInSec === null && selectionOutSec === null) { lbl.textContent = 'Range: Full'; return; }
      lbl.textContent = 'Range: ' + fmtTime(selectionInSec || 0) + ' → ' + (selectionOutSec !== null ? fmtTime(selectionOutSec) : '…');
    }

    async function exportRangeClip() {
      if (!currentHearingId) return;
      const s = selectionInSec !== null ? selectionInSec : Math.max(0, currentPlayTime() - 10);
      const e = selectionOutSec !== null ? selectionOutSec : Math.min(currentDuration(), s + 20);
      showMokugyo('Extracting FTR courtroom clip…');
      try {
        const fmt = document.getElementById('clip-fmt-sel')?.value || 'mp3';
        const soloCh = channelTracks.find((t) => t.solo);
        const data = await apiJson('/api/v1/vault/clip/' + encodeURIComponent(currentHearingId), {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            start_time: Math.min(s, e),
            end_time: Math.max(s + 0.5, e),
            output_format: fmt,
            channel_index: soloCh ? soloCh.index : null
          })
        });
        showToast('Clip saved: ' + data.filename);
        if (data.download_url) window.open(data.download_url, '_blank');
      } catch (err) {
        showToast('Clip export failed: ' + err.message, true);
      } finally { hideMokugyo(); }
    }

    function renderRightInspectorDetails() {
      const unsureBox = document.getElementById('unsure-speakers-box');
      const unsure = (currentStudio && currentStudio.unsure_turns) || [];
      if (unsureBox) {
        if (!unsure.length) {
          unsureBox.innerHTML = '<div style="font-size:0.78rem;color:var(--muted)">No ambiguous speaker clusters queued.</div>';
        } else {
          unsureBox.innerHTML = unsure.slice(0, 8).map((u) => (
            '<div class="ch-strip">' +
              '<div class="ch-top"><strong>' + escHtml(u.speaker) + '</strong><span class="pill">' + escHtml(u.start_display || '') + '</span></div>' +
              '<div style="font-size:0.74rem;color:var(--muted)">' + escHtml(u.excerpt || '') + '</div>' +
              '<div style="display:flex;gap:5px"><button type="button" class="sm" onclick="playSpan(' + (u.start_ms / 1000) + ', ' + ((u.end_ms || u.start_ms + 4000) / 1000) + ')">▶ Hear</button>' +
              '<button type="button" class="sm" onclick="promptRenameSpeaker(\'' + escAttr(u.speaker) + '\')">Rename</button></div>' +
            '</div>'
          )).join('');
        }
      }
      const intelBox = document.getElementById('intel-box');
      const an = (currentStudio && currentStudio.analysis) || {};
      if (intelBox) {
        if (!an.gist) {
          intelBox.innerHTML = '<div style="font-size:0.78rem;color:var(--muted)">Click <strong>Analyze Hearing</strong> to summarize procedural points & flags.</div>';
        } else {
          const flagsHtml = (an.noteworthy_flags || []).map((fl) => (
            '<div style="margin-top:4px"><span class="pill ' + (fl.severity === 'high' ? 'red' : 'gold') + '">' + escHtml(fl.label) + ' (' + fl.match_count + ')</span> ' +
            (fl.evidence || []).slice(0, 2).map((ev) => '<button type="button" class="sm" onclick="seekToSec(' + ((ev.start_ms || 0) / 1000) + ', true)">▶ ' + escHtml(ev.speaker) + '</button>').join(' ') + '</div>'
          )).join('');
          intelBox.innerHTML = '<div style="font-size:0.80rem;line-height:1.45">' + escHtml(an.gist) + '</div>' +
            '<div style="font-size:0.74rem;color:var(--cyan)">Tone: ' + escHtml(an.sentiment || '') + '</div>' + flagsHtml;
        }
      }
    }

    let docViewerState = { items: [], activeIdx: 0, rawText: '', rawMode: false };

    function renderExportsDropdown() {
      const box = document.getElementById('exports-strip');
      if (!box) return;
      const items = (currentStudio && currentStudio.exports) || [];
      box.innerHTML = items.map((ex, i) => (
        '<button type="button" class="export-pill-btn" onclick="openDocViewer(' + i + ')" title="Preview &amp; download ' +
        escAttr(ex.filename || ex.label) + '">' + escHtml(ex.label) + '</button>'
      )).join('');
    }

    function _appendQueryParam(url, key, val) {
      return url + (url.indexOf('?') >= 0 ? '&' : '?') + encodeURIComponent(key) + '=' + encodeURIComponent(val);
    }

    function _renderSimpleMarkdown(mdText) {
      const lines = String(mdText || '').replace(/\r\n/g, '\n').split('\n');
      let html = '';
      let inCode = false;
      for (const line of lines) {
        if (line.trim().startsWith('```')) {
          html += inCode ? '</code></pre>' : '<pre><code>';
          inCode = !inCode;
          continue;
        }
        if (inCode) { html += escHtml(line) + '\n'; continue; }
        const trimmed = line.trim();
        if (!trimmed) { html += '<div style="height:8px"></div>'; continue; }
        if (/^---+$/.test(trimmed)) { html += '<hr>'; continue; }
        let body = escHtml(line)
          .replace(/`([^`]+)`/g, '<code>$1</code>')
          .replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>')
          .replace(/\*([^*]+)\*/g, '<em>$1</em>');
        if (trimmed.startsWith('### ')) html += '<h3>' + body.replace(/^\s*###\s+/, '') + '</h3>';
        else if (trimmed.startsWith('## ')) html += '<h2>' + body.replace(/^\s*##\s+/, '') + '</h2>';
        else if (trimmed.startsWith('# ')) html += '<h1>' + body.replace(/^\s*#\s+/, '') + '</h1>';
        else html += '<p style="margin:0 0 6px">' + body + '</p>';
      }
      if (inCode) html += '</code></pre>';
      return html;
    }

    async function openDocViewer(idx) {
      const items = (currentStudio && currentStudio.exports) || [];
      if (!items.length) return;
      docViewerState.items = items;
      docViewerState.activeIdx = Math.max(0, Math.min(idx || 0, items.length - 1));
      docViewerState.rawMode = false;
      const dlg = document.getElementById('dlg-doc-viewer');
      if (dlg && !dlg.open) dlg.showModal();
      await loadDocViewerItem(docViewerState.activeIdx);
    }

    function toggleDocViewerRaw() {
      docViewerState.rawMode = !docViewerState.rawMode;
      renderDocViewerText();
    }

    function renderDocViewerText() {
      const stage = document.getElementById('doc-viewer-stage');
      const ex = docViewerState.items[docViewerState.activeIdx];
      if (!stage || !ex) return;
      const isMd = ex.kind === 'court_md' || ex.kind === 'timestamped_md' || (ex.filename || '').toLowerCase().endsWith('.md');
      const rawBtn = document.getElementById('doc-viewer-raw-btn');
      if (rawBtn) {
        rawBtn.style.display = isMd ? 'inline-flex' : 'none';
        rawBtn.textContent = docViewerState.rawMode ? 'Rendered' : 'Raw Markdown';
      }
      if (isMd && !docViewerState.rawMode) {
        stage.innerHTML = '<article class="doc-viewer-md">' + _renderSimpleMarkdown(docViewerState.rawText) + '</article>';
      } else {
        stage.innerHTML = '<pre class="doc-viewer-pre">' + escHtml(docViewerState.rawText) + '</pre>';
      }
    }

    async function copyDocViewerText() {
      if (!docViewerState.rawText) return;
      try {
        await navigator.clipboard.writeText(docViewerState.rawText);
        showToast('Copied document text to clipboard.');
      } catch (e) {
        showToast('Copy failed: ' + e.message, true);
      }
    }

    async function loadDocViewerItem(idx) {
      const items = docViewerState.items || [];
      const ex = items[idx];
      if (!ex) return;
      docViewerState.activeIdx = idx;
      docViewerState.rawText = '';
      const titleEl = document.getElementById('doc-viewer-title');
      const metaEl = document.getElementById('doc-viewer-meta');
      const dlLink = document.getElementById('doc-viewer-download');
      const openLink = document.getElementById('doc-viewer-open');
      const copyBtn = document.getElementById('doc-viewer-copy');
      const rawBtn = document.getElementById('doc-viewer-raw-btn');
      const tabsEl = document.getElementById('doc-viewer-tabs');
      const stage = document.getElementById('doc-viewer-stage');

      const kb = ex.size_bytes ? (Math.max(1, Math.round(ex.size_bytes / 1024)) + ' KB') : '';
      if (titleEl) titleEl.textContent = ex.label || ex.filename || 'Document Preview';
      if (metaEl) metaEl.textContent = [ex.filename || '', kb].filter(Boolean).join(' · ');
      const dlUrl = _appendQueryParam(ex.url, 'download', '1');
      if (dlLink) { dlLink.href = dlUrl; dlLink.setAttribute('download', ex.filename || ''); }
      const previewUrl = ex.kind === 'docx' ? _appendQueryParam(ex.url, 'preview', 'html') : ex.url;
      if (openLink) { openLink.href = previewUrl; }
      if (tabsEl) {
        tabsEl.innerHTML = items.map((it, i) => (
          '<button type="button" class="doc-viewer-tab' + (i === idx ? ' active' : '') + '" onclick="loadDocViewerItem(' + i + ')">' + escHtml(it.label) + '</button>'
        )).join('');
      }
      if (copyBtn) copyBtn.style.display = 'none';
      if (rawBtn) rawBtn.style.display = 'none';
      if (!stage) return;

      if (ex.kind === 'pdf') {
        stage.innerHTML = '<iframe class="doc-viewer-frame" src="' + escAttr(ex.url) + '#view=FitH" title="' + escAttr(ex.label || 'PDF Preview') + '"></iframe>';
        return;
      }
      if (ex.kind === 'docx') {
        stage.innerHTML = '<iframe class="doc-viewer-frame" sandbox="allow-same-origin" src="' + escAttr(previewUrl) + '" title="' + escAttr(ex.label || 'DOCX Preview') + '"></iframe>';
        return;
      }
      stage.innerHTML = '<div style="padding:28px;text-align:center;color:var(--muted)">Loading document preview…</div>';
      try {
        const res = await fetch(ex.url, { headers: authHeaders() });
        if (!res.ok) throw new Error('HTTP ' + res.status);
        let text = await res.text();
        if (ex.kind === 'json') {
          try { text = JSON.stringify(JSON.parse(text), null, 2); } catch (_) {}
        }
        docViewerState.rawText = text;
        if (copyBtn) copyBtn.style.display = 'inline-flex';
        renderDocViewerText();
      } catch (e) {
        stage.innerHTML = '<div style="padding:28px;color:#fecaca">Preview error: ' + escHtml(e.message) + '</div>';
      }
    }

    (function initLightDismissFallback() {
      if (!('closedBy' in HTMLDialogElement.prototype)) {
        document.addEventListener('pointerdown', (e) => {
          document.querySelectorAll('dialog[closedby="any"][open]').forEach((dlg) => {
            const r = dlg.getBoundingClientRect();
            dlg._pressedOutside = e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom;
          });
        });
        document.addEventListener('pointerup', (e) => {
          document.querySelectorAll('dialog[closedby="any"][open]').forEach((dlg) => {
            const r = dlg.getBoundingClientRect();
            const out = e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom;
            if (dlg._pressedOutside && out) dlg.close();
            dlg._pressedOutside = false;
          });
        });
      }
    })();

    function playSpan(startSec, endSec) {
      segmentStopAt = Math.max(startSec + 0.4, endSec);
      segmentLoopStart = null;
      seekToSec(startSec, true);
    }

    async function triggerTranscribe() {
      if (!currentHearingId) return;
      const mode = document.getElementById('tx-ch-mode')?.value || 'smart_best';
      const prof = mode === 'fast_mix' ? 'fast' : 'dual';
      showMokugyo('Transcribing FTR hearing locally (Nemotron-3 + Dual ASR + Qwen3.8)…');
      try {
        const startRes = await apiJson('/api/v1/transcribe', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ hearing_id: currentHearingId, channel_mode: mode, profile: prof, async: true })
        });
        let res = startRes;
        if (startRes.job_id && startRes.state === 'running') {
          while (true) {
            await new Promise((r) => setTimeout(r, 2000));
            const st = await apiJson('/api/v1/transcribe/status/' + encodeURIComponent(startRes.job_id));
            if (st.state === 'running') {
              const sec = Math.round(st.elapsed_seconds || 0);
              showMokugyo('Transcribing locally (Nemotron-3 + Dual ASR)… ' + sec + 's');
              continue;
            }
            if (st.state === 'error') {
              throw new Error(st.error || 'Transcription job failed.');
            }
            res = st.result || {};
            break;
          }
        }
        if (res.status === 'transcription_mcp_not_installed') {
          showToast(res.message, true);
        } else {
          showToast('Transcribed ' + (res.turn_count || 0) + ' turns (' + (res.channel_mode || mode) + ').');
          await selectHearing(currentHearingId);
        }
      } catch (e) { showToast('Transcription error: ' + e.message, true); }
      finally { hideMokugyo(); }
    }

    async function runAnalyzeHearing() {
      if (!currentHearingId) return;
      showMokugyo('Analyzing hearing intelligence…');
      try {
        const res = await apiJson('/api/v1/analyze', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ hearing_id: currentHearingId })
        });
        if (currentStudio) currentStudio.analysis = res.analysis;
        renderRightInspectorDetails();
        showToast('Hearing summary updated.');
      } catch (e) { showToast(e.message, true); }
      finally { hideMokugyo(); }
    }

    async function promptEditTurn(turnIndex) {
      const turns = (currentStudio && currentStudio.turns) || [];
      const t = turns[turnIndex];
      if (!t) return;
      const nextText = window.prompt('Edit turn text (non-destructive; raw text is preserved):', t.text || '');
      if (nextText === null || nextText === t.text) return;
      try {
        const res = await apiJson('/api/v1/transcript/edit', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ hearing_id: currentHearingId, turn_edits: [{ turn_index: turnIndex, text: nextText }] })
        });
        currentStudio = res.studio || currentStudio;
        renderTranscriptPane();
        showToast('Saved transcript edit across all formats.');
      } catch (e) { showToast(e.message, true); }
    }

    async function promptRenameSpeaker(oldName) {
      const cur = oldName || window.prompt('Current speaker name to rename:') || '';
      if (!cur) return;
      const next = window.prompt('New speaker name/title for "' + cur + '":', cur);
      if (!next || next === cur) return;
      try {
        const res = await apiJson('/api/v1/transcript/edit', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ hearing_id: currentHearingId, rename_speaker_from: cur, rename_speaker_to: next })
        });
        currentStudio = res.studio || currentStudio;
        renderTranscriptPane();
        renderRightInspectorDetails();
        showToast('Renamed speaker "' + cur + '" → "' + next + '"');
      } catch (e) { showToast(e.message, true); }
    }

    async function promptAiModify() {
      if (!currentHearingId) return;
      const instr = window.prompt('Describe speaker or transcript modifications (e.g., "Rename COUNSEL to Ms. Mayberry, fix \'McGregor\' to \'Mayberry\'"):');
      if (!instr) return;
      showMokugyo('Planning AI transcript edits with local LLM…');
      try {
        const res = await apiJson('/api/v1/transcript/ai-modify', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ hearing_id: currentHearingId, instruction: instr, apply: true })
        });
        currentStudio = res.studio || currentStudio;
        renderTranscriptPane();
        renderRightInspectorDetails();
        renderExportsDropdown();
        const eng = (res.plan && res.plan.engine) ? (' via ' + res.plan.engine) : '';
        showToast('AI Modify applied ' + (res.edits_applied || 0) + ' update(s)' + eng + '.');
      } catch (e) { showToast(e.message, true); }
      finally { hideMokugyo(); }
    }

    async function reanalyzeSpeakers() {
      if (!currentHearingId) return;
      showMokugyo('Running de-biased speaker inference & turn-boundary repair…');
      try {
        const res = await apiJson('/api/v1/transcript/reanalyze', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ hearing_id: currentHearingId })
        });
        currentStudio = res.studio || currentStudio;
        renderTranscriptPane();
        renderVerificationQuestions();
        renderRightInspectorDetails();
        renderExportsDropdown();
        const mdl = res.llm_model ? (' via ' + res.llm_model) : ' (local heuristics)';
        showToast('Re-analyzed speakers (' + (res.turns_updated || res.speakers_updated || 0) + ' turn updates' + mdl + ').');
      } catch (e) { showToast(e.message, true); }
      finally { hideMokugyo(); }
    }

    function openImportDialog() {
      const d = document.getElementById('dlg-import');
      if (d && !d.open) d.showModal();
    }
    async function submitImportForm(ev) {
      ev.preventDefault();
      const d = document.getElementById('dlg-import');
      const src = document.getElementById('imp-source').value.trim();
      if (!src) return;
      if (d && d.open) d.close();
      showMokugyo('Inspecting & importing FTR source into SHA-256 vault…');
      try {
        const res = await apiJson('/api/v1/vault/import', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            source_path: src,
            title: document.getElementById('imp-title').value.trim() || null,
            case_number: document.getElementById('imp-case').value.trim() || null,
            judge: document.getElementById('imp-judge').value.trim() || null,
            extract_channels: document.getElementById('imp-stems').checked
          })
        });
        showToast('Imported hearing into Vault: ' + (res.title || res.hearing_id));
        await loadVaultList();
        if (res.hearing_id) await selectHearing(res.hearing_id);
      } catch (e) {
        showToast('Import failed: ' + e.message, true);
      } finally { hideMokugyo(); }
    }

    async function inspectConverterSource() {
      const p = document.getElementById('conv-source').value.trim();
      if (!p) return;
      showMokugyo('Probing FTR .trm stream & channels…');
      try {
        const res = await apiJson('/api/v1/inspect', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ source_path: p, measure_channels: true })
        });
        document.getElementById('conv-preview-box').textContent = JSON.stringify(res, null, 2);
        showToast('Detected ' + (res.channels_count || 1) + ' channel(s), ' + (res.segment_count || 1) + ' segment(s).');
      } catch (e) { showToast(e.message, true); }
      finally { hideMokugyo(); }
    }

    async function runConverterJob(ev) {
      ev.preventDefault();
      const p = document.getElementById('conv-source').value.trim();
      if (!p) return;
      showMokugyo('Converting FTR audio across CPU budget…');
      try {
        const res = await apiJson('/api/v1/convert', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            source_path: p,
            output_dir: document.getElementById('conv-outdir').value.trim() || null,
            output_format: document.getElementById('conv-fmt').value,
            separate_channels: document.getElementById('conv-stems').checked,
            also_create_mix: document.getElementById('conv-mix').checked,
            include_silent_channels: document.getElementById('conv-silent').checked,
            mono: document.getElementById('conv-mono').checked,
            start_time: document.getElementById('conv-start').value.trim() || null,
            end_time: document.getElementById('conv-end').value.trim() || null,
            resource_profile: document.getElementById('conv-profile').value
          })
        });
        document.getElementById('conv-preview-box').textContent = JSON.stringify(res, null, 2);
        showToast('Converted ' + ((res.files && res.files.length) || 0) + ' audio file(s).');
      } catch (e) { showToast('Convert error: ' + e.message, true); }
      finally { hideMokugyo(); }
    }

    let activeScanId = null;
    let lastScanSessions = [];

    async function loadScannerRoots() {
      const box = document.getElementById('scanner-roots-box');
      if (!box) return;
      try {
        const res = await apiJson('/api/v1/scanner/roots');
        const roots = res.roots || [];
        box.innerHTML = roots.map((r, i) => (
          '<label class="scanner-root-chip"><input type="checkbox" class="scan-root-cb" value="' + escAttr(r.path) + '"' +
          (r.default_checked ? ' checked' : '') + '> <span>' + escHtml(r.label) + '</span> <code style="font-size:0.70rem;color:var(--muted)">' + escHtml(r.path) + '</code></label>'
        )).join('') || '<span style="font-size:0.8rem;color:var(--muted)">Enter a custom folder path below to scan.</span>';
      } catch (e) {
        box.innerHTML = '<span style="font-size:0.8rem;color:#fecaca">Could not load default scan locations: ' + escHtml(e.message) + '</span>';
      }
    }

    async function startFtrScan() {
      const roots = [];
      document.querySelectorAll('.scan-root-cb:checked').forEach((cb) => { if (cb.value) roots.push(cb.value); });
      const custom = (document.getElementById('scanner-custom-path')?.value || '').trim();
      if (custom) roots.unshift(custom);
      const query = (document.getElementById('scanner-query')?.value || '').trim();
      const includeZips = !!document.getElementById('scanner-include-zips')?.checked;
      const includeFtrAudio = !!document.getElementById('scanner-include-audio')?.checked;

      const statusEl = document.getElementById('scanner-status');
      const resultsEl = document.getElementById('scanner-results');
      const btnStart = document.getElementById('btn-scan-start');
      const btnCancel = document.getElementById('btn-scan-cancel');
      if (btnStart) btnStart.disabled = true;
      if (btnCancel) btnCancel.style.display = 'inline-flex';
      if (statusEl) statusEl.textContent = 'Starting FTR scan…';
      if (resultsEl) resultsEl.innerHTML = '';

      try {
        const startRes = await apiJson('/api/v1/scanner/start', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ roots, query, include_zips: includeZips, include_ftr_audio: includeFtrAudio })
        });
        activeScanId = startRes.scan_id;
        while (activeScanId) {
          await new Promise((r) => setTimeout(r, 700));
          const st = await apiJson('/api/v1/scanner/status/' + encodeURIComponent(activeScanId));
          if (statusEl) {
            statusEl.textContent = (st.state === 'running' ? 'Scanning… ' : ('Scan ' + st.state + ' · ')) +
              (st.dirs_scanned || 0) + ' folders · ' + (st.files_checked || 0) + ' files · ' +
              (st.sessions_found || 0) + ' FTR match(es) (' + (st.elapsed_seconds || 0) + 's)' +
              (st.state === 'running' && st.current_dir ? (' — ' + st.current_dir) : '');
          }
          if (st.state !== 'running') {
            activeScanId = null;
            if (st.state === 'error') throw new Error(st.error || 'Scan failed');
            renderScannerResults(st.result || {});
            break;
          }
        }
      } catch (e) {
        if (statusEl) statusEl.textContent = 'Scan error: ' + e.message;
        showToast('FTR scan error: ' + e.message, true);
      } finally {
        activeScanId = null;
        if (btnStart) btnStart.disabled = false;
        if (btnCancel) btnCancel.style.display = 'none';
      }
    }

    async function cancelFtrScan() {
      if (!activeScanId) return;
      try {
        await apiJson('/api/v1/scanner/cancel', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ scan_id: activeScanId })
        });
      } catch (_) {}
    }

    function renderScannerResults(res) {
      const box = document.getElementById('scanner-results');
      const batchBtn = document.getElementById('btn-scan-import-all');
      if (!box) return;
      const sessions = res.sessions || [];
      lastScanSessions = sessions;
      const newItems = sessions.filter((s) => !s.already_in_vault);
      if (batchBtn) {
        batchBtn.style.display = newItems.length > 0 ? 'inline-flex' : 'none';
        batchBtn.textContent = '+ Import All New (' + newItems.length + ')';
      }
      if (!sessions.length) {
        box.innerHTML = '<div style="font-size:0.82rem;color:var(--muted);padding:8px 0">No matching FTR (.trm / .zip) sessions found in the selected locations.</div>';
        return;
      }
      box.innerHTML = sessions.map((s, idx) => (
        '<div class="ch-strip" style="padding:10px 12px;gap:6px">' +
          '<div class="ch-top">' +
            '<div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap">' +
              '<strong>' + escHtml(s.title) + '</strong>' +
              (s.already_in_vault
                ? '<span class="pill">In Vault</span>'
                : '<span class="pill cyan">NEW</span>') +
              (s.case_hint ? '<span class="pill gold">' + escHtml(s.case_hint) + '</span>' : '') +
              (s.has_log_notes ? '<span class="pill">Clerk Notes</span>' : '') +
              '<span class="pill">' + (s.segment_count || 1) + ' seg · ' + (s.size_mb || 0) + ' MB</span>' +
            '</div>' +
            '<div style="display:flex;gap:6px">' +
              '<button type="button" class="sm' + (s.already_in_vault ? '' : ' primary') + '" onclick="importScannedSession(' + idx + ')">' +
                (s.already_in_vault ? 'Re-Import' : '+ Import') +
              '</button>' +
            '</div>' +
          '</div>' +
          '<div style="font-size:0.74rem;color:var(--muted);word-break:break-all"><code>' + escHtml(s.import_path) + '</code></div>' +
        '</div>'
      )).join('');
    }

    async function importScannedSession(idx) {
      const s = lastScanSessions[idx];
      if (!s) return;
      showMokugyo('Importing ' + (s.title || 'FTR session') + ' into SHA-256 vault…');
      try {
        const res = await apiJson('/api/v1/vault/import', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            source_path: s.import_path,
            title: s.title || null,
            case_number: s.case_hint || null,
            extract_channels: true
          })
        });
        s.already_in_vault = true;
        renderScannerResults({ sessions: lastScanSessions });
        await loadVaultList();
        showToast('Imported: ' + (res.title || s.title));
      } catch (e) {
        showToast('Import failed: ' + e.message, true);
      } finally {
        hideMokugyo();
      }
    }

    async function importAllNewScanned() {
      const pending = lastScanSessions.map((s, idx) => ({ s, idx })).filter((x) => !x.s.already_in_vault);
      if (!pending.length) return;
      let ok = 0;
      for (let i = 0; i < pending.length; i++) {
        const { s } = pending[i];
        showMokugyo('Batch importing (' + (i + 1) + '/' + pending.length + '): ' + (s.title || s.import_path) + '…');
        try {
          await apiJson('/api/v1/vault/import', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
              source_path: s.import_path,
              title: s.title || null,
              case_number: s.case_hint || null,
              extract_channels: true
            })
          });
          s.already_in_vault = true;
          ok++;
        } catch (e) {
          showToast('Skipped ' + (s.title || '') + ': ' + e.message, true);
        }
      }
      hideMokugyo();
      renderScannerResults({ sessions: lastScanSessions });
      await loadVaultList();
      showToast('Batch imported ' + ok + ' of ' + pending.length + ' FTR hearing(s).');
    }

    async function loadSearchFoldersAndWatch() {
      loadScannerRoots();
      try {
        const [fRes, wRes] = await Promise.all([apiJson('/api/v1/search-folders'), apiJson('/api/v1/watcher')]);
        const list = document.getElementById('folders-list');
        if (list) {
          const items = fRes.folders || [];
          list.innerHTML = items.length ? items.map((f) => (
            '<div class="ch-strip"><div class="ch-top"><strong>' + escHtml(f.name) + '</strong><button type="button" class="sm" onclick="scanSingleFolder(\'' + escAttr(f.path) + '\')">Scan</button></div>' +
            '<div style="font-size:0.75rem;color:var(--muted)"><code>' + escHtml(f.path) + '</code></div></div>'
          )).join('') : '<div style="color:var(--muted);font-size:0.82rem">No Search Folders added yet.</div>';
        }
        const wb = document.getElementById('watch-status-pre');
        if (wb) wb.textContent = JSON.stringify(wRes, null, 2);
      } catch (e) { showToast(e.message, true); }
    }

    async function addSearchFolderPrompt() {
      const p = document.getElementById('sf-new-path').value.trim();
      if (!p) return;
      try {
        await apiJson('/api/v1/search-folders', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ folder_path: p }) });
        document.getElementById('sf-new-path').value = '';
        await loadSearchFoldersAndWatch();
        showToast('Search Folder added.');
      } catch (e) { showToast(e.message, true); }
    }

    async function scanSingleFolder(p) {
      showMokugyo('Scanning FTR Search Folder…');
      try {
        const res = await apiJson('/api/v1/search-folders/scan', {
          method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ folder_path: p })
        });
        document.getElementById('watch-status-pre').textContent = JSON.stringify(res, null, 2);
        showToast('Found ' + ((res.sessions && res.sessions.length) || 0) + ' FTR session(s).');
      } catch (e) { showToast(e.message, true); }
      finally { hideMokugyo(); }
    }

    async function loadPolicyStatus() {
      try {
        const res = await apiJson('/api/v1/policy');
        document.getElementById('policy-pre').textContent = JSON.stringify(res, null, 2);
      } catch (e) { showToast(e.message, true); }
    }

    async function loadHostingStatus() {
      try {
        const [hRes, eco] = await Promise.all([apiJson('/api/v1/hosting'), apiJson('/api/v1/ecosystem')]);
        document.getElementById('hosting-pre').textContent = JSON.stringify({ hosting: hRes, ecosystem: eco }, null, 2);
        const btn = document.getElementById('btn-toggle-hosting');
        if (btn) btn.textContent = (hRes.mode === 'intranet') ? 'Switch to Local-Only (127.0.0.1)' : 'Enable Intranet LAN + Bearer Auth';
      } catch (e) { showToast(e.message, true); }
    }

    async function toggleHostingMode() {
      try {
        const cur = await apiJson('/api/v1/hosting');
        const nextMode = cur.mode === 'intranet' ? 'local_only' : 'intranet';
        const res = await apiJson('/api/v1/hosting', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ mode: nextMode })
        });
        showToast('Hosting mode updated to ' + res.mode);
        await loadHostingStatus();
      } catch (e) { showToast(e.message, true); }
    }

    // Canvas scrubbing & keyboard shortcuts
    function initCanvasScrub() {
      const c = document.getElementById('ftr-waveform-canvas');
      if (!c) return;
      let dragging = false;
      const seekAtEv = (ev) => {
        const r = c.getBoundingClientRect();
        const ratio = Math.max(0, Math.min(1, (ev.clientX - r.left) / Math.max(1, r.width)));
        seekToSec(ratio * currentDuration(), false);
      };
      c.addEventListener('pointerdown', (ev) => { dragging = true; seekAtEv(ev); try { c.setPointerCapture(ev.pointerId); } catch {} });
      c.addEventListener('pointermove', (ev) => { if (dragging) seekAtEv(ev); });
      c.addEventListener('pointerup', () => { dragging = false; });
    }

    document.addEventListener('keydown', (ev) => {
      const tag = (ev.target && ev.target.tagName || '').toUpperCase();
      if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return;
      if (ev.key === ' ') { ev.preventDefault(); togglePlayPause(); }
      else if (ev.key === 't' || ev.key === 'T') toggleTheaterMode();
      else if (ev.key === 'f' || ev.key === 'F') toggleImmersiveMode();
      else if (ev.key === 'Escape' && viewMode !== 'normal') exitSpecialMode();
      else if (ev.key === 'ArrowLeft') seekToSec(currentPlayTime() - 5, false);
      else if (ev.key === 'ArrowRight') seekToSec(currentPlayTime() + 5, false);
      else if (ev.ctrlKey && ev.key >= '1' && ev.key <= '8') {
        ev.preventDefault();
        const tr = channelTracks[Number(ev.key) - 1];
        if (tr) toggleChannelSolo(tr.index);
      } else if (ev.ctrlKey && ev.key === '0') {
        ev.preventDefault();
        clearAllSolos();
      }
    });

    async function bootDashboard() {
      initResizers();
      initCanvasScrub();
      await loadVaultList();
    }
    bootDashboard();
"""


def render_ftr_studio_html(
    *,
    canonical_url: str = CANONICAL_URL,
    service_name: str = SERVICE_NAME,
    version: str = __version__,
) -> str:
    """Render the self-contained Roshi's FTR Player & Courtroom Transcription Studio HTML."""
    title_esc = _html.escape(service_name)
    url_esc = _html.escape(canonical_url)
    blurb_esc = _html.escape(SERVICE_BLURB)
    install_widget = render_app_install_widget(app_name="Roshi's FTR Studio", canonical_url=canonical_url)

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{title_esc} — For The Record Player &amp; Studio</title>
  <link rel="icon" type="image/png" href="/assets/logo.png">
  <link rel="manifest" href="/manifest.webmanifest">
  <meta name="theme-color" content="#08101c">
  <style>{_STUDIO_CSS}</style>
</head>
<body>
  <a class="skip-link" href="#main-content">Skip to main content</a>
  <button type="button" class="immersive-exit-pill" onclick="exitSpecialMode()">Exit Immersive (Esc)</button>

  <div class="app-shell">
    <nav class="icon-rail" aria-label="FTR Studio Navigation">
      <div class="rail-brand" title="{title_esc} v{_html.escape(version)}">
        <img src="/assets/logo.png" alt="">
      </div>
      <button type="button" class="rail-btn active" data-view="studio" aria-current="page" onclick="switchWorkspace('studio')" title="FTR Player &amp; Transcript Studio">
        <span class="ico">▶</span><span>Player</span>
      </button>
      <button type="button" class="rail-btn" data-view="converter" onclick="switchWorkspace('converter')" title="Native FTR Converter &amp; Splitter">
        <span class="ico">🎛</span><span>Convert</span>
      </button>
      <button type="button" class="rail-btn" data-view="folders" onclick="switchWorkspace('folders')" title="FTR Search Folders &amp; Watch">
        <span class="ico">📁</span><span>Folders</span>
      </button>
      <button type="button" class="rail-btn" data-view="policy" onclick="switchWorkspace('policy')" title="Sealed Cases &amp; Privacy Policy">
        <span class="ico">🛡</span><span>Privacy</span>
      </button>
      <button type="button" class="rail-btn" data-view="hosting" onclick="switchWorkspace('hosting')" title="Hosting, LAN Access &amp; Ecosystem">
        <span class="ico">🌐</span><span>Host</span>
      </button>
      <div class="rail-spacer"></div>
      <div class="rail-dot" title="{url_esc} Local Sanctuary Online"></div>
    </nav>

    <div class="main-stage">
      <!-- PANEL 1: FTR PLAYER & TRANSCRIPTION STUDIO -->
      <section id="panel-studio" class="view-panel active">
        <header class="studio-topbar">
          <div class="topbar-left">
            <span id="studio-active-title" class="topbar-title">Roshi's FTR Player Studio</span>
            <span id="pill-location" class="pill cyan">Courtroom</span>
            <span id="pill-case" class="pill gold">Unlinked Case</span>
            <span id="pill-segs" class="pill">0 segs · 0ch</span>
          </div>
          <div class="topbar-controls" role="toolbar" aria-label="Workspace Layout">
            <button id="btn-layout-left" type="button" class="sm" aria-pressed="true" onclick="toggleLeftPane()">◀ Vault</button>
            <button id="btn-layout-right" type="button" class="sm" aria-pressed="true" onclick="toggleRightPane()">Mixer ▶</button>
            <button id="btn-layout-compact" type="button" class="sm" aria-pressed="false" onclick="toggleCompactMode()" title="Compact FTR monitor bar">Compact</button>
            <button id="btn-layout-theater" type="button" class="sm" aria-pressed="false" onclick="toggleTheaterMode()" title="Theater Mode (T)">Theater (T)</button>
            <button id="btn-layout-fullscreen" type="button" class="sm" aria-pressed="false" onclick="toggleImmersiveMode()" title="Immersive Fullscreen (F)">Fullscreen (F)</button>
          </div>
        </header>

        <div id="studio-grid" class="studio-grid" data-left-collapsed="false" data-right-collapsed="false">
          <!-- Left Explorer -->
          <aside class="explorer" aria-label="FTR Hearings Vault">
            <div class="pane-head">
              <h2>Hearings Vault</h2>
              <div style="display:flex;gap:5px">
                <button type="button" class="sm" onclick="switchWorkspace('folders')" title="Scan computer & drives for other FTR recordings">🔍 Scan</button>
                <button type="button" class="sm primary" onclick="openImportDialog()">+ Import</button>
              </div>
            </div>
            <div class="search-box">
              <div class="search-row">
                <input id="vault-search-inp" type="search" placeholder="Search transcripts, cases, clerk notes…" onkeydown="if(event.key==='Enter') loadVaultList(this.value)">
                <button type="button" class="sm" onclick="loadVaultList(document.getElementById('vault-search-inp').value)">Go</button>
              </div>
            </div>
            <div id="vault-list" class="vault-list"></div>
          </aside>

          <div id="resizer-left" class="pane-resizer" role="separator" aria-orientation="vertical" aria-label="Resize Vault panel" tabindex="0"></div>

          <!-- Center Stage -->
          <main id="main-content" class="studio-pane" tabindex="-1">
            <div class="player-deck">
              <div class="clocks-row">
                <div class="clock-group">
                  <button id="wall-clock-btn" type="button" class="wall-clock-btn" title="Courtroom Wall Clock (TUTC/TLOC)">--:--:--</button>
                  <span id="elapsed-clock" class="elapsed-clock">00:00:00.0</span>
                  <span id="dur-clock" class="dur-clock">/ 00:00:00.0</span>
                </div>
                <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap">
                  <span id="range-lbl" class="pill">Range: Full</span>
                  <button type="button" class="sm" onclick="setRangeIn()">In [</button>
                  <button type="button" class="sm" onclick="setRangeOut()">Out ]</button>
                  <button type="button" class="sm" onclick="clearRange()">Clear</button>
                  <select id="clip-fmt-sel" style="width:auto;padding:3px 6px;font-size:0.76rem">
                    <option value="mp3">MP3</option>
                    <option value="wav">WAV</option>
                    <option value="m4a">M4A</option>
                  </select>
                  <button type="button" class="sm primary" onclick="exportRangeClip()">✂ Save Clip</button>
                </div>
              </div>

              <div class="wave-wrap">
                <canvas id="ftr-waveform-canvas" aria-label="Synchronized FTR audio waveform"></canvas>
              </div>

              <div class="transport-bar" role="toolbar" aria-label="Playback Controls">
                <button type="button" class="sm" onclick="jumpTurnDelta(-1)" title="Previous turn">⏮ Turn</button>
                <button type="button" class="sm" onclick="seekToSec(currentPlayTime() - 5, false)">⏪ -5s</button>
                <button id="btn-play-pause" type="button" class="primary" onclick="togglePlayPause()">▶ Play</button>
                <button type="button" class="sm" onclick="seekToSec(currentPlayTime() + 5, false)">⏩ +5s</button>
                <button type="button" class="sm" onclick="jumpTurnDelta(1)" title="Next turn">Turn ⏭</button>
                <label style="display:inline-flex;align-items:center;gap:4px;font-size:0.75rem;color:var(--muted)">
                  Speed
                  <select onchange="setSpeed(this.value)" style="width:auto;padding:3px 6px;font-size:0.75rem">
                    <option value="0.5">0.5x</option>
                    <option value="0.75">0.75x</option>
                    <option value="1" selected>1.0x</option>
                    <option value="1.25">1.25x</option>
                    <option value="1.5">1.5x</option>
                    <option value="1.75">1.75x</option>
                    <option value="2">2.0x</option>
                  </select>
                </label>
                <label style="display:inline-flex;align-items:center;gap:4px;font-size:0.74rem;color:var(--muted);cursor:pointer" title="Auto-scroll transcript along with audio playback">
                  <input id="follow-turn-cb" type="checkbox" checked style="accent-color:var(--cyan)"> Follow
                </label>
                <button type="button" id="now-speaking-pill" class="now-speaking-pill" style="display:none" onclick="scrollToActiveTurn(true)" title="Center currently playing turn">
                  ● <span id="now-speaking-text">—</span>
                </button>
                <label style="display:inline-flex;align-items:center;gap:4px;font-size:0.74rem;color:var(--muted)">
                  <input id="chk-backspace-pause" type="checkbox"> Backspace -2s
                </label>
              </div>
            </div>

            <div class="transcript-section">
              <div class="workbench-bar" role="toolbar" aria-label="Transcript &amp; Court Views">
                <div class="tabs-row" role="tablist">
                  <button type="button" class="sm tx-tab active" role="tab" aria-selected="true" data-tab="turns" onclick="switchTranscriptTab('turns')">Transcript</button>
                  <button type="button" class="sm tx-tab" role="tab" aria-selected="false" data-tab="court" onclick="switchTranscriptTab('court')">28-Line Court</button>
                  <button type="button" class="sm tx-tab" role="tab" aria-selected="false" data-tab="logs" onclick="switchTranscriptTab('logs')">Log Notes</button>
                  <button type="button" class="sm tx-tab" role="tab" aria-selected="false" data-tab="segments" onclick="switchTranscriptTab('segments')">Segments</button>
                </div>
                <div style="display:flex;align-items:center;gap:5px;flex-wrap:wrap">
                  <select id="tx-ch-mode" style="width:auto;padding:3px 6px;font-size:0.75rem" title="Choose transcription quality &amp; channel mode">
                    <option value="smart_best" selected>★ Best Quality (Recommended) — Multi-Mic + Dual ASR</option>
                    <option value="per_channel">High (Missing Mic / Crosstalk) — Per-Channel Isolated</option>
                    <option value="mix">Balanced — Conditioned Mix + Dual ASR</option>
                    <option value="fast_mix">Fastest — Quick Single-Pass Draft</option>
                  </select>
                  <button type="button" class="sm primary" onclick="triggerTranscribe()">Transcribe</button>
                  <button type="button" class="sm" onclick="reanalyzeSpeakers()">Re-Analyze Speakers</button>
                  <button type="button" class="sm" onclick="promptAiModify()">AI Modify</button>
                  <button type="button" id="btn-vq-toggle" class="sm" style="display:none;border-color:rgba(212,168,83,0.55);color:var(--gold-bright)" onclick="toggleVerificationPanel()">❓ Verify</button>
                  <div id="exports-strip" style="display:inline-flex;gap:4px"></div>
                </div>
              </div>
              <div id="vq-bar" class="vq-bar" aria-label="Post-transcription speaker and spelling verification"></div>
              <div id="transcript-body" class="transcript-scroll"></div>
            </div>
          </main>

          <div id="resizer-right" class="pane-resizer" role="separator" aria-orientation="vertical" aria-label="Resize Channel Mixer &amp; Inspector" tabindex="0"></div>

          <!-- Right Inspector Rail -->
          <aside class="inspector-rail" aria-label="Multi-Channel FTR Mixer &amp; Intelligence">
            <div class="pane-head">
              <h2>FTR Channels &amp; AI</h2>
              <button type="button" class="sm" onclick="clearAllSolos()" title="Clear all channel solos (Ctrl+0)">Clear Solo</button>
            </div>
            <div class="inspector-scroll">
              <div class="card-box">
                <h3>
                  <span>Master Audio Mixer</span>
                  <button id="btn-spatial-pan" type="button" class="sm" aria-pressed="true" onclick="toggleSpatialPan()">Stereo Pan</button>
                </h3>
                <label style="display:flex;align-items:center;gap:8px;font-size:0.76rem;color:var(--muted)">
                  Master
                  <input type="range" min="0" max="150" value="100" oninput="setMasterVolume(this.value)" style="flex:1;accent-color:var(--cyan)">
                </label>
                <div id="mixer-channels-wrap" style="display:flex;flex-direction:column;gap:6px"></div>
              </div>

              <div class="card-box">
                <h3><span>Unsure Speaker Review</span></h3>
                <div id="unsure-speakers-box" style="display:flex;flex-direction:column;gap:6px"></div>
              </div>

              <div class="card-box">
                <h3><span>Hearing Intelligence</span><button type="button" class="sm" onclick="runAnalyzeHearing()">Analyze</button></h3>
                <div id="intel-box"></div>
              </div>
            </div>
          </aside>
        </div>
      </section>

      <!-- PANEL 2: FTR CONVERTER & SPLITTER -->
      <section id="panel-converter" class="view-panel">
        <header class="studio-topbar">
          <div class="topbar-left"><span class="topbar-title">Native FTR Converter &amp; Multi-Channel Splitter</span></div>
        </header>
        <div class="subview-scroll">
          <div class="subview-container">
            <div class="card-box">
              <h3>Inspect &amp; Convert Any .trm File or Sequential Hearing Folder</h3>
              <form onsubmit="runConverterJob(event)" style="display:flex;flex-direction:column;gap:10px">
                <div class="grid-2">
                  <div class="field"><label>Source .trm File or Folder Path</label><input id="conv-source" type="text" placeholder="Path to .trm file or sequential folder…" required></div>
                  <div class="field"><label>Output Directory (optional; defaults to Roshi FTR Exports)</label><input id="conv-outdir" type="text" placeholder="Leave blank for unified TWiN exports folder"></div>
                </div>
                <div class="grid-2">
                  <div class="field"><label>Target Format</label>
                    <select id="conv-fmt"><option value="wav">WAV (PCM Lossless)</option><option value="mp3">MP3 (192k)</option><option value="m4a">M4A (AAC 192k)</option><option value="flac">FLAC</option><option value="ogg">OGG Opus</option></select>
                  </div>
                  <div class="field"><label>Resource Profile (CPU/RAM Ceiling)</label>
                    <select id="conv-profile"><option value="balanced" selected>Balanced (Default &lt;=50% cores)</option><option value="gentle">Gentle (~25% cores)</option><option value="max">Max (~80% cores)</option></select>
                  </div>
                  <div class="field"><label>Start Time (elapsed 00:05:00 or courtroom wall clock 14:15:00)</label><input id="conv-start" type="text" placeholder="Optional start time"></div>
                  <div class="field"><label>End Time (elapsed or wall clock)</label><input id="conv-end" type="text" placeholder="Optional end time"></div>
                </div>
                <div style="display:flex;gap:16px;flex-wrap:wrap;font-size:0.82rem">
                  <label><input id="conv-stems" type="checkbox" checked> Extract isolated per-channel stems</label>
                  <label><input id="conv-mix" type="checkbox" checked> Create unified mixdown</label>
                  <label><input id="conv-silent" type="checkbox"> Include silent/unconnected channels</label>
                  <label><input id="conv-mono" type="checkbox"> Downmix merged file to mono</label>
                </div>
                <div style="display:flex;gap:10px">
                  <button type="button" onclick="inspectConverterSource()">1. Inspect Channels &amp; Clocks</button>
                  <button type="submit" class="primary">2. Convert &amp; Split Audio</button>
                </div>
              </form>
              <pre id="conv-preview-box" style="margin:0;padding:10px;border-radius:8px;background:rgba(7,14,25,0.9);font-size:0.76rem;max-height:320px;overflow:auto">Probe or convert results appear here.</pre>
            </div>
          </div>
        </div>
      </section>

      <!-- PANEL 3: FTR SCANNER, SEARCH FOLDERS & WATCH -->
      <section id="panel-folders" class="view-panel">
        <header class="studio-topbar"><div class="topbar-left"><span class="topbar-title">FTR Case Scanner, Search Folders &amp; Watch Automation</span></div></header>
        <div class="subview-scroll">
          <div class="subview-container">
            <div class="card-box">
              <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap">
                <h3 style="margin:0">🔍 FTR Case &amp; Drive Scanner</h3>
                <button type="button" id="btn-scan-import-all" class="sm primary" style="display:none" onclick="importAllNewScanned()">+ Import All New</button>
              </div>
              <p style="margin:0;color:var(--muted);font-size:0.82rem">Find other <code>.trm</code> courtroom hearings and <code>.zip</code> court archives across your case folders, Desktop/Downloads, and external/CD drives — grouped by session with automatic vault deduplication.</p>
              <div id="scanner-roots-box" style="display:flex;flex-wrap:wrap;gap:6px"></div>
              <div class="grid-2">
                <div class="field"><label>Additional Case / Drive Folder (optional)</label><input id="scanner-custom-path" type="text" placeholder="e.g. path to case folder or external drive…"></div>
                <div class="field"><label>Case Number / Keyword Filter (optional — leave blank for all FTRs)</label><input id="scanner-query" type="text" placeholder="e.g. case number, department, or date…" onkeydown="if(event.key==='Enter') startFtrScan()"></div>
              </div>
              <div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap">
                <button type="button" id="btn-scan-start" class="primary" onclick="startFtrScan()">🔍 Scan for FTR Recordings</button>
                <button type="button" id="btn-scan-cancel" class="sm" style="display:none" onclick="cancelFtrScan()">Cancel Scan</button>
                <label style="display:inline-flex;align-items:center;gap:6px;font-size:0.78rem;color:var(--muted)"><input id="scanner-include-zips" type="checkbox" checked> Inspect <code>.zip</code> archives</label>
                <label style="display:inline-flex;align-items:center;gap:6px;font-size:0.78rem;color:var(--muted)"><input id="scanner-include-audio" type="checkbox" checked> Include FTR-named <code>.wav/.mp3/.m4a</code> captures (≥1 MB)</label>
              </div>
              <div id="scanner-status" style="font-size:0.78rem;color:var(--cyan);min-height:18px"></div>
              <div id="scanner-results" style="display:flex;flex-direction:column;gap:8px"></div>
            </div>
            <div class="card-box">
              <h3>Registered FTR Search Folders</h3>
              <div style="display:flex;gap:8px"><input id="sf-new-path" type="text" placeholder="Courtroom archive or .trm share directory…"><button type="button" class="primary" onclick="addSearchFolderPrompt()">+ Add Folder</button></div>
              <div id="folders-list" style="display:flex;flex-direction:column;gap:8px"></div>
            </div>
            <div class="card-box">
              <h3>Watcher Status</h3>
              <pre id="watch-status-pre" style="margin:0;padding:10px;border-radius:8px;background:rgba(7,14,25,0.9);font-size:0.76rem;max-height:300px;overflow:auto"></pre>
            </div>
          </div>
        </div>
      </section>

      <!-- PANEL 4: PRIVACY POLICY -->
      <section id="panel-policy" class="view-panel">
        <header class="studio-topbar"><div class="topbar-left"><span class="topbar-title">Sealed Cases &amp; Redaction Policy</span></div></header>
        <div class="subview-scroll">
          <div class="subview-container">
            <div class="card-box">
              <h3>Local Policy Configuration (Read-Only When CLI-Locked)</h3>
              <p style="margin:0;color:var(--muted);font-size:0.84rem">Policy files live under the unified TWiN/Roshi-MCP state directory. Lock/unlock via <code>roshi-ftr-cli policy lock|unlock</code>.</p>
              <pre id="policy-pre" style="margin:0;padding:10px;border-radius:8px;background:rgba(7,14,25,0.9);font-size:0.76rem;overflow:auto"></pre>
            </div>
          </div>
        </div>
      </section>

      <!-- PANEL 5: HOSTING & ECOSYSTEM -->
      <section id="panel-hosting" class="view-panel">
        <header class="studio-topbar"><div class="topbar-left"><span class="topbar-title">Local Sanctuary Hosting &amp; Roshi Ecosystem</span></div></header>
        <div class="subview-scroll">
          <div class="subview-container">
            <div class="card-box">
              <h3>Canonical Origin: <a href="{url_esc}" style="color:var(--cyan)">{url_esc}</a></h3>
              <p style="margin:0;color:var(--muted);font-size:0.84rem">{blurb_esc}</p>
              <div><button id="btn-toggle-hosting" type="button" class="primary" onclick="toggleHostingMode()">Toggle LAN Intranet</button></div>
              <pre id="hosting-pre" style="margin:0;padding:10px;border-radius:8px;background:rgba(7,14,25,0.9);font-size:0.76rem;overflow:auto"></pre>
            </div>
          </div>
        </div>
      </section>
    </div>
  </div>

  <!-- Import FTR Dialog -->
  <dialog id="dlg-import" class="studio-dialog" aria-labelledby="dlg-import-title">
    <div class="dlg-head">
      <h3 id="dlg-import-title">Import FTR Recording or Segment Folder</h3>
      <button type="button" class="sm" onclick="document.getElementById('dlg-import').close()">✕</button>
    </div>
    <form onsubmit="submitImportForm(event)">
      <div class="field"><label>Source .trm File, Audio File, or Sequential .trm Folder</label><input id="imp-source" type="text" placeholder="Path to .trm file or folder…" required></div>
      <div class="field"><label>Hearing Title (optional)</label><input id="imp-title" type="text" placeholder="Auto-detected from folder / metadata if blank"></div>
      <div class="grid-2">
        <div class="field"><label>Case Number (optional)</label><input id="imp-case" type="text" placeholder="e.g. 26FL000123"></div>
        <div class="field"><label>Judge / Judicial Officer (optional)</label><input id="imp-judge" type="text" placeholder="Optional"></div>
      </div>
      <label style="display:flex;align-items:center;gap:8px;font-size:0.82rem;margin-bottom:14px">
        <input id="imp-stems" type="checkbox" checked> Extract discrete per-channel stems for Solo/Mute mixer
      </label>
      <div style="display:flex;justify-content:flex-end;gap:8px">
        <button type="button" onclick="document.getElementById('dlg-import').close()">Cancel</button>
        <button type="submit" class="primary">Import into Vault</button>
      </div>
    </form>
  </dialog>

  <!-- In-App Document Preview & Download Dialog -->
  <dialog id="dlg-doc-viewer" class="studio-dialog doc-viewer-dialog" closedby="any" aria-labelledby="doc-viewer-title">
    <div class="doc-viewer-head">
      <div class="doc-viewer-title-wrap">
        <h1 id="doc-viewer-title" class="doc-viewer-title">Document Preview</h1>
        <span id="doc-viewer-meta" class="doc-viewer-meta"></span>
      </div>
      <div class="doc-viewer-actions">
        <button type="button" id="doc-viewer-raw-btn" class="sm" style="display:none" onclick="toggleDocViewerRaw()">Raw Markdown</button>
        <button type="button" id="doc-viewer-copy" class="sm" style="display:none" onclick="copyDocViewerText()">Copy Text</button>
        <a id="doc-viewer-open" class="sm" href="#" target="_blank" rel="noopener" style="text-decoration:none;display:inline-flex;align-items:center;padding:5px 10px;border-radius:8px;border:1px solid var(--line);color:var(--ink);font-size:0.78rem">Open Tab ↗</a>
        <a id="doc-viewer-download" class="sm primary" href="#" download style="text-decoration:none;display:inline-flex;align-items:center;padding:5px 12px;border-radius:8px;background:var(--gold-bright);color:#09111f;font-weight:700;font-size:0.78rem">⬇ Download</a>
        <form method="dialog" style="margin:0"><button type="submit" class="sm" autofocus aria-label="Close document preview">✕ Close</button></form>
      </div>
    </div>
    <div id="doc-viewer-tabs" class="doc-viewer-tabs"></div>
    <div id="doc-viewer-stage" class="doc-viewer-stage"></div>
  </dialog>

  <!-- Zen Mokugyo Loader -->
  <div id="mokugyo-overlay" class="mokugyo-overlay" role="status" aria-live="polite">
    <div class="mokugyo-stage">
      <img class="mokugyo-fish" src="/assets/mokugyo.png" alt="Zen Mokugyo Loader">
      <img class="mokugyo-mallet" src="/assets/mokugyo-mallet.png" alt="">
    </div>
    <div id="mokugyo-msg" style="color:var(--gold-bright);font-weight:600;font-size:0.92rem">Working…</div>
  </div>

  <div id="toast-bar" class="toast-bar" role="status" aria-live="polite"></div>
  {install_widget}
  <script>{_STUDIO_JS}</script>
</body>
</html>
"""
