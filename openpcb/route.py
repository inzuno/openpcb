"""Routage automatique avec Freerouting (export DSN / import SES via le Python de KiCad)."""
from __future__ import annotations

import json
import platform
import shutil
import subprocess
import sys
import tarfile
import urllib.request
import zipfile
from pathlib import Path

from .config import config_dir
from .kicad import KiCad
from .model import Project

FREEROUTING_VERSION = "2.6.0"
HELPER = Path(__file__).parent / "kicad_scripts" / "pcbnew_helper.py"


def _cli_asset() -> tuple[str, str]:
    arch = "arm64" if platform.machine().lower() in ("arm64", "aarch64") else "x64"
    if sys.platform == "win32":
        return f"freerouting-cli-{FREEROUTING_VERSION}-windows-x64.zip", "freerouting-cli.exe"
    if sys.platform == "darwin":
        return f"freerouting-cli-{FREEROUTING_VERSION}-macos-{arch}.tar.gz", "freerouting-cli"
    return f"freerouting-cli-{FREEROUTING_VERSION}-linux-{arch}.tar.gz", "freerouting-cli"


def find_freerouting(cfg: dict, download: bool = True) -> list[str]:
    """Commande pour lancer Freerouting : exécutable natif (téléchargé) ou java -jar."""
    fr = cfg.get("freerouting", {})
    custom = fr.get("jar", "")
    if custom:
        p = Path(custom)
        if not p.exists():
            raise FileNotFoundError(f"Freerouting introuvable : {p}")
        if p.suffix == ".jar":
            return [fr.get("java") or "java", "-jar", str(p)]
        return [str(p)]
    asset, exe = _cli_asset()
    folder = config_dir() / "freerouting" / FREEROUTING_VERSION
    found = list(folder.rglob(exe)) if folder.exists() else []
    if found:
        return [str(found[0])]
    if not download:
        raise FileNotFoundError("Freerouting non installé")
    folder.mkdir(parents=True, exist_ok=True)
    url = f"https://github.com/freerouting/freerouting/releases/download/v{FREEROUTING_VERSION}/{asset}"
    archive = folder / asset
    req = urllib.request.Request(url, headers={"User-Agent": "OpenPCB/0.1"})
    with urllib.request.urlopen(req, timeout=300) as r, open(archive, "wb") as f:
        shutil.copyfileobj(r, f)
    if asset.endswith(".zip"):
        with zipfile.ZipFile(archive) as z:
            z.extractall(folder)
    else:
        with tarfile.open(archive) as t:
            t.extractall(folder, filter="data")
    archive.unlink()
    found = list(folder.rglob(exe))
    if not found:
        raise FileNotFoundError(f"Exécutable {exe} absent de l'archive Freerouting")
    found[0].chmod(0o755)
    return [str(found[0])]


def _helper(k: KiCad, *args: str, timeout: int = 600) -> dict:
    if not k.python:
        raise RuntimeError("Python de KiCad introuvable (pcbnew) : routage automatique indisponible. "
                           "Vous pouvez router dans KiCad (open_in_kicad).")
    cmd = [str(k.python), str(HELPER), *args]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    last = [l for l in r.stdout.strip().splitlines() if l.startswith("{")]
    if r.returncode != 0 or not last:
        raise RuntimeError(f"Script pcbnew en échec : {(r.stderr or r.stdout).strip()[-800:]}")
    return json.loads(last[-1])


def autoroute(project: Project, k: KiCad, cfg: dict, passes: int | None = None) -> dict:
    pcbf = project.path / f"{project.name}.kicad_pcb"
    if not pcbf.exists():
        raise FileNotFoundError("PCB non généré : lancez generate_kicad")
    work = project.path / "routage"
    work.mkdir(exist_ok=True)
    dsn, ses = work / f"{project.name}.dsn", work / f"{project.name}.ses"
    for f in (dsn, ses):
        if f.exists():
            f.unlink()
    res = _helper(k, "export_dsn", str(pcbf), str(dsn))
    if not res.get("ok") or not dsn.exists():
        raise RuntimeError("Export Specctra DSN impossible")
    cmd = find_freerouting(cfg) + ["-de", str(dsn), "-do", str(ses),
                                   "-mp", str(passes or cfg.get("freerouting", {}).get("passes", 20))]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=1800, cwd=work)
    (work / "freerouting.log").write_text((r.stdout or "") + "\n" + (r.stderr or ""), encoding="utf-8")
    if not ses.exists():
        raise RuntimeError(f"Freerouting n'a pas produit de session : {(r.stderr or r.stdout).strip()[-800:]}")
    res = _helper(k, "import_ses", str(pcbf), str(ses))
    if not res.get("ok"):
        raise RuntimeError("Import de la session de routage impossible")
    stats = _helper(k, "stats", str(pcbf))
    return {"ok": True, "tracks": stats.get("tracks"), "vias": stats.get("vias"),
            "unrouted": stats.get("unrouted"), "log": str(work / "freerouting.log")}


def fill_zones(project: Project, k: KiCad) -> dict:
    pcbf = project.path / f"{project.name}.kicad_pcb"
    return _helper(k, "fill_zones", str(pcbf))
