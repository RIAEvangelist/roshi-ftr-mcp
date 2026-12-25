"""Roshi's FTR MCP — Native For The Record (.trm) Player, Multi-Channel Converter & FTS5 Hearing Vault."""

__version__ = "0.1.3"

SERVICE_ID = "roshi-ftr-mcp"
SERVICE_NAME = "Roshi's FTR MCP"
SERVICE_SUBTITLE = "Multi-Channel FTR (.trm) Player, Converter & SHA-256 Hearing Vault"
SERVICE_BLURB = (
    "Native For The Record (.trm) courtroom audio player, multi-channel splitter/converter, "
    "sequential folder stitcher, clerk log-note parser, and SHA-256 FTS5 hearing vault."
)
LOCAL_HOSTNAME = "roshi.ftr.local"
CANONICAL_URL = f"https://{LOCAL_HOSTNAME}/"
DEFAULT_PORT = 8801
DEFAULT_MCP_HTTP_PORT = 8901
CLI_NAME = "roshi-ftr-cli"
SKU_ID = "standalone-roshi-ftr-mcp"
OPTIONAL_BUNDLE_SKU_ID = "bundle-csr-ftr-transcription"
LICENSE_SPDX = "MIT"
