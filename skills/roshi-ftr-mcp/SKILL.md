---
name: roshi-ftr-mcp
description: Native For The Record (.trm) courtroom audio player studio, multi-channel stem splitter, WAV/MP3/M4A converter, clerk log-note parser, Search Folder watcher, and SHA-256 SQLite FTS5 vault (`https://roshi.ftr.local/`). Use when inspecting, splitting, converting, playing, searching, watching, or transcribing FTR `.trm` recordings or courtroom segment folders.
---

# Roshi's FTR MCP

Native For The Record (`.trm`) processing & interactive Studio built on FFmpeg 8.1+'s `ftr` decoder, RIFF `TUTC`/`TLOC` courtroom wall-clock headers, and the Roshi Sanctuary Studio (`https://roshi.ftr.local/`).

## When to Use
- Probing `.trm` files or sequential 5-minute `.trm` courtroom folders (`inspect_ftr`) to inspect active mic channels (`1-8+`), dB levels, UTC/local wall clocks, and DRM status.
- Converting/splitting FTR audio (`convert_ftr`) into `.wav`/`.mp3`/`.m4a`/`.flac`/`.ogg`, isolated per-channel stems, mono/stereo mixdowns, or exact elapsed/wall-clock ranges.
- Managing a SHA-256 SQLite FTS5 Hearings Vault (`import_ftr_hearing`, `list_hearings`, `search_hearings`, `attach_log_notes`, `extract_ftr_clip`).
- Opening the interactive **FTR Player Studio** (`open_dashboard` -> `https://roshi.ftr.local/`) with synchronized Web Audio multi-channel Solo/Mute/Gain, pan, waveform, clock readout, 28-line court draft preview, and highlight-to-listen.
- Handing off single-mix or chronologically interleaved **per-channel** audio to `roshi-transcription-mcp` (`transcribe_hearing`), or importing external transcripts (`import_transcript`).
- Monitoring FTR courtroom Search Folders (`manage_search_folders`, `manage_watch_rules`).

## CLI Equivalent (`roshi-ftr-cli`)
```powershell
python bootstrap_mcp.py --cli doctor
python bootstrap_mcp.py --cli inspect "D:\path\to\ftr_folder"
python bootstrap_mcp.py --cli convert "D:\path\to\ftr_folder" --format wav --separate-channels
python bootstrap_mcp.py --cli import "D:\path\to\ftr_folder" --case "26FL000123"
python bootstrap_mcp.py --cli app open
```
