#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PLUGIN_ID="roshi-ftr-mcp"
CACHE_VENV="$HOME/.cache/$PLUGIN_ID/venv"
PLUGIN_TARGET="$HOME/.gemini/config/plugins/$PLUGIN_ID"
INSTALL_PLUGIN=false

for arg in "$@"; do
  case "$arg" in
    --install-plugin) INSTALL_PLUGIN=true ;;
  esac
done

echo "=== Roshi's FTR MCP Setup ==="
if command -v ffmpeg >/dev/null 2>&1; then
  if ffmpeg -hide_banner -decoders 2>/dev/null | grep -qiE '\bftr\b'; then
    echo "[OK] FFmpeg native FTR Voice decoder detected."
  else
    echo "[WARN] FFmpeg found, but native 'ftr' decoder not detected (FFmpeg 7.x/8.x recommended)."
  fi
else
  echo "[WARN] FFmpeg not found on PATH."
fi

if [[ ! -d "$CACHE_VENV" ]]; then
  mkdir -p "$(dirname "$CACHE_VENV")"
  python3 -m venv "$CACHE_VENV"
fi

"$CACHE_VENV/bin/python" -m pip install --no-cache-dir --upgrade pip "mcp>=1.2.0" "pillow>=10.0.0"
"$CACHE_VENV/bin/python" -m pip install --no-cache-dir --no-deps -e "$REPO_ROOT"
printf "ok\n" > "$CACHE_VENV/.installed_ftr_0_1_0"
PYTHONPATH="$REPO_ROOT" "$CACHE_VENV/bin/python" -c "from pathlib import Path; from ftr_mcp.process_identity import ensure_branded_launcher; ensure_branded_launcher(plugin_id='$PLUGIN_ID', display_name=\"Roshi's FTR MCP\", venv_dir=Path('$CACHE_VENV'), logo_png_path=Path('$REPO_ROOT/assets/logo.png'), version='0.1.0')"

if $INSTALL_PLUGIN; then
  mkdir -p "$PLUGIN_TARGET"
  cp -R "$REPO_ROOT/ftr_mcp" "$REPO_ROOT/assets" "$REPO_ROOT/rules" "$REPO_ROOT/skills" "$PLUGIN_TARGET/"
  cp "$REPO_ROOT/bootstrap_mcp.py" "$REPO_ROOT/run_mcp.py" "$REPO_ROOT/run_cli.py" \
     "$REPO_ROOT/plugin.json" "$REPO_ROOT/mcp_config.json" "$REPO_ROOT/.mcp.json" \
     "$REPO_ROOT/server.json" "$REPO_ROOT/glama.json" "$REPO_ROOT/pyproject.toml" \
     "$REPO_ROOT/README.md" "$REPO_ROOT/LICENSE" "$PLUGIN_TARGET/"
  echo "[OK] Plugin bundle installed: $PLUGIN_TARGET"
fi

echo "Done! Studio URL: https://roshi.ftr.local/"
