"""Outils OpenPCB exposés à l'IA (serveur MCP et chat intégré).

Chaque outil est une fonction Python typée et documentée ; le même registre sert
au serveur MCP (Claude Desktop, Claude Code...) et à l'assistant intégré
(Claude API ou modèle local compatible OpenAI).
"""
from __future__ import annotations

import inspect
import json
import os
import subprocess
import sys
import threading
import typing
import webbrowser
from pathlib import Path

from . import config as config_mod
from . import fab, jlcpcb, library, model, pcb, preview, route, schematic
from .kicad import KiCad, detect
from .kicadlib import KiCadLibs


class Workspace:
    """État partagé : configuration, détection de KiCad, bibliothèques (rechargés à la demande)."""

    def __init__(self):
        self._lock = threading.RLock()
        self.reload()

    def reload(self):
        with self._lock:
            self.cfg = config_mod.load()
            self.kicad: KiCad = detect(self.cfg)
            self._libs = None

    @property
    def libs(self) -> KiCadLibs:
        if self._libs is None:
            if not (self.kicad.symbol_dir and self.kicad.footprint_dir):
                raise RuntimeError("Bibliothèques KiCad introuvables : installez KiCad 9 ou 10 ou réglez les "
                                   "chemins dans Paramètres. " + " ; ".join(self.kicad.problems))
            self._libs = KiCadLibs(self.kicad.symbol_dir, self.kicad.footprint_dir)
        return self._libs

    def project(self, name: str) -> model.Project:
        return model.open_project(self.cfg, name)

    def lock(self):
        return self._lock


WS: Workspace | None = None


def ws() -> Workspace:
    global WS
    if WS is None:
        WS = Workspace()
    return WS


TOOLS: dict[str, typing.Callable] = {}
CONFIRM_TOOLS = {"order_jlcpcb"}


def tool(fn):
    TOOLS[fn.__name__] = fn
    return fn


def _regen(p: model.Project, keep_tracks: bool = True):
    schematic.write(p, ws().libs)
    pcb.write(p, ws().libs, keep_tracks=keep_tracks)
    p.save()


# =========================================================================== projets
@tool
def list_projects() -> list[dict]:
    """Liste les projets OpenPCB existants (nom, description, nombre de composants)."""
    return model.list_projects(ws().cfg)


@tool
def create_project(name: str, description: str = "", width_mm: float = 50, height_mm: float = 40,
                   layers: int = 2) -> dict:
    """Crée un nouveau projet de carte. name : lettres, chiffres, - et _ (ex. « thermostat_esp32 »).
    width_mm/height_mm : dimensions de la carte ; layers : 1, 2 ou 4."""
    p = model.create_project(ws().cfg, name, description, width_mm, height_mm, layers)
    return {"created": p.name, "path": str(p.path)}


@tool
def project_summary(project: str) -> dict:
    """Résumé d'un projet : carte, composants (références, valeurs, positions), nets et leurs broches."""
    return ws().project(project).summary()


@tool
def set_board(project: str, width_mm: float | None = None, height_mm: float | None = None,
              layers: int | None = None, corner_radius_mm: float | None = None, gnd_pour: bool | None = None,
              mounting_holes: bool | None = None, thickness_mm: float | None = None) -> dict:
    """Modifie la carte : dimensions (mm), nombre de couches (1/2/4), rayon des coins, plan de masse GND
    (gnd_pour), 4 trous de fixation M3 (mounting_holes), épaisseur."""
    p = ws().project(project)
    b = p.board
    for attr, val in (("width", width_mm), ("height", height_mm), ("layers", layers),
                      ("corner_radius", corner_radius_mm), ("gnd_pour", gnd_pour),
                      ("mounting_holes", mounting_holes), ("thickness", thickness_mm)):
        if val is not None:
            setattr(b, attr, val)
    if b.layers not in (1, 2, 4):
        raise ValueError("layers doit valoir 1, 2 ou 4")
    p.save()
    return {"board": p.summary()["board"]}


# =========================================================================== bibliothèque
@tool
def search_parts(query: str = "", category: str = "", basic_only: bool = False) -> dict:
    """Cherche dans la bibliothèque OpenPCB de composants standards (symbole + empreinte + code LCSC vérifié).
    À utiliser en priorité. query : mots-clés (ex. « 10k 0603 », « régulateur 3.3 », « usb-c ») ;
    category : resistance, condensateur, led, diode, transistor, alimentation, mcu, interface, memoire,
    analogique, quartz, connecteur, interrupteur, relais, capteur ; basic_only : seulement les « Basic parts » JLCPCB."""
    parts = library.search(query, category, basic_only)
    return {"count": len(parts), "parts": parts, "categories": library.categories()}


@tool
def lcsc_search(query: str, limit: int = 10) -> list[dict]:
    """Cherche une pièce dans le catalogue JLCPCB/LCSC (stock, prix, Basic/Extended). Ne jamais inventer
    de code LCSC : utilisez cet outil quand un composant n'est pas dans la bibliothèque."""
    return library.lcsc_search(query, limit)


@tool
def search_kicad_symbols(query: str) -> list[str]:
    """Cherche un symbole dans les bibliothèques officielles KiCad (renvoie des identifiants « Bibliothèque:Nom »)."""
    return ws().libs.search_symbols(query)


@tool
def search_kicad_footprints(query: str) -> list[str]:
    """Cherche une empreinte dans les bibliothèques officielles KiCad (ex. « SOIC-8 », « 0805 »)."""
    return ws().libs.search_footprints(query)


@tool
def symbol_pins(symbol: str) -> dict:
    """Broches d'un symbole KiCad (numéro, nom, type électrique, unité). Indispensable avant connect :
    les broches s'adressent par « REF.NUMERO » ou « REF.NOM » (ex. U1.VO, U1.3)."""
    s = ws().libs.symbol(symbol)
    return {"symbol": symbol, "units": s.units, "default_footprint": s.default_footprint,
            "pins": [{"number": p.number, "name": p.name, "type": p.etype, "unit": p.unit} for p in s.pins]}


@tool
def add_library_part(id: str, symbol: str, footprint: str, value: str, lcsc: str = "", basic: bool = False,
                     category: str = "perso", description: str = "") -> dict:
    """Ajoute un composant à la bibliothèque personnelle de l'utilisateur (réutilisable dans tous les projets)."""
    ws().libs.symbol(symbol)
    ws().libs.footprint(footprint)
    return library.add_user_part({"id": id, "symbol": symbol, "footprint": footprint, "value": value, "lcsc": lcsc,
                                  "basic": basic, "category": category, "description": description})


# =========================================================================== composants et nets
@tool
def add_component(project: str, part_id: str = "", value: str = "", ref: str = "", symbol: str = "",
                  footprint: str = "", lcsc: str = "", description: str = "") -> dict:
    """Ajoute un composant. Soit part_id (bibliothèque OpenPCB, recommandé), soit symbol + footprint KiCad.
    value/ref/lcsc facultatifs (référence auto : R1, C2, U3...). Renvoie la référence et les broches."""
    p = ws().project(project)
    c = p.add_component(ws().libs, part_id, ref, value, symbol, footprint, lcsc, description)
    p.save()
    s = ws().libs.symbol(c.symbol)
    return {"ref": c.ref, "value": c.value, "footprint": c.footprint, "lcsc": c.lcsc,
            "pins": [f"{pp.number}={pp.name}" if pp.name else pp.number for pp in s.pins]}


@tool
def update_component(project: str, ref: str, value: str | None = None, footprint: str | None = None,
                     lcsc: str | None = None, dnp: bool | None = None, description: str | None = None) -> dict:
    """Modifie un composant (valeur, empreinte, code LCSC, dnp = ne pas monter)."""
    p = ws().project(project)
    if footprint:
        ws().libs.footprint(footprint)
    c = p.update_component(ref, value=value, footprint=footprint, lcsc=lcsc, dnp=dnp, description=description)
    p.save()
    return {"ref": c.ref, "value": c.value, "footprint": c.footprint, "lcsc": c.lcsc, "dnp": c.dnp}


@tool
def remove_component(project: str, ref: str) -> dict:
    """Supprime un composant et ses connexions."""
    p = ws().project(project)
    p.remove_component(ref)
    p.save()
    return {"removed": ref}


@tool
def connect(project: str, net: str, pins: list[str]) -> dict:
    """Relie des broches à un net (équipotentielle). net : nom (GND, +3V3, SDA...). pins : liste
    « REF.BROCHE » par numéro ou nom (ex. ["U1.VO", "C2.1", "U2.VDD"]). Une broche déjà dans un autre net y est retirée.
    Un nom de broche partagé (ex. GND sur un module) relie toutes les broches de ce nom."""
    p = ws().project(project)
    res = p.connect(ws().libs, net, pins)
    p.save()
    return res


@tool
def disconnect(project: str, pins: list[str]) -> dict:
    """Retire des broches (« REF.NUMERO ») de leur net."""
    p = ws().project(project)
    p.disconnect(pins)
    p.save()
    return {"nets": p.nets}


@tool
def set_net_class(project: str, name: str, nets: list[str], track_mm: float = 0.5, clearance_mm: float = 0.2) -> dict:
    """Crée/modifie une classe de nets (largeur de piste spécifique, ex. 1 mm pour un courant de 2 A).
    Les nets d'alimentation (GND, VCC, +5V, +3V3, VIN...) ont déjà une classe « Puissance » à 0,5 mm."""
    p = ws().project(project)
    p.net_classes[name] = {"track": track_mm, "clearance": clearance_mm, "nets": nets}
    p.save()
    return {"net_classes": p.net_classes}


# =========================================================================== placement / génération
@tool
def place_component(project: str, ref: str, x_mm: float, y_mm: float, rotation_deg: float = 0,
                    locked: bool = False) -> dict:
    """Place un composant sur la carte (origine en haut à gauche, Y vers le bas, mm). rotation en degrés
    (0, 90, 180, 270). locked : le placement automatique ne le déplacera plus. Efface le routage existant."""
    p = ws().project(project)
    c = p.update_component(ref, x=x_mm, y=y_mm, rotation=rotation_deg % 360, locked=locked)
    p.save()
    _regen(p, keep_tracks=False)
    res = {"ref": c.ref, "x": c.x, "y": c.y, "rotation": c.rotation, "locked": c.locked}
    warnings = _placement_warnings(p, c)
    if warnings:
        res["warnings"] = warnings
    return res


def _placement_warnings(p: model.Project, c) -> list[str]:
    """Chevauchement de courtyards ou sortie de carte pour le composant qui vient d'être placé."""
    from .kicadlib import rotated_bbox
    libs = ws().libs

    def box(comp):
        x0, y0, x1, y1 = rotated_bbox(libs.footprint(comp.footprint).bbox, comp.rotation)
        return (comp.x + x0, comp.y + y0, comp.x + x1, comp.y + y1)

    me = box(c)
    out = []
    b = p.board
    if me[0] < 0 or me[1] < 0 or me[2] > b.width or me[3] > b.height:
        out.append(f"{c.ref} dépasse du contour de la carte ({b.width} x {b.height} mm)")
    for o in p.components.values():
        if o.ref == c.ref or o.x is None:
            continue
        ob = box(o)
        if me[0] < ob[2] and me[2] > ob[0] and me[1] < ob[3] and me[3] > ob[1]:
            out.append(f"{c.ref} chevauche {o.ref} (courtyards)")
    return out


@tool
def auto_place(project: str, replace_all: bool = False) -> dict:
    """Placement automatique : connecteurs et modules radio au bord, découplages près de leur circuit.
    replace_all=true replace aussi les composants déjà placés (sauf verrouillés). Efface le routage."""
    p = ws().project(project)
    if replace_all:
        for c in p.components.values():
            if not c.locked:
                c.x = c.y = None
    placed = pcb.auto_place(p, ws().libs, only_unplaced=True)
    p.save()
    _regen(p, keep_tracks=False)
    return {"placed": placed, "components": [{"ref": c.ref, "x": c.x, "y": c.y, "rotation": c.rotation}
                                             for c in p.components.values()]}


@tool
def generate_kicad(project: str) -> dict:
    """Génère (ou régénère) les fichiers KiCad : schéma .kicad_sch, circuit .kicad_pcb, projet .kicad_pro
    (règles JLCPCB). Place automatiquement les composants non placés. Conserve le routage si possible."""
    p = ws().project(project)
    _regen(p, keep_tracks=True)
    return {"files": [str(p.path / f"{p.name}{ext}") for ext in (".kicad_sch", ".kicad_pcb", ".kicad_pro")]}


@tool
def run_erc(project: str) -> dict:
    """Contrôle électrique du schéma (ERC KiCad) : broches non connectées, conflits de sorties, alimentation..."""
    p = ws().project(project)
    if not (p.path / f"{p.name}.kicad_sch").exists():
        _regen(p)
    return fab.run_erc(p, ws().kicad)


@tool
def run_drc(project: str) -> dict:
    """Contrôle des règles de conception du PCB (DRC KiCad, règles JLCPCB), remplit les plans de masse,
    compte les connexions non routées et vérifie la cohérence avec le schéma."""
    p = ws().project(project)
    if not (p.path / f"{p.name}.kicad_pcb").exists():
        _regen(p)
    return fab.run_drc(p, ws().kicad)


@tool
def autoroute(project: str, passes: int = 20) -> dict:
    """Routage automatique des pistes avec Freerouting (téléchargé automatiquement au premier usage).
    À lancer après le placement. Vérifiez ensuite avec run_drc."""
    p = ws().project(project)
    _regen(p, keep_tracks=False)
    return route.autoroute(p, ws().kicad, ws().cfg, passes)


@tool
def check_jlcpcb(project: str) -> dict:
    """Contrôle complet avant commande JLCPCB : DRC aux capacités JLC, routage complet, taille de carte,
    composants sans code LCSC, composants Extended (frais), traversants."""
    p = ws().project(project)
    return fab.check_jlcpcb(p, ws().kicad, ws().libs)


@tool
def export_fabrication(project: str) -> dict:
    """Produit les fichiers de fabrication au format JLCPCB : ZIP Gerber + perçages, BOM et CPL (assemblage)."""
    p = ws().project(project)
    return fab.export_fabrication(p, ws().kicad, ws().libs)


@tool
def order_jlcpcb(project: str, confirm: bool = False, quantity: int | None = None, assembly: bool = False) -> dict:
    """Envoie la commande à JLCPCB. N'appelez avec confirm=true QU'APRÈS accord explicite de l'utilisateur.
    Mode « manuel » (défaut) : prépare les fichiers et ouvre la page de devis JLCPCB.
    Mode « api » : utilise l'API JLCPCB (identifiants à renseigner dans Paramètres)."""
    if not confirm:
        return {"needs_confirmation": True,
                "message": "Demandez d'abord l'accord de l'utilisateur, puis rappelez avec confirm=true."}
    p = ws().project(project)
    return jlcpcb.order(p, ws().cfg, ws().kicad, ws().libs, quantity=quantity, assembly=assembly)


@tool
def preview_board(project: str) -> dict:
    """Aperçu SVG de la carte (pastilles, pistes, contour) ; renvoie le chemin du fichier."""
    p = ws().project(project)
    if not (p.path / f"{p.name}.kicad_pcb").exists():
        _regen(p)
    path = preview.write_svg(p, ws().libs)
    return {"svg": str(path)}


@tool
def open_in_kicad(project: str) -> dict:
    """Ouvre le projet dans KiCad pour les retouches manuelles."""
    p = ws().project(project)
    if not (p.path / f"{p.name}.kicad_pro").exists():
        _regen(p)
    pro = p.path / f"{p.name}.kicad_pro"
    k = ws().kicad
    exe = None
    if k.install_dir:
        for cand in (k.install_dir / "bin" / "kicad.exe", k.install_dir / "bin" / "kicad"):
            if cand.exists():
                exe = cand
    if exe:
        subprocess.Popen([str(exe), str(pro)])
    elif sys.platform == "win32":
        os.startfile(str(pro))  # type: ignore[attr-defined]
    else:
        webbrowser.open(pro.as_uri())
    return {"opened": str(pro)}


@tool
def kicad_status() -> dict:
    """État de l'installation : KiCad (version, chemins), routeur, IA et mode JLCPCB configurés."""
    w = ws()
    return {"kicad": w.kicad.as_dict(), "ai_provider": w.cfg["ai"]["provider"],
            "jlcpcb_mode": w.cfg["jlcpcb"]["mode"], "projects_dir": w.cfg["projects_dir"]}


# =========================================================================== schémas JSON pour les LLM
def _json_type(tp) -> dict:
    origin = typing.get_origin(tp)
    args = [a for a in typing.get_args(tp) if a is not type(None)]
    if origin in (typing.Union, getattr(__import__("types"), "UnionType", None)) and args:
        return _json_type(args[0])
    if origin in (list, typing.List):
        return {"type": "array", "items": _json_type(args[0]) if args else {"type": "string"}}
    return {str: {"type": "string"}, int: {"type": "integer"}, float: {"type": "number"},
            bool: {"type": "boolean"}, dict: {"type": "object"}}.get(tp, {"type": "string"})


def tool_schemas() -> list[dict]:
    out = []
    for name, fn in TOOLS.items():
        sig = inspect.signature(fn)
        hints = typing.get_type_hints(fn)
        props, required = {}, []
        for pname, prm in sig.parameters.items():
            props[pname] = _json_type(hints.get(pname, str))
            if prm.default is inspect.Parameter.empty:
                required.append(pname)
        out.append({"name": name, "description": inspect.getdoc(fn) or name,
                    "input_schema": {"type": "object", "properties": props, "required": required}})
    return out


def call(name: str, args: dict) -> str:
    """Exécute un outil et renvoie un JSON (texte) ; les erreurs sont renvoyées lisiblement à l'IA."""
    fn = TOOLS.get(name)
    if not fn:
        return json.dumps({"error": f"Outil inconnu : {name}"}, ensure_ascii=False)
    try:
        sig = inspect.signature(fn)
        clean = {k: v for k, v in (args or {}).items() if k in sig.parameters}
        with ws().lock():
            res = fn(**clean)
        return json.dumps(res, ensure_ascii=False, default=str)
    except Exception as e:  # noqa: BLE001 - l'IA doit voir l'erreur pour se corriger
        return json.dumps({"error": f"{type(e).__name__}: {e}"}, ensure_ascii=False)
