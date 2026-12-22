"""Accès aux bibliothèques officielles KiCad : symboles (.kicad_sym / .kicad_symdir) et empreintes (.pretty)."""
from __future__ import annotations

import copy
import math
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from . import sexpr as sx
from .sexpr import Sym, find, find_all, head


@dataclass
class Pin:
    number: str
    name: str
    x: float          # coordonnées symbole (Y vers le haut)
    y: float
    angle: float
    unit: int
    etype: str
    pads: tuple[str, ...] = ()   # pastilles reliées (broches empilées KiCad 10 : "[1,15,38,39]")


@dataclass
class SymbolDef:
    lib_id: str       # "Device:R"
    node: list        # nœud aplati, renommé "Device:R", prêt pour lib_symbols
    pins: list[Pin]
    units: int
    is_power: bool
    default_footprint: str
    version: int

    def pins_by_key(self) -> dict[str, Pin]:
        """Index par numéro puis par nom (insensible à la casse)."""
        out: dict[str, Pin] = {}
        for p in self.pins:
            out.setdefault(p.number, p)
        for p in self.pins:
            if p.name and p.name not in ("~", ""):
                out.setdefault(p.name.upper(), p)
        return out


@dataclass
class Pad:
    number: str
    kind: str         # smd / thru_hole / np_thru_hole / connect
    shape: str
    x: float
    y: float
    w: float
    h: float
    angle: float
    drill: float


@dataclass
class FootprintDef:
    lib_id: str
    node: list
    pads: list[Pad]
    bbox: tuple[float, float, float, float]   # courtyard (xmin, ymin, xmax, ymax)
    version: int
    is_smd: bool


class LibraryError(Exception):
    pass


class KiCadLibs:
    def __init__(self, symbol_dir: Path | str, footprint_dir: Path | str):
        self.symbol_dir = Path(symbol_dir)
        self.footprint_dir = Path(footprint_dir)
        self._symfile_cache: dict[str, list] = {}

    # ------------------------------------------------------------------ symboles
    def _load_symbol_node(self, lib: str, name: str) -> tuple[list, int]:
        d = self.symbol_dir / f"{lib}.kicad_symdir"
        if d.is_dir():
            f = d / f"{name}.kicad_sym"
            if not f.exists():
                raise LibraryError(f"Symbole {lib}:{name} introuvable")
            root = self._parse_file(f)
            node = next((c for c in find_all(root, "symbol") if c[1] == name), None)
            if node is None:
                raise LibraryError(f"Symbole {lib}:{name} introuvable dans {f}")
            return node, _version(root)
        f = self.symbol_dir / f"{lib}.kicad_sym"
        if not f.exists():
            raise LibraryError(f"Bibliothèque de symboles {lib} introuvable dans {self.symbol_dir}")
        root = self._parse_file(f)
        for c in find_all(root, "symbol"):
            if c[1] == name:
                return c, _version(root)
        raise LibraryError(f"Symbole {lib}:{name} introuvable")

    def _parse_file(self, f: Path) -> list:
        key = str(f)
        if key not in self._symfile_cache:
            self._symfile_cache[key] = sx.parse(f.read_text(encoding="utf-8"))
        return self._symfile_cache[key]

    def _flatten(self, lib: str, name: str, depth: int = 0) -> tuple[list, int]:
        node, ver = self._load_symbol_node(lib, name)
        node = copy.deepcopy(node)
        ext = find(node, "extends")
        if ext is None:
            return node, ver
        if depth > 5:
            raise LibraryError(f"Héritage trop profond pour {lib}:{name}")
        parent, pver = self._flatten(lib, ext[1], depth + 1)
        parent_name = parent[1]
        merged = copy.deepcopy(parent)
        merged[1] = name
        # propriétés : celles de l'enfant remplacent celles du parent
        child_props = {p[1]: p for p in find_all(node, "property")}
        new_children = []
        for c in merged[1:]:
            if head(c) == "property" and c[1] in child_props:
                new_children.append(child_props.pop(c[1]))
            elif head(c) == "symbol":
                c = copy.deepcopy(c)
                c[1] = c[1].replace(parent_name + "_", name + "_", 1)
                new_children.append(c)
            else:
                new_children.append(c)
        # propriétés propres à l'enfant, insérées avant les sous-symboles
        idx = next((i for i, c in enumerate(new_children) if head(c) == "symbol"), len(new_children))
        new_children[idx:idx] = list(child_props.values())
        merged[1:] = [name] + new_children[1:]
        for key in ("in_bom", "on_board", "exclude_from_sim"):
            cv = find(node, key)
            if cv is not None:
                sx.remove_all(merged, key)
                merged.insert(2, cv)
        return merged, max(ver, pver)

    @lru_cache(maxsize=512)
    def symbol(self, lib_id: str) -> SymbolDef:
        if ":" not in lib_id:
            raise LibraryError(f"lib_id invalide : {lib_id} (attendu Bibliothèque:Nom)")
        lib, name = lib_id.split(":", 1)
        node, ver = self._flatten(lib, name)
        node = copy.deepcopy(node)
        node[1] = lib_id
        is_power = find(node, "power") is not None
        pins: list[Pin] = []
        units = 1
        for sub in find_all(node, "symbol"):
            m = re.search(r"_(\d+)_(\d+)$", sub[1])
            unit, style = (int(m.group(1)), int(m.group(2))) if m else (1, 1)
            units = max(units, unit)
            if style not in (0, 1):
                continue
            for p in find_all(sub, "pin"):
                at = find(p, "at")
                nm = find(p, "name")
                nb = find(p, "number")
                number = str(nb[1]) if nb else ""
                pins.append(Pin(
                    number=number, pads=expand_pin_number(number),
                    name=str(nm[1]) if nm else "",
                    x=float(at[1]), y=float(at[2]),
                    angle=float(at[3]) if len(at) > 3 else 0.0,
                    unit=unit, etype=str(p[1]),
                ))
        fp = ""
        for prop in find_all(node, "property"):
            if prop[1] == "Footprint":
                fp = prop[2]
        return SymbolDef(lib_id, node, pins, units, is_power, fp, ver)

    def list_symbols(self, lib: str) -> list[str]:
        d = self.symbol_dir / f"{lib}.kicad_symdir"
        if d.is_dir():
            return sorted(p.stem for p in d.glob("*.kicad_sym"))
        f = self.symbol_dir / f"{lib}.kicad_sym"
        if f.exists():
            return sorted(str(c[1]) for c in find_all(self._parse_file(f), "symbol"))
        return []

    def search_symbols(self, query: str, limit: int = 30) -> list[str]:
        words = [w for w in query.lower().split() if w]
        match = lambda name: all(w in name.lower() for w in words)
        out = []
        for p in sorted(self.symbol_dir.iterdir()):
            lib = p.name.split(".kicad_sym")[0]
            if p.suffix == ".kicad_symdir" or p.name.endswith(".kicad_symdir"):
                for s in p.glob("*.kicad_sym"):
                    if match(f"{lib}:{s.stem}"):
                        out.append(f"{lib}:{s.stem}")
            elif p.suffix == ".kicad_sym":
                text = p.read_text(encoding="utf-8", errors="ignore")
                for m in re.finditer(r'^\t\(symbol "([^"]+)"', text, re.M):
                    if match(f"{lib}:{m.group(1)}"):
                        out.append(f"{lib}:{m.group(1)}")
            if len(out) >= limit:
                break
        return out[:limit]

    # ------------------------------------------------------------------ empreintes
    @lru_cache(maxsize=512)
    def footprint(self, lib_id: str) -> FootprintDef:
        if ":" not in lib_id:
            raise LibraryError(f"Empreinte invalide : {lib_id} (attendu Bibliothèque:Nom)")
        lib, name = lib_id.split(":", 1)
        f = self.footprint_dir / f"{lib}.pretty" / f"{name}.kicad_mod"
        if not f.exists():
            raise LibraryError(f"Empreinte {lib_id} introuvable dans {self.footprint_dir}")
        node = sx.parse(f.read_text(encoding="utf-8"))
        ver_node = find(node, "version")
        ver = int(ver_node[1]) if ver_node else 0
        pads = []
        for p in find_all(node, "pad"):
            at = find(p, "at")
            size = find(p, "size")
            drill = find(p, "drill")
            dval = 0.0
            if drill:
                nums = [c for c in drill[1:] if not isinstance(c, list) and _isnum(c)]
                dval = float(nums[0]) if nums else 0.0
            pads.append(Pad(
                number=str(p[1]), kind=str(p[2]), shape=str(p[3]),
                x=float(at[1]), y=float(at[2]), angle=float(at[3]) if len(at) > 3 else 0.0,
                w=float(size[1]) if size else 0.0, h=float(size[2]) if size else 0.0,
                drill=dval,
            ))
        bbox = _courtyard_bbox(node) or _pads_bbox(pads)
        attr = find(node, "attr")
        is_smd = bool(attr and "smd" in [str(a) for a in attr[1:]])
        return FootprintDef(lib_id, node, pads, bbox, ver, is_smd)

    def search_footprints(self, query: str, limit: int = 30) -> list[str]:
        words = [w for w in query.lower().replace(",", ".").split() if w]
        out = []
        for d in sorted(self.footprint_dir.glob("*.pretty")):
            for f in d.glob("*.kicad_mod"):
                name = f"{d.stem}:{f.stem}".lower()
                if all(w in name for w in words):
                    out.append(f"{d.stem}:{f.stem}")
                    if len(out) >= limit:
                        return out
        return out


def expand_pin_number(number: str) -> tuple[str, ...]:
    """'[1,15,38,39]' -> ('1','15','38','39') ; '[1-4]' -> ('1','2','3','4') ; '5' -> ('5',)."""
    if not (number.startswith("[") and number.endswith("]")):
        return (number,)
    out = []
    for part in number[1:-1].split(","):
        part = part.strip()
        m = re.fullmatch(r"(\D*)(\d+)-(\D*)(\d+)", part)
        if m and m.group(1) == m.group(3):
            out += [f"{m.group(1)}{i}" for i in range(int(m.group(2)), int(m.group(4)) + 1)]
        elif part:
            out.append(part)
    return tuple(out)


def _isnum(v) -> bool:
    try:
        float(v)
        return True
    except (TypeError, ValueError):
        return False


def _version(root: list) -> int:
    v = find(root, "version")
    return int(v[1]) if v else 0


def _courtyard_bbox(node: list):
    xs, ys = [], []
    for c in node[1:]:
        if not isinstance(c, list) or head(c) not in ("fp_line", "fp_rect", "fp_poly", "fp_circle", "fp_arc"):
            continue
        layer = find(c, "layer")
        if not layer or layer[1] not in ("F.CrtYd", "B.CrtYd"):
            continue
        if head(c) == "fp_poly":
            pts = find(c, "pts")
            for xy in find_all(pts, "xy") if pts else []:
                xs.append(float(xy[1])); ys.append(float(xy[2]))
        elif head(c) == "fp_circle":
            ctr, end = find(c, "center"), find(c, "end")
            r = math.hypot(float(end[1]) - float(ctr[1]), float(end[2]) - float(ctr[2]))
            xs += [float(ctr[1]) - r, float(ctr[1]) + r]; ys += [float(ctr[2]) - r, float(ctr[2]) + r]
        else:
            for k in ("start", "end", "mid"):
                pt = find(c, k)
                if pt:
                    xs.append(float(pt[1])); ys.append(float(pt[2]))
    if not xs:
        return None
    return (min(xs), min(ys), max(xs), max(ys))


def _pads_bbox(pads: list[Pad]):
    if not pads:
        return (-1, -1, 1, 1)
    return (
        min(p.x - p.w / 2 for p in pads) - 0.25, min(p.y - p.h / 2 for p in pads) - 0.25,
        max(p.x + p.w / 2 for p in pads) + 0.25, max(p.y + p.h / 2 for p in pads) + 0.25,
    )


def rotated_bbox(bbox, angle_deg: float):
    """Boîte englobante après rotation (convention KiCad : angle anti-horaire, Y vers le bas)."""
    x0, y0, x1, y1 = bbox
    a = math.radians(angle_deg)
    pts = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    rx = [x * math.cos(a) + y * math.sin(a) for x, y in pts]
    ry = [-x * math.sin(a) + y * math.cos(a) for x, y in pts]
    return (min(rx), min(ry), max(rx), max(ry))


def rotate_point(x: float, y: float, angle_deg: float) -> tuple[float, float]:
    a = math.radians(angle_deg)
    return (x * math.cos(a) + y * math.sin(a), -x * math.sin(a) + y * math.cos(a))
