"""The MCP server's modules import each other from `mcp_server/` (`from tools.work import …`,
`from client import …`), as `server.py` runs them."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
