<!-- mcp-name: io.github.RIAEvangelist/roshi-ftr-mcp -->

<p align="center">
  <a href="https://riaevangelist.github.io/roshi-ftr-mcp/">
    <img src="assets/roshi-ftr-mcp-header.png" alt="Roshi's FTR MCP — For The Record Courtroom Audio Player, Splitter &amp; Transcript Studio" width="100%" />
  </a>
</p>

<h1 align="center">Roshi's FTR MCP</h1>

<p align="center">
  <strong>Native For The Record (<code>.trm</code>) Multi-Channel Courtroom Audio Player Studio, Stem Splitter, Converter, Clerk Log-Note Parser &amp; SHA-256 FTS5 Vault</strong><br/>
  First-class local MCP server, standalone CLI, and Player Studio for <strong>Hermes</strong>, <strong>Antigravity</strong>, <strong>Claude Code</strong>, <strong>OpenAI Codex</strong>, <strong>OpenClaw</strong>, and <strong>VS Code</strong>.
</p>

<p align="center">
  <a href="https://riaevangelist.github.io/roshi-ftr-mcp/"><strong>Documentation Site</strong></a> &middot;
  <a href="https://riaevangelist.github.io/roshi-ftr-mcp/player.html">Player Studio</a> &middot;
  <a href="https://riaevangelist.github.io/roshi-ftr-mcp/tools.html">MCP Tools</a> &middot;
  <a href="https://riaevangelist.github.io/roshi-ftr-mcp/cli.html">CLI &amp; Hosts</a> &middot;
  <a href="https://github.com/RIAEvangelist/roshi-ftr-mcp"><strong>GitHub Repository</strong></a>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/version-0.1.3-d4a853?style=flat-square" alt="Version 0.1.3" />
  <img src="https://img.shields.io/badge/python-%3E%3D3.10-38bdf8?style=flat-square" alt="Python >=3.10" />
  <img src="https://img.shields.io/badge/MCP-2.x%20stdio%20%2B%20HTTP-0ea5e9?style=flat-square" alt="MCP 2.x stdio + HTTP" />
  <img src="https://img.shields.io/badge/hosts-Hermes%20%7C%20Antigravity%20%7C%20Claude%20%7C%20Codex%20%7C%20VS%20Code-1e293b?style=flat-square" alt="Multi-AI Hosts" />
  <img src="https://img.shields.io/badge/platforms-Windows%20%7C%20macOS%20%7C%20Linux-34d399?style=flat-square" alt="Windows | macOS | Linux" />
  <img src="https://img.shields.io/badge/license-MIT-d4a853?style=flat-square" alt="MIT License" />
</p>

<p align="center">
  <strong>Available On:</strong>
  <a href="https://pypi.org/project/roshi-ftr-mcp/">PyPI</a> &middot;
  <a href="https://registry.modelcontextprotocol.io/v0.1/servers?search=io.github.RIAEvangelist/roshi-ftr-mcp">Official MCP Registry</a> &middot;
  <a href="https://github.com/RIAEvangelist/roshi-ftr-mcp/releases">GitHub Releases</a> &middot;
  <a href="https://glama.ai/mcp/servers/@RIAEvangelist/roshi-ftr-mcp"><strong>Glama Directory</strong></a>
</p>

<p align="center">
  <a href="https://glama.ai/mcp/servers/@RIAEvangelist/roshi-ftr-mcp">
    <img width="380" height="200" src="https://glama.ai/mcp/servers/@RIAEvangelist/roshi-ftr-mcp/badge" alt="Roshi's FTR MCP on Glama" />
  </a>
</p>

> **100% Local-First &amp; Private Legal Vaults**: Audio recordings, multi-channel stems, clerk log notes, SQLite FTS5 databases, and privacy policies stay strictly on your machine under `%LOCALAPPDATA%\TWiN\Roshi-MCP\ftr\` (`~/Library/Application Support/TWiN/Roshi-MCP/ftr/` on macOS, `~/.local/share/TWiN/Roshi-MCP/ftr/` on Linux). Bindings default to `127.0.0.1` only (`https://roshi.ftr.local/`), never bypass DRM, and never label automated transcripts as official or certified court reporter records.

---

## Key Capabilities

- **Native `.trm` Decoding &amp; Multi-Channel Splitting (FFmpeg 8.1+)**: Decodes For The Record FTR Voice (`0x4180`) `.trm` containers (`AVI` / `ASF` / `WMA` / `AAC`) with discrete 1–8+ mic channel activity measurement (`dB`), isolated per-channel stem export (`.wav`, `.mp3`, `.m4a`, `.flac`, `.ogg`), spatial stereo or mono mixdowns, and elapsed OR courtroom wall-clock (`TUTC`/`TLOC` FILETIME) range trimming.
- **Chronological Segment Stitching &amp; Clerk Log Notes**: Automatically discovers and seamlessly stitches sequential ~5-minute courtroom `.trm` chunks with session-break markers, parses sidecar `.trs` / `.xml` / `.log` / `.txt` / `.csv` clerk log notes into jump markers, and detects sealed/DRM-locked `.trm` files honestly without bypassing access controls.
- **Interactive FTR Player Studio ([https://roshi.ftr.local/](https://roshi.ftr.local/))**: Full 3-column resizable/minimizable Studio + Theater (`T`) + Immersive Fullscreen (`F`) + Compact bar with synchronized Web Audio API **Solo / Mute / Gain (0–200%) / live VU meters / Stereo Pan** across all courtroom channels, `0.5x–2.0x` pitch-compensated playback, clickable wall-clock readout, synchronized click-to-jump transcripts, 28-line court draft preview, highlight-to-listen, and instant Range In/Out clip export.
- **FTS5 Hearings Vault &amp; Folder Watcher**: SHA-256 chain-of-custody local vault (`vault.db`), registered FTR Search Folders sorted by courtroom and date, and declarative Watch rules (`session_added`, `session_updated` -> auto import / convert / watch / Agent Board event).
- **100% Standalone `.trm` &amp; CSR Package (`standalone-roshi-ftr-mcp`)**: Playback, channel isolation, format conversion, wall-clock clipping, clerk log-note parsing, and external `.srt`/`.vtt`/`.txt`/`.json` transcript import/editing run completely standalone with **zero forced requirement** for `roshi-transcription-mcp`.
- **Optional Multi-Channel Courtroom Transcription Bridge (`bundle-csr-ftr-transcription`)**: Optionally connect [Roshi's Transcription MCP](https://github.com/RIAEvangelist/roshi-transcription-mcp) (`standalone-roshi-transcription-mcp`) when you also want local GPU NVIDIA Nemotron-3 diarization + Parakeet/Whisper per isolated mic channel (`channel_mode="per_channel"`) with chronological turn alignment.
- **First-Class Hermes, CLI, REST &amp; Ecosystem Support**: Works over `stdio`, `streamable-http` (for **Hermes Agent** &amp; open-source clients), standalone CLI (`roshi-ftr-cli`), HTTP/REST Studio API, installable Local Desktop App (`/manifest.webmanifest`), and optional integration with [Roshi's Environment Manager](https://github.com/RIAEvangelist/roshi-environment-mcp), [Server Manager](https://github.com/RIAEvangelist/roshi-server-manager-mcp), [Model Manager](https://github.com/RIAEvangelist/roshi-model-manager-mcp), and [Agent Board](https://github.com/RIAEvangelist/roshi-agent-board-mcp).

---

## Quick Install

### Windows (PowerShell)
```powershell
git clone https://github.com/RIAEvangelist/roshi-ftr-mcp.git
cd roshi-ftr-mcp
.\setup.ps1 -InstallPlugin
```

### macOS / Linux
```bash
git clone https://github.com/RIAEvangelist/roshi-ftr-mcp.git
cd roshi-ftr-mcp
./setup.sh --install-plugin
```

*Requires Python 3.10+ and FFmpeg 8.1+ (e.g., `winget install Gyan.FFmpeg` / `brew install ffmpeg`).*

---

## Connecting AI Clients (Antigravity, Hermes, Codex, Claude Code)

| Client | Configuration |
|---|---|
| **Antigravity / Cursor / Claude Code** | Run `.\setup.ps1 -InstallPlugin` (auto-discovered plugin) or copy `.mcp.json` |
| **Hermes Agent / Streamable HTTP** | Run `python bootstrap_mcp.py --transport streamable-http --host 127.0.0.1 --port 8901` |
| **Standalone CLI (`roshi-ftr-cli`)** | `python bootstrap_mcp.py --cli doctor` / `.\ftr-tool.ps1 inspect <path>` |
| **OpenAI Codex** | `.codex-plugin/plugin.json` + `.agents/plugins/marketplace.json` included |

---

## Quick Usage Examples

```powershell
# Inspect a single .trm file or folder of sequential 5-minute .trm segments
python bootstrap_mcp.py --cli inspect "D:\CourtHearings\Department99"

# Split active courtroom channels into isolated WAV stems + unified stereo mix
python bootstrap_mcp.py --cli convert "D:\CourtHearings\Department99" --format wav --separate-channels

# Slice an exact courtroom wall-clock range into MP3
python bootstrap_mcp.py --cli convert "D:\CourtHearings\Department99" --format mp3 --start 14:15:00 --end 14:22:30

# Import into the FTS5 Vault and launch the interactive Studio (https://roshi.ftr.local/)
python bootstrap_mcp.py --cli import "D:\CourtHearings\Department99" --case "26FL000123"
python bootstrap_mcp.py --cli app open
```

---

## Accessibility & Internationalization (WAI-ARIA 1.2 + 10 Locales)

Both the GitHub Pages documentation site ([`site/app.js`](site/app.js)) and the local FTR Studio & Intranet sign-in experience ([`ftr_mcp/dashboard_studio.py`](ftr_mcp/dashboard_studio.py), [`ftr_mcp/lan_share.py`](ftr_mcp/lan_share.py)) support standards-based accessibility and browser locale detection:

- **WAI-ARIA 1.2 & Keyboard Ergonomics:** Semantic landmarks, skip-to-content navigation, accessible labels/live regions, and keyboard focus management across the Studio and docs pages.
- **10 Languages with RTL Support (`Intl.Locale`):** Automatic detection and switcher support for `en`, `es`, `fr`, `de`, `pt`, `ar` (RTL `dir="rtl"`), `zh`, `ja`, `hi`, and `vi`.

---

## The Wizard Nexus & Roshi Ecosystem

**Roshi's FTR MCP** is built by **RIAEvangelist (Roshi)** as part of **The Wizard Nexus (TWiN)** local-first AI & litigation integrity ecosystem:

- **The Wizard Nexus:** [https://thewizardnexus.com/](https://thewizardnexus.com/) · **Technology & Architecture:** [https://thewizardnexus.com/technology.html](https://thewizardnexus.com/technology.html)
- **Roshi MCP Environment & Storefront (`standalone-roshi-ftr-mcp` & Commercial SKUs):** [https://roshi.thewizardnexus.com/](https://roshi.thewizardnexus.com/)
- **Companion TWiN Platforms:** **Redress** ([https://redress.thewizardnexus.com/](https://redress.thewizardnexus.com/)) · **Sentinel** ([https://sentinel.thewizardnexus.com/](https://sentinel.thewizardnexus.com/)) · **PreCrisis** ([https://precrisis.ai/](https://precrisis.ai/))

---

## Documentation &amp; Licensing

Full guides, player walkthroughs, tool schemas, and privacy documentation live on the project docs site:
**[https://riaevangelist.github.io/roshi-ftr-mcp/](https://riaevangelist.github.io/roshi-ftr-mcp/)**

- **Open Source License:** MIT License ([LICENSE](LICENSE))
- **Commercial Licensing &amp; Standalone SKUs (`standalone-roshi-ftr-mcp` / optional `bundle-csr-ftr-transcription`):** See [COMMERCIAL-LICENSE.md](COMMERCIAL-LICENSE.md) and [https://roshi.thewizardnexus.com/](https://roshi.thewizardnexus.com/)

MIT License © 2026 RIAEvangelist (Roshi).
