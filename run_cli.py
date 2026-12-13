"""Direct wrapper entrypoint to launch `ftr_mcp.cli`."""
from bootstrap_mcp import _launch_module
import sys

if __name__ == "__main__":
    raise SystemExit(_launch_module("ftr_mcp.cli", sys.argv[1:]))
