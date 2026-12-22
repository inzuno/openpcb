"""Détection de KiCad (9 ou 10) : kicad-cli, Python de KiCad, bibliothèques."""
from __future__ import annotations

import glob
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class KiCad:
    install_dir: Path | None = None
    cli: Path | None = None
    python: Path | None = None
    symbol_dir: Path | None = None
    footprint_dir: Path | None = None
    version: str = ""
    problems: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.cli is not None and self.symbol_dir is not None and self.footprint_dir is not None

    def as_dict(self) -> dict:
        return {
            "install_dir": str(self.install_dir or ""),
            "cli": str(self.cli or ""),
            "python": str(self.python or ""),
            "symbol_dir": str(self.symbol_dir or ""),
            "footprint_dir": str(self.footprint_dir or ""),
            "version": self.version,
            "ok": self.ok,
            "problems": self.problems,
        }


def _windows_candidates() -> list[Path]:
    out = []
    for base in (os.environ.get("ProgramFiles", r"C:\Program Files"), r"C:\Program Files"):
        for d in sorted(glob.glob(os.path.join(base, "KiCad", "*")), reverse=True):
            out.append(Path(d))
    return out


def detect(cfg: dict | None = None) -> KiCad:
    cfg = cfg or {}
    kc = cfg.get("kicad", {}) if cfg else {}
    k = KiCad()

    # 1. dossier d'installation
    candidates: list[Path] = []
    if kc.get("install_dir"):
        candidates.append(Path(kc["install_dir"]))
    if sys.platform == "win32":
        candidates += _windows_candidates()
    elif sys.platform == "darwin":
        candidates.append(Path("/Applications/KiCad/KiCad.app/Contents"))

    exe = "kicad-cli.exe" if sys.platform == "win32" else "kicad-cli"
    if kc.get("cli") and Path(kc["cli"]).exists():
        k.cli = Path(kc["cli"])
        k.install_dir = Path(kc["install_dir"]) if kc.get("install_dir") else k.cli.resolve().parent.parent
    for c in ([] if k.cli else candidates):
        for sub in ("bin", "MacOS", ""):
            p = c / sub / exe
            if p.exists():
                k.install_dir, k.cli = c, p
                break
        if k.cli:
            break
    if not k.cli:
        w = shutil.which("kicad-cli")
        if w:
            k.cli = Path(w)
            k.install_dir = Path(w).resolve().parent.parent

    # 2. python de KiCad (pour pcbnew : routage, remplissage des zones)
    if kc.get("python") and Path(kc["python"]).exists():
        k.python = Path(kc["python"])
    if k.install_dir and not k.python:
        for p in (k.install_dir / "bin" / "python.exe", k.install_dir / "Frameworks" / "Python.framework" / "Versions" / "Current" / "bin" / "python3"):
            if p.exists():
                k.python = p
                break
    if not k.python and sys.platform.startswith("linux"):
        for py in ("/usr/bin/python3",):
            try:
                r = subprocess.run([py, "-c", "import pcbnew"], capture_output=True, timeout=30)
                if r.returncode == 0:
                    k.python = Path(py)
            except (OSError, subprocess.TimeoutExpired):
                pass

    # 3. bibliothèques
    def first_dir(*cands):
        for c in cands:
            if c and Path(c).is_dir():
                return Path(c)
        return None

    share = k.install_dir / "share" / "kicad" if k.install_dir else None
    k.symbol_dir = first_dir(
        kc.get("symbol_dir"),
        os.environ.get("KICAD10_SYMBOL_DIR"), os.environ.get("KICAD9_SYMBOL_DIR"),
        share / "symbols" if share else None,
        "/usr/share/kicad/symbols",
        os.environ.get("OPENPCB_SYMBOL_DIR"),
    )
    k.footprint_dir = first_dir(
        kc.get("footprint_dir"),
        os.environ.get("KICAD10_FOOTPRINT_DIR"), os.environ.get("KICAD9_FOOTPRINT_DIR"),
        share / "footprints" if share else None,
        "/usr/share/kicad/footprints",
        os.environ.get("OPENPCB_FOOTPRINT_DIR"),
    )

    if k.cli:
        try:
            r = subprocess.run([str(k.cli), "version"], capture_output=True, text=True, timeout=60)
            k.version = r.stdout.strip()
        except (OSError, subprocess.TimeoutExpired) as e:
            k.problems.append(f"kicad-cli ne répond pas : {e}")
    else:
        k.problems.append("kicad-cli introuvable : installez KiCad 9 ou 10 (https://www.kicad.org/download/)")
    if not k.symbol_dir:
        k.problems.append("Dossier des symboles KiCad introuvable")
    if not k.footprint_dir:
        k.problems.append("Dossier des empreintes KiCad introuvable")
    if not k.python:
        k.problems.append("Python de KiCad (pcbnew) introuvable : routage automatique indisponible")
    return k


def run_cli(k: KiCad, args: list[str], timeout: int = 300) -> subprocess.CompletedProcess:
    if not k.cli:
        raise RuntimeError("kicad-cli introuvable : installez KiCad 9 ou 10")
    return subprocess.run([str(k.cli), *args], capture_output=True, text=True, timeout=timeout)
