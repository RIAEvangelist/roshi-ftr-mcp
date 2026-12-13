param(
    [switch]$InstallPlugin,
    [switch]$DryRun
)

$ErrorActionPreference = "Stop"
$RepoRoot = $PSScriptRoot
$PluginId = "roshi-ftr-mcp"
$CacheVenv = Join-Path $env:USERPROFILE ".cache\$PluginId\venv"
$PluginTarget = Join-Path $env:USERPROFILE ".gemini\config\plugins\$PluginId"

Write-Host "=== Roshi's FTR MCP Setup ===" -ForegroundColor Cyan

# Check FFmpeg 8.1+ native FTR support
$ffmpegCmd = Get-Command ffmpeg -ErrorAction SilentlyContinue
if ($ffmpegCmd) {
    $decOut = & ffmpeg -hide_banner -decoders 2>&1 | Out-String
    if ($decOut -match "\bftr\b") {
        Write-Host "[OK] FFmpeg native FTR Voice decoder detected." -ForegroundColor Green
    } else {
        Write-Host "[WARN] FFmpeg found, but native 'ftr' decoder was not detected (FFmpeg 7.x/8.x recommended)." -ForegroundColor Yellow
    }
} else {
    Write-Host "[WARN] FFmpeg not on PATH yet. Install FFmpeg 8.1+ (winget install Gyan.FFmpeg)." -ForegroundColor Yellow
}

if (-not $DryRun) {
    if (-not (Test-Path $CacheVenv)) {
        New-Item -ItemType Directory -Force -Path (Split-Path $CacheVenv -Parent) | Out-Null
        python -m venv $CacheVenv
    }
    $VenvPy = Join-Path $CacheVenv "Scripts\python.exe"
    & $VenvPy -m pip install --no-cache-dir --upgrade pip
    & $VenvPy -m pip install --no-cache-dir "mcp>=1.2.0" "pillow>=10.0.0"
    & $VenvPy -m pip install --no-cache-dir --no-deps -e $RepoRoot

    # Brand OS process identity (roshi-ftr-mcp.exe + custom icon)
    $env:PYTHONPATH = $RepoRoot
    & $VenvPy -c "from pathlib import Path; from ftr_mcp.process_identity import ensure_branded_launcher; ensure_branded_launcher(plugin_id='$PluginId', display_name='Roshi''s FTR MCP', venv_dir=Path(r'$CacheVenv'), logo_png_path=Path(r'$RepoRoot\assets\logo.png'), version='0.1.0')"
    Set-Content -Path (Join-Path $CacheVenv ".installed_ftr_0_1_0") -Value "ok" -Encoding ASCII
    Write-Host "[OK] Isolated venv ready: $CacheVenv" -ForegroundColor Green
}

if ($InstallPlugin) {
    Write-Host "Installing Antigravity plugin bundle -> $PluginTarget" -ForegroundColor Cyan
    if (-not $DryRun) {
        if (-not (Test-Path $PluginTarget)) {
            New-Item -ItemType Directory -Force -Path $PluginTarget | Out-Null
        }
        $IncludeDirs = @("ftr_mcp", "assets", "rules", "skills", ".claude-plugin", ".codex-plugin", ".agents", ".vscode")
        $IncludeFiles = @(
            "bootstrap_mcp.py", "run_mcp.py", "run_cli.py", "plugin.json", "mcp_config.json",
            ".mcp.json", "server.json", "glama.json", "pyproject.toml", "README.md", "LICENSE",
            "ftr-tool.ps1", "setup.ps1", "setup.sh"
        )
        foreach ($d in $IncludeDirs) {
            $src = Join-Path $RepoRoot $d
            if (Test-Path $src) {
                Copy-Item -Path $src -Destination $PluginTarget -Recurse -Force
            }
        }
        foreach ($f in $IncludeFiles) {
            $src = Join-Path $RepoRoot $f
            if (Test-Path $src) {
                Copy-Item -Path $src -Destination (Join-Path $PluginTarget $f) -Force
            }
        }
        # Point installed plugin mcp_config.json & .mcp.json at the installed bundle bootstrap_mcp.py
        $BootAbs = (Join-Path $PluginTarget "bootstrap_mcp.py").Replace("\", "/")
        $McpJson = @{
            mcpServers = @{
                "roshi-ftr-mcp" = @{
                    command = "python"
                    args = @($BootAbs)
                }
            }
        } | ConvertTo-Json -Depth 5
        Set-Content -Path (Join-Path $PluginTarget "mcp_config.json") -Value $McpJson -Encoding UTF8
        Set-Content -Path (Join-Path $PluginTarget ".mcp.json") -Value $McpJson -Encoding UTF8
        Write-Host "[OK] Plugin bundle installed: $PluginTarget" -ForegroundColor Green
    }
}

Write-Host "Done! Studio URL: https://roshi.ftr.local/ (run: python bootstrap_mcp.py --cli dashboard)" -ForegroundColor Cyan
