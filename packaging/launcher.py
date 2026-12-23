"""Lanceur PyInstaller : OpenPCB.exe ouvre l'interface, openpcb-mcp.exe lance le serveur MCP par défaut.

En cas d'erreur fatale, la trace est écrite dans %APPDATA%\\OpenPCB\\openpcb.log et un message s'affiche
(l'exe graphique n'a pas de console).
"""
import os
import sys
import traceback


def _fatal(exc_text: str):
    base = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "OpenPCB")
    try:
        os.makedirs(base, exist_ok=True)
        with open(os.path.join(base, "openpcb.log"), "a", encoding="utf-8") as f:
            f.write("\n=== ERREUR FATALE ===\n" + exc_text)
    except OSError:
        pass
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.user32.MessageBoxW(
                None, "OpenPCB n'a pas pu démarrer.\n\n" + exc_text[-1500:] +
                "\n\nDétails : " + os.path.join(base, "openpcb.log"), "OpenPCB", 0x10)
        except Exception:  # noqa: BLE001
            pass


if __name__ == "__main__":
    try:
        from openpcb.__main__ import main
        exe = os.path.basename(sys.executable).lower()
        args = sys.argv[1:]
        if not args and "mcp" in exe:
            args = ["mcp"]
        sys.exit(main(args))
    except SystemExit:
        raise
    except BaseException:  # noqa: BLE001
        _fatal(traceback.format_exc())
        sys.exit(1)
