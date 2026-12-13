"""Direct wrapper entrypoint to launch `ftr_mcp.server`."""
from bootstrap_mcp import _launch_module
import sys

if __name__ == "__main__":
    raise SystemExit(_launch_module("ftr_mcp.server", sys.argv[1:]))
