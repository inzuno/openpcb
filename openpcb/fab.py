"""Vérifications (ERC, DRC, fabricabilité JLCPCB) et fichiers de fabrication (Gerber, perçages, BOM, CPL)."""
from __future__ import annotations

import csv
import io
import json
import re
import shutil
import zipfile
from collections import Counter, defaultdict
from pathlib import Path

from . import jlc_rules
from .kicad import KiCad, run_cli
from .kicadlib import KiCadLibs
from .model import Project, _natural

# warnings sans intérêt pour l'utilisateur (tables de bibliothèques, champs non recopiés)
IGNORED_TYPES = {"lib_symbol_issues", "footprint_link_issues", "lib_footprint_issues", "lib_footprint_mismatch",
                 "footprint_symbol_field_mismatch", "lib_symbol_mismatch"}

# Corrections de rotation indicatives pour le placement JLCPCB (base communautaire JLCKicadTools).
# Toujours vérifier l'aperçu 3D/2D dans le panier JLCPCB avant de valider.
JLC_ROTATIONS = [
    (r"^SOT-223", 180), (r"^SOT-23", 180), (r"^SOT-89", 180), (r"^TO-252", 180),
    (r"^QFN-", 270), (r"^LQFP-", 270), (r"^TQFP-", 270), (r"^SOIC-", 270), (r"^SOP-", 270),
    (r"^TSSOP-", 270), (r"^MSOP-", 270), (r"^DFN-", 270), (r"^USB_C_Receptacle_HRO_TYPE-C-31-M-12", 180),
]


def _paths(project: Project):
    base = project.path / project.name
    return base.with_suffix(".kicad_sch"), base.with_suffix(".kicad_pcb"), project.path / "fab"


def _summ(violations: list[dict]) -> dict:
    useful = [v for v in violations if v.get("type") not in IGNORED_TYPES]
    errors = [v for v in useful if v.get("severity") == "error"]
    warnings = [v for v in useful if v.get("severity") == "warning"]

    def fmt(v):
        items = "; ".join(i.get("description", "") for i in v.get("items", []))
        return f"[{v.get('type')}] {v.get('description')} — {items}"

    # dédoublonnage (un même problème peut être signalé plusieurs fois)
    def uniq(lst):
        seen, out = set(), []
        for v in lst:
            s = fmt(v)
            if s not in seen:
                seen.add(s)
                out.append(s)
        return out

    return {"errors": uniq(errors)[:60], "warnings": uniq(warnings)[:40],
            "error_count": len(errors), "warning_count": len(warnings),
            "by_type": dict(Counter(v.get("type") for v in useful))}


def run_erc(project: Project, k: KiCad) -> dict:
    sch, _, fab = _paths(project)
    if not sch.exists():
        raise FileNotFoundError("Schéma non généré : lancez generate_kicad")
    out = project.path / "reports" / "erc.json"
    out.parent.mkdir(exist_ok=True)
    r = run_cli(k, ["sch", "erc", "--format", "json", "--severity-all", "-o", str(out), str(sch)])
    if not out.exists():
        raise RuntimeError(f"ERC impossible : {r.stderr.strip() or r.stdout.strip()}")
    data = json.loads(out.read_text(encoding="utf-8"))
    viol = [v for s in data.get("sheets", []) for v in s.get("violations", [])]
    res = _summ(viol)
    res["ok"] = res["error_count"] == 0
    return res


def run_drc(project: Project, k: KiCad, refill_zones: bool = True) -> dict:
    _, pcbf, _ = _paths(project)
    if not pcbf.exists():
        raise FileNotFoundError("PCB non généré : lancez generate_kicad")
    out = project.path / "reports" / "drc.json"
    out.parent.mkdir(exist_ok=True)
    args = ["pcb", "drc", "--format", "json", "--severity-all", "--units", "mm", "--schematic-parity", "-o", str(out)]
    if refill_zones:
        args += ["--refill-zones", "--save-board"]
    r = run_cli(k, args + [str(pcbf)])
    if not out.exists() and refill_zones:       # KiCad 8 : options absentes
        r = run_cli(k, ["pcb", "drc", "--format", "json", "--severity-all", "--units", "mm", "-o", str(out), str(pcbf)])
    if not out.exists():
        raise RuntimeError(f"DRC impossible : {r.stderr.strip() or r.stdout.strip()}")
    data = json.loads(out.read_text(encoding="utf-8"))
    res = _summ(data.get("violations", []))
    unconnected = data.get("unconnected_items", [])
    parity = [v for v in data.get("schematic_parity", []) if v.get("type") not in IGNORED_TYPES]
    res["unrouted"] = len(unconnected)
    res["unrouted_examples"] = [
        " ↔ ".join(i.get("description", "") for i in v.get("items", [])) for v in unconnected[:15]]
    res["schematic_parity_issues"] = [f"[{v.get('type')}] {v.get('description')}" for v in parity[:20]]
    res["ok"] = res["error_count"] == 0 and not unconnected and not parity
    return res


def check_jlcpcb(project: Project, k: KiCad, libs: KiCadLibs) -> dict:
    """Contrôle de fabricabilité : DRC aux règles JLC + points spécifiques à la commande."""
    issues, notes = [], []
    b = project.board
    r = jlc_rules.JLC_STANDARD
    if min(b.width, b.height) < r["min_board_size_mm"]:
        issues.append(f"Carte trop petite ({b.width} x {b.height} mm), minimum {r['min_board_size_mm']} mm")
    if b.width > r["max_board_2l_mm"][0] or b.height > r["max_board_2l_mm"][1]:
        issues.append("Carte plus grande que 500 x 400 mm (hors offre standard)")
    if b.width <= 100 and b.height <= 100:
        notes.append("Carte ≤ 100 x 100 mm : éligible au tarif promotionnel JLCPCB (5 cartes)")
    unplaced = [c.ref for c in project.components.values() if c.x is None]
    if unplaced:
        issues.append(f"Composants non placés : {', '.join(unplaced)}")
    no_lcsc = sorted([c.ref for c in project.components.values() if not c.lcsc and not c.dnp], key=_natural)
    if no_lcsc:
        notes.append(f"Sans référence LCSC (non assemblés par JLC, à souder vous-même) : {', '.join(no_lcsc)}")
    ext = defaultdict(list)
    for c in project.components.values():
        if c.lcsc and c.part_id:
            from . import library
            part = library.get_part(c.part_id)
            if part and not part.get("basic"):
                ext[c.lcsc].append(c.ref)
    if ext:
        detail = ", ".join(code + ": " + "/".join(refs) for code, refs in ext.items())
        notes.append(f"{len(ext)} composant(s) « Extended » : environ 3 $ de frais de chargement chacun "
                     f"en assemblage ({detail})")
    thru = [c.ref for c in project.components.values() if not libs.footprint(c.footprint).is_smd]
    if thru:
        notes.append(f"Composants traversants (assemblage THT payant ou soudure manuelle) : {', '.join(sorted(thru, key=_natural))}")
    drc = run_drc(project, k)
    if drc["error_count"]:
        issues.append(f"{drc['error_count']} erreur(s) DRC aux règles JLCPCB")
    if drc["unrouted"]:
        issues.append(f"{drc['unrouted']} connexion(s) non routée(s)")
    if drc["schematic_parity_issues"]:
        issues.append("Le PCB ne correspond pas au schéma (régénérez avec generate_kicad)")
    return {"ok": not issues, "issues": issues, "notes": notes, "drc": drc, "rules": r}


# --------------------------------------------------------------------------- fichiers de fabrication
def _gerber_layers(project: Project) -> list[str]:
    layers = ["F.Cu", "B.Cu", "F.Paste", "B.Paste", "F.Silkscreen", "B.Silkscreen", "F.Mask", "B.Mask", "Edge.Cuts"]
    if project.board.layers == 4:
        layers[1:1] = ["In1.Cu", "In2.Cu"]
    return layers


def bom_rows(project: Project, libs: KiCadLibs) -> list[dict]:
    groups: dict[tuple, list[str]] = defaultdict(list)
    for c in project.components.values():
        if c.dnp:
            continue
        fp = c.footprint.split(":", 1)[-1]
        groups[(c.value, fp, c.lcsc)].append(c.ref)
    rows = []
    for (value, fp, lcsc), refs in sorted(groups.items(), key=lambda kv: _natural(sorted(kv[1], key=_natural)[0])):
        rows.append({"Comment": value, "Designator": ",".join(sorted(refs, key=_natural)), "Footprint": fp,
                     "LCSC Part #": lcsc})
    return rows


def cpl_rows(project: Project, libs: KiCadLibs) -> list[dict]:
    rows = []
    for c in sorted(project.components.values(), key=lambda c: _natural(c.ref)):
        if c.dnp or c.x is None:
            continue
        fp_name = c.footprint.split(":", 1)[-1]
        rot = c.rotation
        for pat, corr in JLC_ROTATIONS:
            if re.search(pat, fp_name):
                rot = (rot + corr) % 360
                break
        rows.append({"Designator": c.ref, "Mid X": f"{c.x:.4f}mm", "Mid Y": f"{-c.y:.4f}mm",
                     "Layer": "Top" if c.side == "top" else "Bottom", "Rotation": f"{rot:g}"})
    return rows


def _write_csv(path: Path, rows: list[dict], fields: list[str]):
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=fields)
    w.writeheader()
    w.writerows(rows)
    path.write_text(buf.getvalue(), encoding="utf-8")


def export_fabrication(project: Project, k: KiCad, libs: KiCadLibs) -> dict:
    _, pcbf, fab = _paths(project)
    if not pcbf.exists():
        raise FileNotFoundError("PCB non généré : lancez generate_kicad")
    gdir = fab / "gerber"
    if gdir.exists():
        shutil.rmtree(gdir)
    gdir.mkdir(parents=True)
    layers = ",".join(_gerber_layers(project))
    r = run_cli(k, ["pcb", "export", "gerbers", "-o", str(gdir) + "/", "--layers", layers,
                    "--subtract-soldermask", "--no-netlist", str(pcbf)])
    if r.returncode != 0:
        raise RuntimeError(f"Export Gerber impossible : {r.stderr.strip() or r.stdout.strip()}")
    r = run_cli(k, ["pcb", "export", "drill", "-o", str(gdir) + "/", "--format", "excellon", "--excellon-units", "mm",
                    "--excellon-separate-th", "--generate-map", "--map-format", "gerberx2", str(pcbf)])
    if r.returncode != 0:
        raise RuntimeError(f"Export des perçages impossible : {r.stderr.strip() or r.stdout.strip()}")
    files = sorted(p for p in gdir.iterdir() if p.is_file())
    zpath = fab / f"{project.name}_gerber_jlcpcb.zip"
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
        for f in files:
            z.write(f, f.name)
    bom = fab / f"{project.name}_BOM_jlcpcb.csv"
    cpl = fab / f"{project.name}_CPL_jlcpcb.csv"
    _write_csv(bom, bom_rows(project, libs), ["Comment", "Designator", "Footprint", "LCSC Part #"])
    _write_csv(cpl, cpl_rows(project, libs), ["Designator", "Mid X", "Mid Y", "Layer", "Rotation"])
    # aperçu SVG officiel (facultatif)
    try:
        run_cli(k, ["pcb", "export", "svg", "-o", str(fab / f"{project.name}_apercu.svg"), "--mode-single",
                    "--layers", "F.Cu,B.Cu,F.Silkscreen,Edge.Cuts", "--exclude-drawing-sheet", "--fit-page-to-board",
                    str(pcbf)], timeout=120)
    except Exception:
        pass
    return {"gerber_zip": str(zpath), "bom": str(bom), "cpl": str(cpl),
            "gerber_files": [f.name for f in files], "folder": str(fab)}
