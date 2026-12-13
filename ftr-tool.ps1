param(
    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]]$CliArgs
)
$ErrorActionPreference = "Stop"
python (Join-Path $PSScriptRoot "bootstrap_mcp.py") --cli @CliArgs
exit $LASTEXITCODE
