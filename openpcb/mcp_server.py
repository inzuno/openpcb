"""Serveur MCP OpenPCB (stdio) : à déclarer dans Claude Desktop, Claude Code ou tout client MCP.

Exemple Claude Desktop (claude_desktop_config.json) :
    {"mcpServers": {"openpcb": {"command": "C:\\\\Program Files\\\\OpenPCB\\\\OpenPCB.exe", "args": ["mcp"]}}}
"""
from __future__ import annotations

import inspect

from mcp.server.mcpserver import MCPServer

from . import __version__, tools
from .ai import SYSTEM_PROMPT


def build_server() -> MCPServer:
    server = MCPServer(name="openpcb", title="OpenPCB", version=__version__,
                       instructions=SYSTEM_PROMPT)
    for name, fn in tools.TOOLS.items():
        server.add_tool(fn, name=name, description=inspect.getdoc(fn))
    return server


def main():
    build_server().run("stdio")


if __name__ == "__main__":
    main()
