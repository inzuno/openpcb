"""Point d'entrée : OpenPCB.exe [gui|mcp|serve|doctor|example]."""
from __future__ import annotations

import argparse
import json
import sys


def main(argv=None):
    ap = argparse.ArgumentParser(prog="openpcb", description="OpenPCB : conception de PCB assistée par IA (KiCad + JLCPCB)")
    sub = ap.add_subparsers(dest="cmd")
    sub.add_parser("gui", help="interface graphique (par défaut)")
    sub.add_parser("mcp", help="serveur MCP (stdio) pour Claude Desktop / Claude Code")
    s = sub.add_parser("serve", help="interface web sans fenêtre")
    s.add_argument("--port", type=int, default=None)
    sub.add_parser("doctor", help="diagnostic de l'installation (KiCad, routeur, IA)")
    sub.add_parser("example", help="génère le projet d'exemple ESP32 USB-C")
    args = ap.parse_args(argv)

    if args.cmd == "mcp":
        from .mcp_server import main as mcp_main
        mcp_main()
    elif args.cmd == "serve":
        from .app import serve
        serve(open_window=False, port=args.port)
    elif args.cmd == "doctor":
        from . import config, route
        from .kicad import detect
        cfg = config.load()
        k = detect(cfg)
        try:
            fr = " ".join(route.find_freerouting(cfg, download=False))
        except FileNotFoundError:
            fr = "non installé (téléchargé au premier routage)"
        print(json.dumps({"config": str(config.config_path()), "kicad": k.as_dict(), "freerouting": fr,
                          "ai_provider": cfg["ai"]["provider"], "jlcpcb_mode": cfg["jlcpcb"]["mode"],
                          "projects_dir": cfg["projects_dir"]}, indent=2, ensure_ascii=False))
    elif args.cmd == "example":
        from .examples import esp32_usb
        p = esp32_usb.build()
        print(f"Projet d'exemple généré : {p.path}")
    else:
        from .app import serve
        serve(open_window=True)


if __name__ == "__main__":
    sys.exit(main())
