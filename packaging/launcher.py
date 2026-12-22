"""Lanceur PyInstaller : OpenPCB.exe ouvre l'interface, openpcb-mcp.exe lance le serveur MCP par défaut."""
import os
import sys

from openpcb.__main__ import main

if __name__ == "__main__":
    exe = os.path.basename(sys.executable).lower()
    args = sys.argv[1:]
    if not args and "mcp" in exe:
        args = ["mcp"]
    sys.exit(main(args))
