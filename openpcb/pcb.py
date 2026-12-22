"""Génération du circuit imprimé KiCad (.kicad_pcb) : empreintes, nets, contour, plans de masse."""
from __future__ import annotations

import copy
import math
import re

from . import jlc_rules
from . import sexpr as sx
from .kicadlib import KiCadLibs, rotate_point, rotated_bbox
from .model import Project, _natural
from .schematic import symbol_uuid, uid
from .sexpr import S, Sym, find, find_all, head

BASE_PCB_VERSION = 20241229


def kicad_net(name: str) -> str:
    """Nom de net tel que KiCad le déduit d'une étiquette locale du schéma racine."""
    if name.startswith("unconnected-("):
        return name
    return "/" + name


def _unconnected_nets(project, libs, pad_net: dict) -> dict:
    """Pastilles reliées à une broche du symbole mais à aucun net : KiCad leur donne un net propre."""
    out = {}
    for c in project.components.values():
        for pin in libs.symbol(c.symbol).pins:
            for pad in pin.pads:
                key = f"{c.ref}.{pad}"
                if key in pad_net or key in out:
                    continue
                name = pin.name if pin.name and pin.name != "~" else ""
                name = name.replace("\\", "{backslash}").replace("/", "{slash}").replace("\n", "{return}")
                out[key] = f"unconnected-({c.ref}-{name}-Pad{pad})" if name else f"unconnected-({c.ref}-Pad{pad})"
    return out
EDGE_MARGIN = 1.5     # distance mini composant / bord (mm)
SPACING = 1.2         # écart entre courtyards (mm)

LAYERS_2 = [
    (0, "F.Cu", "signal", None), (2, "B.Cu", "signal", None),
]
LAYERS_4 = [
    (0, "F.Cu", "signal", None), (4, "In1.Cu", "signal", None), (6, "In2.Cu", "signal", None),
    (2, "B.Cu", "signal", None),
]
LAYERS_USER = [
    (9, "F.Adhes", "user", "F.Adhesive"), (11, "B.Adhes", "user", "B.Adhesive"),
    (13, "F.Paste", "user", None), (15, "B.Paste", "user", None),
    (5, "F.SilkS", "user", "F.Silkscreen"), (7, "B.SilkS", "user", "B.Silkscreen"),
    (1, "F.Mask", "user", None), (3, "B.Mask", "user", None),
    (17, "Dwgs.User", "user", "User.Drawings"), (19, "Cmts.User", "user", "User.Comments"),
    (21, "Eco1.User", "user", "User.Eco1"), (23, "Eco2.User", "user", "User.Eco2"),
    (25, "Edge.Cuts", "user", None), (27, "Margin", "user", None),
    (31, "F.CrtYd", "user", "F.Courtyard"), (29, "B.CrtYd", "user", "B.Courtyard"),
    (35, "F.Fab", "user", None), (33, "B.Fab", "user", None),
]


class PlacementError(Exception):
    pass


# --------------------------------------------------------------------------- placement auto
EDGE_KINDS = ("Connector", "TerminalBlock", "RF_Module", "Button_Switch_THT")


def _is_edge_part(c) -> str:
    """'rf' pour un module radio (antenne au bord), 'conn' pour un connecteur, '' sinon."""
    lib = c.footprint.split(":", 1)[0]
    if lib.startswith("RF_Module"):
        return "rf"
    if lib.startswith(("Connector", "TerminalBlock")) and not lib.startswith("Connector_PinHeader"):
        return "conn"
    return ""


def auto_place(project: Project, libs: KiCadLibs, only_unplaced: bool = True) -> list[str]:
    """Placement automatique :
    1. modules radio au bord haut (antenne vers l'extérieur), connecteurs au bord bas/gauche/droite ;
    2. gros circuits au plus près du centre ;
    3. petits composants au plus près du composant auquel ils sont le plus reliés (découplage...).
    """
    b = project.board
    comps = [c for c in project.components.values() if not c.locked and (c.x is None or not only_unplaced)]
    if not comps:
        return []
    fixed = [c for c in project.components.values() if c not in comps and c.x is not None]

    links: dict[str, dict[str, int]] = {c.ref: {} for c in project.components.values()}
    for net, pins in project.nets.items():
        refs = {p.split(".")[0] for p in pins}
        weight = 1 if jlc_rules.is_power_net(net) else 3
        if len(refs) > 12:
            continue
        for a in refs:
            for bb in refs:
                if a != bb and a in links:
                    links[a][bb] = links[a].get(bb, 0) + weight

    def bbox(c):
        return rotated_bbox(libs.footprint(c.footprint).bbox, c.rotation)

    def area(c):
        x0, y0, x1, y1 = bbox(c)
        return (x1 - x0) * (y1 - y0)

    occupied: list[tuple] = []
    for c in fixed:
        x0, y0, x1, y1 = bbox(c)
        occupied.append((c.x + x0, c.y + y0, c.x + x1, c.y + y1))

    def free(r, gap=SPACING):
        for o in occupied:
            if not (r[2] + gap <= o[0] or r[0] >= o[2] + gap or r[3] + gap <= o[1] or r[1] >= o[3] + gap):
                return False
        return True

    def put(c, ox, oy):
        x0, y0, x1, y1 = bbox(c)
        c.x, c.y = round(ox, 3), round(oy, 3)
        occupied.append((ox + x0, oy + y0, ox + x1, oy + y1))

    def best_spot(c, tx, ty, positions=None, margin=EDGE_MARGIN):
        """Origine libre la plus proche de (tx, ty) pour le centre du composant."""
        x0, y0, x1, y1 = bbox(c)
        w, h = x1 - x0, y1 - y0
        cands = positions
        if cands is None:
            step = 0.5
            cands = []
            nx = int((b.width - 2 * margin - w) / step) + 1
            ny = int((b.height - 2 * margin - h) / step) + 1
            for i in range(max(nx, 0)):
                for j in range(max(ny, 0)):
                    cands.append((margin + i * step, margin + j * step))
        best = None
        for (rx, ry) in sorted(cands, key=lambda p: (p[0] + w / 2 - tx) ** 2 + (p[1] + h / 2 - ty) ** 2):
            r = (rx, ry, rx + w, ry + h)
            if r[0] < -1e-6 or r[1] < -1e-6 or r[2] > b.width + 1e-6 or r[3] > b.height + 1e-6:
                continue
            if free(r):
                best = (rx - x0, ry - y0)
                break
        return best

    placed = []
    todo = list(comps)

    # 1. bords
    for c in sorted([c for c in todo if _is_edge_part(c)], key=area, reverse=True):
        kind = _is_edge_part(c)
        x0, y0, x1, y1 = bbox(c)
        w, h = x1 - x0, y1 - y0
        step = 0.5
        if kind == "rf":
            edges = [[(x, 0.0) for x in [i * step for i in range(int((b.width - w) / step) + 1)]]]
            targets = [(b.width / 2, 0)]
        else:
            # ouverture du connecteur vers le bas de l'empreinte -> bord bas ; sinon bords gauche/droite
            edges = [[(x, b.height - h) for x in [i * step for i in range(int((b.width - w) / step) + 1)]],
                     [(0.0, y) for y in [i * step for i in range(int((b.height - h) / step) + 1)]],
                     [(b.width - w, y) for y in [i * step for i in range(int((b.height - h) / step) + 1)]]]
            targets = [(b.width / 2, b.height), (0, b.height / 2), (b.width, b.height / 2)]
        spot = None
        for cands, (tx, ty) in zip(edges, targets):
            spot = best_spot(c, tx, ty, cands)
            if spot:
                break
        if not spot:
            spot = best_spot(c, b.width / 2, b.height / 2)
        if not spot:
            raise PlacementError(f"Plus de place pour {c.ref} ({w:.1f} x {h:.1f} mm) sur une carte de "
                                 f"{b.width} x {b.height} mm : agrandissez la carte (set_board) ou placez à la main")
        put(c, *spot)
        placed.append(c.ref)
        todo.remove(c)

    # 2 et 3. gros composants puis petits, près de leurs voisins
    big = sorted([c for c in todo if area(c) >= 20], key=area, reverse=True)
    small = sorted([c for c in todo if area(c) < 20], key=area, reverse=True)
    for group in (big, small):
        while group:
            placed_refs = {c.ref for c in project.components.values() if c.x is not None and c not in group}
            def score(c):
                return sum(n for r, n in links[c.ref].items() if r in placed_refs)
            c = max(group, key=lambda c: (score(c), area(c)))
            group.remove(c)
            neigh = [(project.components[r], n) for r, n in links[c.ref].items()
                     if r in placed_refs and project.components[r].x is not None]
            if neigh:
                tot = sum(n for _, n in neigh)
                tx = sum(o.x * n for o, n in neigh) / tot
                ty = sum(o.y * n for o, n in neigh) / tot
            else:
                tx, ty = b.width / 2, b.height / 2
            spot = best_spot(c, tx, ty)
            if not spot:
                x0, y0, x1, y1 = bbox(c)
                raise PlacementError(
                    f"Plus de place pour {c.ref} ({x1 - x0:.1f} x {y1 - y0:.1f} mm) sur une carte de "
                    f"{b.width} x {b.height} mm : agrandissez la carte (set_board) ou placez à la main (place_component)")
            put(c, *spot)
            placed.append(c.ref)
    return placed


# --------------------------------------------------------------------------- génération
def _rotate_children(node: list, rot: float):
    """Ajoute la rotation de l'empreinte aux angles des pastilles et textes (convention .kicad_pcb)."""
    if not rot:
        return
    for c in node[1:]:
        if not isinstance(c, list):
            continue
        if head(c) in ("pad", "property", "fp_text"):
            at = find(c, "at")
            if at is not None:
                ang = float(at[3]) if len(at) > 3 else 0.0
                new = (ang + rot) % 360
                if len(at) > 3:
                    at[3] = sx.fmt_num(new)
                else:
                    at.append(sx.fmt_num(new))


def _footprint_node(project: Project, libs: KiCadLibs, comp, net_ids: dict[str, int], pin_net: dict[str, str]):
    fdef = libs.footprint(comp.footprint)
    node = copy.deepcopy(fdef.node)
    node[1] = comp.footprint
    for k in ("version", "generator", "generator_version", "layer", "locked"):
        sx.remove_all(node, k)
    header = [S("layer", "F.Cu"), S("uuid", uid(project, "fp", comp.ref)),
              S("at", comp.x, comp.y, comp.rotation) if comp.rotation else S("at", comp.x, comp.y)]
    if comp.locked:
        header.insert(0, S("locked", Sym("yes")))
    node[2:2] = header
    for p in find_all(node, "property"):
        if p[1] == "Reference":
            p[2] = comp.ref
        elif p[1] == "Value":
            p[2] = comp.value
    for t in find_all(node, "fp_text"):
        if len(t) > 2 and t[1] == "reference":
            t[2] = comp.ref
        elif len(t) > 2 and t[1] == "value":
            t[2] = comp.value
    # propriétés utiles (LCSC pour la BOM)
    insert_at = max(i for i, c in enumerate(node) if head(c) in ("property", "fp_text", "tags", "descr", "at")) + 1
    extra = []
    if comp.lcsc:
        extra.append(S("property", "LCSC", comp.lcsc, S("at", 0, 0, 0), S("unlocked", Sym("yes")),
                       S("layer", "F.Fab"), S("hide", Sym("yes")), S("uuid", uid(project, "lcsc", comp.ref)),
                       S("effects", S("font", S("size", 1, 1), S("thickness", 0.15)))))
    extra += [S("path", "/" + symbol_uuid(project, comp.ref, 1)), S("sheetname", "/"),
              S("sheetfile", f"{project.name}.kicad_sch")]
    node[insert_at:insert_at] = extra
    if comp.dnp:
        attr = find(node, "attr")
        if attr is not None and "dnp" not in [str(a) for a in attr[1:]]:
            attr.append(Sym("dnp"))
    # pastilles : net + uuid
    for i, pad in enumerate(find_all(node, "pad")):
        num = str(pad[1])
        net = pin_net.get(f"{comp.ref}.{num}") if num else None
        sx.remove_all(pad, "net")
        if net:
            idx = next((j for j, c in enumerate(pad) if head(c) == "layers"), len(pad) - 1) + 1
            pad.insert(idx, S("net", net_ids[net], kicad_net(net)))
        if find(pad, "uuid") is None:
            pad.append(S("uuid", uid(project, "pad", comp.ref, num, i)))
    # uuid des éléments graphiques
    for i, c in enumerate(node[1:]):
        if isinstance(c, list) and head(c) in ("fp_line", "fp_rect", "fp_circle", "fp_arc", "fp_poly", "fp_text", "property") \
                and find(c, "uuid") is None:
            c.append(S("uuid", uid(project, "gfx", comp.ref, i)))
    _rotate_children(node, comp.rotation)
    return node


def _edge(project: Project) -> list[list]:
    b = project.board
    w = 0.1
    r = min(b.corner_radius, b.width / 2, b.height / 2)
    if r <= 0:
        return [S("gr_rect", S("start", 0, 0), S("end", b.width, b.height),
                  S("stroke", S("width", w), S("type", Sym("default"))), S("fill", Sym("no")),
                  S("layer", "Edge.Cuts"), S("uuid", uid(project, "edge")))]
    out = []
    W, H = b.width, b.height
    lines = [((r, 0), (W - r, 0)), ((W, r), (W, H - r)), ((W - r, H), (r, H)), ((0, H - r), (0, r))]
    for i, (s, e) in enumerate(lines):
        out.append(S("gr_line", S("start", *s), S("end", *e), S("stroke", S("width", w), S("type", Sym("default"))),
                     S("layer", "Edge.Cuts"), S("uuid", uid(project, "edge-l", i))))
    k = r * (1 - math.sqrt(0.5))
    arcs = [((0, r), (k, k), (r, 0)), ((W - r, 0), (W - k, k), (W, r)),
            ((W, H - r), (W - k, H - k), (W - r, H)), ((r, H), (k, H - k), (0, H - r))]
    for i, (s, m, e) in enumerate(arcs):
        out.append(S("gr_arc", S("start", *s), S("mid", *m), S("end", *e),
                     S("stroke", S("width", w), S("type", Sym("default"))),
                     S("layer", "Edge.Cuts"), S("uuid", uid(project, "edge-a", i))))
    return out


def _zone(project: Project, net_id: int, layer: str) -> list:
    b = project.board
    m = 0.0
    pts = S("pts", S("xy", m, m), S("xy", b.width - m, m), S("xy", b.width - m, b.height - m), S("xy", m, b.height - m))
    return S("zone", S("net", net_id), S("net_name", kicad_net("GND")), S("layer", layer), S("uuid", uid(project, "zone", layer)),
             S("hatch", Sym("edge"), 0.5), S("connect_pads", Sym("yes"), S("clearance", 0.3)),
             S("min_thickness", 0.25), S("filled_areas_thickness", Sym("no")),
             S("fill", S("thermal_gap", 0.3), S("thermal_bridge_width", 0.4)),
             S("polygon", pts))


def _antenna_keepouts(project: Project, libs: KiCadLibs) -> list[list]:
    """Zone sans cuivre au-dessus de l'antenne des modules radio (partie du courtyard sans pastilles)."""
    out = []
    for c in project.components.values():
        if c.x is None or not c.footprint.startswith("RF_Module:") or c.rotation % 360:
            continue
        fdef = libs.footprint(c.footprint)
        x0, y0, x1, y1 = fdef.bbox
        top_pad = min((p.y - p.h / 2 for p in fdef.pads if p.number), default=y1)
        if top_pad - y0 < 3:
            continue
        ya, yb = c.y + y0, c.y + top_pad - 1.0
        xa, xb = c.x + x0, c.x + x1
        pts = S("pts", S("xy", xa, ya), S("xy", xb, ya), S("xy", xb, yb), S("xy", xa, yb))
        out.append(S("zone", S("net", 0), S("net_name", ""), S("layers", "F.Cu", "B.Cu"),
                     S("uuid", uid(project, "keepout", c.ref)), S("name", f"Antenne {c.ref}"),
                     S("hatch", Sym("edge"), 0.5), S("connect_pads", S("clearance", 0)),
                     S("min_thickness", 0.25), S("filled_areas_thickness", Sym("no")),
                     S("keepout", S("tracks", Sym("not_allowed")), S("vias", Sym("not_allowed")),
                       S("pads", Sym("allowed")), S("copperpour", Sym("not_allowed")),
                       S("footprints", Sym("allowed"))),
                     S("fill", S("thermal_gap", 0.5), S("thermal_bridge_width", 0.5)),
                     S("polygon", pts)))
    return out


def _mounting_holes(project: Project, libs: KiCadLibs) -> list[list]:
    b = project.board
    try:
        fdef = libs.footprint("MountingHole:MountingHole_3.2mm_M3")
    except Exception:
        return []
    out = []
    off = 3.5
    for i, (x, y) in enumerate([(off, off), (b.width - off, off), (off, b.height - off), (b.width - off, b.height - off)]):
        node = copy.deepcopy(fdef.node)
        node[1] = "MountingHole:MountingHole_3.2mm_M3"
        for k in ("version", "generator", "generator_version", "layer"):
            sx.remove_all(node, k)
        node[2:2] = [S("layer", "F.Cu"), S("uuid", uid(project, "mh", i)), S("at", x, y)]
        for p in find_all(node, "property"):
            if p[1] == "Reference":
                p[2] = f"H{i + 1}"
        for j, c in enumerate(node[1:]):
            if isinstance(c, list) and head(c) in ("fp_circle", "property", "fp_text", "pad", "fp_line") and find(c, "uuid") is None:
                c.append(S("uuid", uid(project, "mhg", i, j)))
        out.append(node)
    return out


def build(project: Project, libs: KiCadLibs, tracks: list[list] | None = None) -> str:
    unplaced = [c.ref for c in project.components.values() if c.x is None]
    if unplaced:
        auto_place(project, libs)
    pin_net = project.pad_net(libs)
    net_names = sorted(project.nets, key=_natural)
    net_ids = {n: i + 1 for i, n in enumerate(net_names)}
    unconnected = _unconnected_nets(project, libs, pin_net)
    for key, name in unconnected.items():
        net_ids[name] = len(net_ids) + 1
        pin_net[key] = name
    b = project.board
    copper = LAYERS_4 if b.layers == 4 else LAYERS_2
    layers = S("layers", *[S(i, name, Sym(kind), *( [alias] if alias else [])) for i, name, kind, alias in copper + LAYERS_USER])
    root = S("kicad_pcb", S("version", BASE_PCB_VERSION), S("generator", "openpcb"), S("generator_version", "0.1"),
             S("general", S("thickness", b.thickness), S("legacy_teardrops", Sym("no"))),
             S("paper", "A4"),
             S("title_block", S("title", project.name), S("company", "Généré par OpenPCB")),
             layers,
             S("setup", S("pad_to_mask_clearance", 0), S("allow_soldermask_bridges_in_footprints", Sym("no")),
               S("tenting", Sym("front"), Sym("back")),
               S("pcbplotparams", S("layerselection", Sym("0x00000000_00000000_55555555_5755f5ff")),
                 S("plot_on_all_layers_selection", Sym("0x00000000_00000000_00000000_00000000")),
                 S("usegerberextensions", Sym("no")), S("usegerberattributes", Sym("yes")),
                 S("usegerberadvancedattributes", Sym("yes")), S("creategerberjobfile", Sym("yes")),
                 S("subtractmaskfromsilk", Sym("yes")), S("outputformat", 1), S("mirror", Sym("no")),
                 S("drillshape", 0), S("scaleselection", 1), S("outputdirectory", "fab/"))),
             S("net", 0, ""))
    for n in net_names:
        root.append(S("net", net_ids[n], kicad_net(n)))
    for name in unconnected.values():
        root.append(S("net", net_ids[name], name))
    for comp in sorted(project.components.values(), key=lambda c: _natural(c.ref)):
        root.append(_footprint_node(project, libs, comp, net_ids, pin_net))
    if b.mounting_holes:
        root += _mounting_holes(project, libs)
    root += _edge(project)
    root += _antenna_keepouts(project, libs)
    # pistes existantes (issues du routage) : on les conserve si les nets existent toujours
    root += tracks or []
    if b.gnd_pour and "GND" in net_ids:
        layers_pour = ["F.Cu", "B.Cu"] if b.layers >= 2 else ["F.Cu"]
        for L in layers_pour:
            root.append(_zone(project, net_ids["GND"], L))
    root.append(S("embedded_fonts", Sym("no")))
    return sx.dumps(root) + "\n"


def read_tracks(pcb_text: str, project: Project) -> list[list]:
    """Récupère pistes et vias d'un .kicad_pcb existant, renumérotés selon les nets actuels."""
    root = sx.parse(pcb_text)
    old = {int(n[1]): n[2].lstrip("/") for n in find_all(root, "net") if len(n) > 2}
    net_names = sorted(project.nets, key=_natural)
    new_ids = {n: i + 1 for i, n in enumerate(net_names)}
    out = []
    for t in root[1:]:
        if head(t) not in ("segment", "via", "arc"):
            continue
        net = find(t, "net")
        if net is None:
            continue
        name = old.get(int(net[1]))
        if name not in new_ids:
            continue
        net[1] = sx.fmt_num(new_ids[name])
        out.append(t)
    return out


def write(project: Project, libs: KiCadLibs, keep_tracks: bool = True):
    f = project.path / f"{project.name}.kicad_pcb"
    tracks = []
    if keep_tracks and f.exists():
        try:
            tracks = read_tracks(f.read_text(encoding="utf-8"), project)
        except Exception:
            tracks = []
    f.write_text(build(project, libs, tracks), encoding="utf-8")
    (project.path / f"{project.name}.kicad_pro").write_text(
        jlc_rules.project_file(project.name, list(project.nets), project.net_classes), encoding="utf-8")
    return f


def pad_positions(project: Project, libs: KiCadLibs) -> list[dict]:
    """Pastilles en coordonnées carte (pour l'aperçu SVG et les contrôles)."""
    pin_net = project.pad_net(libs)
    out = []
    for c in project.components.values():
        if c.x is None:
            continue
        for p in libs.footprint(c.footprint).pads:
            dx, dy = rotate_point(p.x, p.y, c.rotation)
            out.append({"ref": c.ref, "pad": p.number, "x": c.x + dx, "y": c.y + dy, "w": p.w, "h": p.h,
                        "angle": (p.angle + c.rotation) % 360, "shape": p.shape, "kind": p.kind,
                        "drill": p.drill, "net": pin_net.get(f"{c.ref}.{p.number}", "")})
    return out
