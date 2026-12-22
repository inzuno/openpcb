"""Génération du schéma KiCad (.kicad_sch).

Chaque symbole est posé sur une grille ; les connexions sont faites par étiquettes
(labels) placées au bout de chaque broche : deux broches portant la même étiquette
sont reliées. Les broches libres reçoivent un « no connect » et les nets
d'alimentation sans source un PWR_FLAG, pour un ERC propre.
"""
from __future__ import annotations

import copy
import datetime
import uuid as _uuid

from . import sexpr as sx
from .kicadlib import KiCadLibs, SymbolDef
from .model import Project, _natural
from .sexpr import S, Sym, find, find_all, head

GRID = 2.54
LABEL_ROOM = 12.7       # place réservée pour les étiquettes de chaque côté
BASE_SCH_VERSION = 20250114
PAPERS = [("A4", 297, 210), ("A3", 420, 297), ("A2", 594, 420), ("A1", 841, 594), ("A0", 1189, 841)]
POWER_OUT = {"power_out"}
POWER_IN = {"power_in"}


def uid(project: Project, *parts) -> str:
    return str(_uuid.uuid5(_uuid.NAMESPACE_URL, "openpcb:" + project.name + ":" + ":".join(map(str, parts))))


def root_uuid(project: Project) -> str:
    return uid(project, "root-sheet")


def symbol_uuid(project: Project, ref: str, unit: int = 1) -> str:
    return uid(project, "sym", ref, unit)


def _snap(v: float) -> float:
    return round(v / GRID) * GRID


def _pin_extent(sdef: SymbolDef, unit: int):
    pins = [p for p in sdef.pins if p.unit in (0, unit)]
    xs = [p.x for p in pins] or [0]
    ys = [p.y for p in pins] or [0]
    # graphismes (rectangles) du symbole
    for sub in find_all(sdef.node, "symbol"):
        for r in find_all(sub, "rectangle"):
            st, en = find(r, "start"), find(r, "end")
            xs += [float(st[1]), float(en[1])]
            ys += [float(st[2]), float(en[2])]
    return min(xs), min(ys), max(xs), max(ys)


def _out_dir(angle: float) -> float:
    """Direction vers l'extérieur du symbole à partir du bout de broche."""
    return (angle + 180) % 360


def _label(project, net: str, x: float, y: float, out_angle: float, key) -> list:
    # justification selon la direction : le texte part vers l'extérieur
    if out_angle == 0:
        ang, just = 0, "left"
    elif out_angle == 180:
        ang, just = 180, "right"
    elif out_angle == 90:
        ang, just = 90, "left"
    else:
        ang, just = 270, "right"
    return S("label", net, S("at", x, y, ang), S("fields_autoplaced", Sym("yes")),
             S("effects", S("font", S("size", 1.27, 1.27)), S("justify", Sym(just), Sym("bottom"))),
             S("uuid", uid(project, "label", *key)))


def _instance(project: Project, sdef: SymbolDef, ref: str, unit: int, x: float, y: float,
              values: dict[str, str], in_bom: bool = True, on_board: bool = True, dnp: bool = False) -> list:
    node = S("symbol", S("lib_id", sdef.lib_id), S("at", x, y, 0), S("unit", unit),
             S("exclude_from_sim", Sym("no")), S("in_bom", Sym("yes" if in_bom else "no")),
             S("on_board", Sym("yes" if on_board else "no")), S("dnp", Sym("yes" if dnp else "no")),
             S("uuid", symbol_uuid(project, ref, unit)))
    seen = set()
    for prop in find_all(sdef.node, "property"):
        p = copy.deepcopy(prop)
        name = p[1]
        seen.add(name)
        if name in values:
            p[2] = values[name]
        at = find(p, "at")
        if at is not None:
            at[1] = sx.fmt_num(x + float(at[1]))
            at[2] = sx.fmt_num(y - float(at[2]))
        node.append(p)
    for name, val in values.items():
        if name not in seen:
            node.append(S("property", name, val, S("at", x, y, 0), S("hide", Sym("yes")),
                          S("effects", S("font", S("size", 1.27, 1.27)))))
    for p in sdef.pins:
        if p.unit in (0, unit):
            node.append(S("pin", p.number, S("uuid", uid(project, "pin", ref, unit, p.number))))
    node.append(S("instances", S("project", project.name,
                                 S("path", "/" + root_uuid(project), S("reference", ref), S("unit", unit)))))
    return node


def build(project: Project, libs: KiCadLibs) -> str:
    pin_net = project.pin_net()
    lib_symbols: dict[str, list] = {}
    version = BASE_SCH_VERSION
    items: list[list] = []

    # ---------------------------------------------------------- liste des blocs à placer
    blocks = []   # (ref, unit, sdef, comp)
    for comp in sorted(project.components.values(), key=lambda c: _natural(c.ref)):
        sdef = libs.symbol(comp.symbol)
        lib_symbols[sdef.lib_id] = sdef.node
        version = max(version, sdef.version)
        for unit in range(1, sdef.units + 1):
            if not any(p.unit in (0, unit) for p in sdef.pins) and sdef.units > 1:
                continue
            blocks.append((comp.ref, unit, sdef, comp))

    # nets d'alimentation sans source -> PWR_FLAG
    flag_nets = []
    for net, pins in project.nets.items():
        types = set()
        for pin in pins:
            ref, num = pin.split(".", 1)
            comp = project.components.get(ref)
            if not comp:
                continue
            for p in libs.symbol(comp.symbol).pins:
                if p.number == num:
                    types.add(p.etype)
        if types & POWER_IN and not types & POWER_OUT:
            flag_nets.append(net)
    flag_def = libs.symbol("power:PWR_FLAG") if flag_nets else None
    if flag_def:
        lib_symbols[flag_def.lib_id] = flag_def.node

    # ---------------------------------------------------------- disposition en lignes
    sizes = []
    for ref, unit, sdef, comp in blocks:
        x0, y0, x1, y1 = _pin_extent(sdef, unit)
        sizes.append((x1 - x0 + 2 * LABEL_ROOM, y1 - y0 + 12.7, x0, y1))
    total_area = sum(w * h for w, h, _, _ in sizes) * 1.6 + len(flag_nets) * 300
    paper = PAPERS[-1]
    for pp in PAPERS:
        if pp[1] * pp[2] * 0.55 >= total_area:
            paper = pp
            break
    margin = 25.4
    usable_w = paper[1] - 2 * margin
    cx, cy, row_h = margin, margin + 10, 0.0
    for (ref, unit, sdef, comp), (w, h, x0, y1) in zip(blocks, sizes):
        if cx + w > margin + usable_w and cx > margin:
            cx = margin
            cy += row_h
            row_h = 0
        ox = _snap(cx + LABEL_ROOM - x0)
        oy = _snap(cy + 6.35 + y1)
        values = {"Reference": ref, "Value": comp.value, "Footprint": comp.footprint}
        if comp.lcsc:
            values["LCSC"] = comp.lcsc
        items.append(_instance(project, sdef, ref, unit, ox, oy, values, dnp=comp.dnp))
        for p in sdef.pins:
            if p.unit not in (0, unit):
                continue
            px, py = ox + p.x, oy - p.y
            net = pin_net.get(f"{ref}.{p.number}")
            if net:
                items.append(_label(project, net, px, py, _out_dir(p.angle), (ref, unit, p.number)))
            elif p.etype != "no_connect":
                items.append(S("no_connect", S("at", px, py), S("uuid", uid(project, "nc", ref, unit, p.number))))
        cx += w
        row_h = max(row_h, h)

    # PWR_FLAG en dernière ligne
    cx, cy = margin, cy + row_h + 5
    for i, net in enumerate(flag_nets):
        if cx + 25 > margin + usable_w:
            cx, cy = margin, cy + 15
        x, y = _snap(cx), _snap(cy + 5)
        ref = f"#FLG{i + 1:02d}"
        items.append(_instance(project, flag_def, ref, 1, x, y, {"Reference": ref, "Value": "PWR_FLAG"},
                               in_bom=False, on_board=False))
        pin = flag_def.pins[0]
        items.append(_label(project, net, x + pin.x, y - pin.y, 270, ("flag", net)))
        cx += 25

    today = datetime.date.today().isoformat()
    root = S("kicad_sch", S("version", version), S("generator", "openpcb"), S("generator_version", "0.1"),
             S("uuid", root_uuid(project)), S("paper", paper[0]),
             S("title_block", S("title", project.name), S("date", today), S("rev", "1"),
               S("company", "Généré par OpenPCB"), S("comment", 1, project.description[:120])),
             S("lib_symbols", *lib_symbols.values()))
    root += items
    root.append(S("sheet_instances", S("path", "/", S("page", "1"))))
    root.append(S("embedded_fonts", Sym("no")))
    return sx.dumps(root) + "\n"


def write(project: Project, libs: KiCadLibs):
    f = project.path / f"{project.name}.kicad_sch"
    f.write_text(build(project, libs), encoding="utf-8")
    return f
