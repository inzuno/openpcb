# PyInstaller : deux exécutables dans le même dossier
#   OpenPCB.exe      -> interface graphique (sans console)
#   openpcb-mcp.exe  -> serveur MCP stdio / ligne de commande (console)
from PyInstaller.utils.hooks import collect_submodules, collect_data_files, collect_all

hidden = collect_submodules("openpcb") + collect_submodules("uvicorn") + collect_submodules("mcp", filter=lambda n: not n.startswith("mcp.cli")) \
    + collect_submodules("webview", filter=lambda n: "android" not in n and "gtk" not in n and "qt" not in n and "cocoa" not in n)
datas = [
    ("../openpcb/static", "openpcb/static"),
    ("../openpcb/library/components.yaml", "openpcb/library"),
    ("../openpcb/kicad_scripts/pcbnew_helper.py", "openpcb/kicad_scripts"),
] + collect_data_files("webview") + collect_data_files("certifi")

binaries = []
# pywebview sous Windows (WebView2) passe par pythonnet / clr_loader : DLL .NET à embarquer
for pkg in ("pythonnet", "clr_loader"):
    try:
        d, b, h = collect_all(pkg)
        datas += d; binaries += b; hidden += h
    except Exception:
        pass
hidden += ["clr"]

a = Analysis(["launcher.py"], pathex=[".."], hiddenimports=hidden, datas=datas, binaries=binaries, noarchive=False)
pyz = PYZ(a.pure)

gui = EXE(pyz, a.scripts, [], exclude_binaries=True, name="OpenPCB", console=False,
          icon="openpcb.ico" if __import__("os").path.exists("openpcb.ico") else None)
cli = EXE(pyz, a.scripts, [], exclude_binaries=True, name="openpcb-mcp", console=True,
          icon="openpcb.ico" if __import__("os").path.exists("openpcb.ico") else None)
coll = COLLECT(gui, cli, a.binaries, a.datas, name="OpenPCB")
