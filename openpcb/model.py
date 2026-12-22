"""Modèle de projet OpenPCB : composants, équipotentielles (nets), carte.

Le projet est stocké dans <dossier>/openpcb.json ; les fichiers KiCad sont régénérés à partir de lui.
"""
from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path

from . import library
from .kicadlib import KiCadLibs, LibraryError

PROJECT_FILE = "openpcb.json"
NAME_RE = re.compile(r"^[A-Za-z0-9_\-]{1,60}$")


@dataclass
class Component:
    ref: str
    symbol: str
    footprint: str
    value: str
    lcsc: str = ""
    part_id: str = ""
    description: str = ""
    x: float | None = None        # position PCB (mm), None = non placé
    y: float | None = None
    rotation: float = 0.0
    side: str = "top"             # top / bottom
    locked: bool = False
    dnp: bool = False             # ne pas monter


@dataclass
class Board:
    width: float = 50.0
    height: float = 40.0
    layers: int = 2
    thickness: float = 1.6
    corner_radius: float = 0.0
    gnd_pour: bool = True         # plan de masse sur les deux faces
    mounting_holes: bool = False  # 4 trous M3 dans les coins


@dataclass
class Project:
    name: str
    description: str = ""
    board: Board = field(default_factory=Board)
    components: dict[str, Component] = field(default_factory=dict)
    nets: dict[str, list[str]] = field(default_factory=dict)   # "GND": ["R1.2", "U1.1"]
    net_classes: dict[str, dict] = field(default_factory=dict)  # "Puissance": {"track": 0.5, "nets": ["VIN"]}
    path: Path | None = None

    # ------------------------------------------------------------- persistance
    def to_dict(self) -> dict:
        return {
            "format": "openpcb/1",
            "name": self.name,
            "description": self.description,
            "board": asdict(self.board),
            "components": [asdict(c) for c in self.components.values()],
            "nets": self.nets,
            "net_classes": self.net_classes,
        }

    @classmethod
    def from_dict(cls, d: dict, path: Path | None = None) -> "Project":
        p = cls(name=d["name"], description=d.get("description", ""))
        p.board = Board(**{k: v for k, v in d.get("board", {}).items() if k in Board.__dataclass_fields__})
        for c in d.get("components", []):
            comp = Component(**{k: v for k, v in c.items() if k in Component.__dataclass_fields__})
            p.components[comp.ref] = comp
        p.nets = {k: list(v) for k, v in d.get("nets", {}).items()}
        p.net_classes = d.get("net_classes", {})
        p.path = path
        return p

    def save(self) -> Path:
        if not self.path:
            raise ValueError("Projet sans dossier")
        self.path.mkdir(parents=True, exist_ok=True)
        f = self.path / PROJECT_FILE
        f.write_text(json.dumps(self.to_dict(), indent=2, ensure_ascii=False), encoding="utf-8")
        return f

    @classmethod
    def load(cls, folder: Path) -> "Project":
        f = Path(folder) / PROJECT_FILE
        if not f.exists():
            raise FileNotFoundError(f"Pas de projet OpenPCB dans {folder}")
        return cls.from_dict(json.loads(f.read_text(encoding="utf-8")), Path(folder))

    # ------------------------------------------------------------- composants
    def next_ref(self, prefix: str) -> str:
        prefix = re.sub(r"[^A-Za-z#]", "", prefix) or "U"
        n = 1
        while f"{prefix}{n}" in self.components:
            n += 1
        return f"{prefix}{n}"

    def add_component(self, libs: KiCadLibs, part_id: str = "", ref: str = "", value: str = "",
                      symbol: str = "", footprint: str = "", lcsc: str = "", description: str = "") -> Component:
        part = library.get_part(part_id) if part_id else None
        if part_id and not part:
            raise ValueError(f"Composant « {part_id} » absent de la bibliothèque (voir search_parts)")
        symbol = symbol or (part or {}).get("symbol", "")
        footprint = footprint if footprint else (part or {}).get("footprint", "")
        if not symbol:
            raise ValueError("Indiquez part_id (bibliothèque OpenPCB) ou symbol (ex. Device:R)")
        sdef = libs.symbol(symbol)                    # vérifie que le symbole existe
        if sdef.is_power:
            raise ValueError("Les symboles d'alimentation ne sont pas nécessaires : nommez simplement le net (GND, +3V3...)")
        footprint = footprint or sdef.default_footprint
        if not footprint:
            raise ValueError(f"Aucune empreinte pour {symbol} : précisez footprint (ex. Package_SO:SOIC-8_3.9x4.9mm_P1.27mm)")
        fdef = libs.footprint(footprint)              # vérifie que l'empreinte existe
        sym_pins = {pad for p in sdef.pins for pad in p.pads}
        pads = {p.number for p in fdef.pads if p.number}
        missing = sorted(sym_pins - pads, key=_natural)
        if missing:
            raise LibraryError(f"Empreinte {footprint} incompatible avec {symbol} : broches sans pastille {missing}")
        if not ref:
            ref = self.next_ref(_ref_prefix(sdef.node))
        if ref in self.components:
            raise ValueError(f"La référence {ref} existe déjà")
        comp = Component(
            ref=ref, symbol=symbol, footprint=footprint,
            value=value or (part or {}).get("value", "") or symbol.split(":")[1],
            lcsc=lcsc or (part or {}).get("lcsc", ""),
            part_id=(part or {}).get("id", ""),
            description=description or (part or {}).get("description", ""),
        )
        self.components[ref] = comp
        return comp

    def remove_component(self, ref: str) -> None:
        if ref not in self.components:
            raise KeyError(f"Composant {ref} inconnu")
        del self.components[ref]
        for name in list(self.nets):
            self.nets[name] = [c for c in self.nets[name] if c.split(".", 1)[0] != ref]
            if not self.nets[name]:
                del self.nets[name]

    def update_component(self, ref: str, **fields) -> Component:
        c = self.components.get(ref)
        if not c:
            raise KeyError(f"Composant {ref} inconnu")
        for k, v in fields.items():
            if v is None or k not in Component.__dataclass_fields__ or k in ("ref", "symbol"):
                continue
            setattr(c, k, v)
        return c

    # ------------------------------------------------------------- nets
    def resolve_pin(self, libs: KiCadLibs, spec: str) -> list[str]:
        """« U1.VO » ou « U1.2 » -> ["U1.2"] ; un nom partagé (GND) renvoie toutes les broches."""
        if "." not in spec:
            raise ValueError(f"Broche « {spec} » invalide : format REF.BROCHE (ex. R1.1, U1.VO)")
        ref, pin = spec.split(".", 1)
        comp = self.components.get(ref)
        if not comp:
            raise KeyError(f"Composant {ref} inconnu")
        sdef = libs.symbol(comp.symbol)
        nums = {p.number for p in sdef.pins}
        if pin in nums:
            return [f"{ref}.{pin}"]
        for p in sdef.pins:                      # numéro de pastille d'une broche empilée
            if pin in p.pads:
                return [f"{ref}.{p.number}"]
        matches = sorted({p.number for p in sdef.pins if p.name.upper() == pin.upper()}, key=_natural)
        if not matches:
            names = sorted({f"{p.number}={p.name}" if p.name else p.number for p in sdef.pins}, key=_natural)
            raise ValueError(f"{ref} n'a pas de broche « {pin} ». Broches : {', '.join(names)}")
        return [f"{ref}.{m}" for m in matches]

    def connect(self, libs: KiCadLibs, net: str, pins: list[str]) -> dict:
        net = net.strip()
        if not net:
            raise ValueError("Nom de net vide")
        resolved: list[str] = []
        for spec in pins:
            resolved += self.resolve_pin(libs, spec)
        moved = []
        for r in resolved:
            for other, members in self.nets.items():
                if other != net and r in members:
                    members.remove(r)
                    moved.append(f"{r} retiré de {other}")
        self.nets = {k: v for k, v in self.nets.items() if v}
        members = self.nets.setdefault(net, [])
        for r in resolved:
            if r not in members:
                members.append(r)
        return {"net": net, "pins": members, "moved": moved}

    def disconnect(self, pins: list[str]) -> None:
        for name in list(self.nets):
            self.nets[name] = [p for p in self.nets[name] if p not in pins]
            if not self.nets[name]:
                del self.nets[name]

    def pin_net(self) -> dict[str, str]:
        """Broche symbole -> net (clé REF.NUMÉRO_SYMBOLE)."""
        return {pin: net for net, pins in self.nets.items() for pin in pins}

    def pad_net(self, libs: KiCadLibs) -> dict[str, str]:
        """Pastille -> net (clé REF.NUMÉRO_PASTILLE), broches empilées développées."""
        out = {}
        for net, pins in self.nets.items():
            for spec in pins:
                ref, num = spec.split(".", 1)
                comp = self.components.get(ref)
                pads = (num,)
                if comp:
                    for p in libs.symbol(comp.symbol).pins:
                        if p.number == num:
                            pads = p.pads
                            break
                for pad in pads:
                    out[f"{ref}.{pad}"] = net
        return out

    def summary(self) -> dict:
        return {
            "name": self.name,
            "description": self.description,
            "board": asdict(self.board),
            "components": [
                {"ref": c.ref, "value": c.value, "symbol": c.symbol, "footprint": c.footprint, "lcsc": c.lcsc,
                 "placed": c.x is not None, "x": c.x, "y": c.y, "rotation": c.rotation, "side": c.side}
                for c in sorted(self.components.values(), key=lambda c: _natural(c.ref))
            ],
            "nets": self.nets,
        }


def _ref_prefix(node) -> str:
    from .sexpr import find_all
    for p in find_all(node, "property"):
        if p[1] == "Reference":
            return str(p[2])
    return "U"


def _natural(s: str):
    return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", s)]


def projects_root(cfg: dict) -> Path:
    return Path(cfg["projects_dir"])


def create_project(cfg: dict, name: str, description: str = "", width: float = 50, height: float = 40, layers: int = 2) -> Project:
    if not NAME_RE.match(name):
        raise ValueError("Nom de projet : lettres, chiffres, - et _ uniquement (60 caractères max)")
    folder = projects_root(cfg) / name
    if (folder / PROJECT_FILE).exists():
        raise FileExistsError(f"Le projet {name} existe déjà")
    if layers not in (1, 2, 4):
        raise ValueError("Nombre de couches : 1, 2 ou 4")
    p = Project(name=name, description=description, board=Board(width=width, height=height, layers=layers), path=folder)
    p.save()
    return p


def list_projects(cfg: dict) -> list[dict]:
    root = projects_root(cfg)
    out = []
    if root.is_dir():
        for d in sorted(root.iterdir()):
            f = d / PROJECT_FILE
            if f.exists():
                try:
                    data = json.loads(f.read_text(encoding="utf-8"))
                    out.append({"name": data["name"], "description": data.get("description", ""),
                                "components": len(data.get("components", [])), "path": str(d),
                                "modified": f.stat().st_mtime})
                except (OSError, json.JSONDecodeError, KeyError):
                    pass
    return out


def open_project(cfg: dict, name: str) -> Project:
    if not NAME_RE.match(name):
        raise ValueError("Nom de projet invalide")
    return Project.load(projects_root(cfg) / name)
