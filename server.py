#!/usr/bin/env python3
"""Bibby MCP server.

    python3 server.py                # stdio, for Claude Desktop / Claude Code / Codex
    python3 server.py --http         # HTTP on 127.0.0.1:8765/mcp
    python3 server.py --http --port 9000 --host 0.0.0.0

Environment:
    HF_TOKEN         read token for the gated BibbyResearch corpora (optional)
    CROSSREF_MAILTO  contact address sent to Crossref's polite pool (optional)
"""

from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from bibby_mcp import mcp  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Bibby MCP server")
    parser.add_argument("--http", action="store_true", help="serve HTTP instead of stdio")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--version", action="store_true")
    args = parser.parse_args()

    if args.version:
        print(f"{mcp.SERVER_NAME} {mcp.SERVER_VERSION}")
        return 0
    if args.http:
        return mcp.serve_http(args.host, args.port)
    return mcp.serve_stdio()


if __name__ == "__main__":
    raise SystemExit(main())
