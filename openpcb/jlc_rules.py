"""Capacités de fabrication JLCPCB (offre standard) et règles de conception associées.

Valeurs volontairement un peu plus prudentes que les minimums absolus annoncés par JLCPCB,
pour rester dans l'offre standard (sans surcoût).
"""
from __future__ import annotations

import json
import re

JLC_STANDARD = {
    "min_track_width": 0.1,           # 4 mil : minimum JLCPCB 1-2 couches (0,127 recommandé)
    "min_clearance": 0.1,
    "min_via_diameter": 0.5,
    "min_via_drill": 0.3,
    "min_through_hole_diameter": 0.2,  # vias thermiques des empreintes KiCad (ESP32...) ; JLC accepte 0,2 mm
    "min_via_annular_width": 0.1,
    "min_copper_edge_clearance": 0.3,
    "min_hole_to_hole": 0.5,
    "min_hole_clearance": 0.25,
    "min_silk_clearance": 0.0,
    "min_text_height": 0.8,
    "min_text_thickness": 0.15,
    "min_board_size_mm": 6.0,
    "max_board_2l_mm": (500, 400),
}

DEFAULT_CLASS = {"name": "Default", "clearance": 0.2, "track_width": 0.25, "via_diameter": 0.6, "via_drill": 0.3}
POWER_CLASS = {"name": "Puissance", "clearance": 0.2, "track_width": 0.5, "via_diameter": 0.8, "via_drill": 0.4}
POWER_NET_RE = re.compile(r"^(GND|AGND|PGND|VCC|VDD|VIN|VBUS|VBAT|\+?\d+V\d*|\+?\d+V|V\d+V\d*)$", re.I)


def is_power_net(name: str) -> bool:
    return bool(POWER_NET_RE.match(name))


def _netclass(c: dict) -> dict:
    return {
        "bus_width": 12, "clearance": c["clearance"], "diff_pair_gap": 0.25, "diff_pair_via_gap": 0.25,
        "diff_pair_width": 0.2, "line_style": 0, "microvia_diameter": 0.3, "microvia_drill": 0.1,
        "name": c["name"], "pcb_color": "rgba(0, 0, 0, 0.000)", "priority": 2147483647 if c["name"] == "Default" else 0,
        "schematic_color": "rgba(0, 0, 0, 0.000)", "track_width": c["track_width"],
        "via_diameter": c["via_diameter"], "via_drill": c["via_drill"], "wire_width": 6,
    }


def project_file(name: str, nets: list[str], extra_classes: dict | None = None) -> str:
    r = JLC_STANDARD
    classes = [_netclass(DEFAULT_CLASS), _netclass(POWER_CLASS)]
    patterns = [{"netclass": "Puissance", "pattern": "/" + n} for n in nets if is_power_net(n)]
    for cname, spec in (extra_classes or {}).items():
        c = dict(DEFAULT_CLASS, name=cname)
        c["track_width"] = float(spec.get("track", c["track_width"]))
        c["clearance"] = float(spec.get("clearance", c["clearance"]))
        classes.append(_netclass(c))
        mine = ["/" + n for n in spec.get("nets", [])]
        patterns = [p for p in patterns if p["pattern"] not in mine]
        patterns += [{"netclass": cname, "pattern": n} for n in mine]
    pro = {
        "board": {
            "design_settings": {
                "defaults": {
                    "board_outline_line_width": 0.1, "copper_line_width": 0.2, "copper_text_size_h": 1.5,
                    "copper_text_size_v": 1.5, "copper_text_thickness": 0.3, "silk_line_width": 0.15,
                    "silk_text_size_h": 1.0, "silk_text_size_v": 1.0, "silk_text_thickness": 0.15,
                },
                "meta": {"version": 2},
                "rules": {
                    "allow_blind_buried_vias": False, "allow_microvias": False, "max_error": 0.005,
                    "min_clearance": r["min_clearance"], "min_connection": 0.0,
                    "min_copper_edge_clearance": r["min_copper_edge_clearance"], "min_groove_width": 0.0,
                    "min_hole_clearance": r["min_hole_clearance"], "min_hole_to_hole": r["min_hole_to_hole"],
                    "min_microvia_diameter": 0.2, "min_microvia_drill": 0.1, "min_resolved_spokes": 2,
                    "min_silk_clearance": r["min_silk_clearance"], "min_text_height": r["min_text_height"],
                    "min_text_thickness": r["min_text_thickness"],
                    "min_through_hole_diameter": r["min_through_hole_diameter"],
                    "min_track_width": r["min_track_width"], "min_via_annular_width": r["min_via_annular_width"],
                    "min_via_diameter": r["min_via_diameter"], "solder_mask_to_copper_clearance": 0.0,
                    "use_height_for_length_calcs": True,
                },
                "track_widths": [0.0, 0.25, 0.4, 0.5, 0.8, 1.0],
                "via_dimensions": [{"diameter": 0.0, "drill": 0.0}, {"diameter": 0.6, "drill": 0.3},
                                   {"diameter": 0.8, "drill": 0.4}],
            },
        },
        "net_settings": {
            "classes": classes,
            "meta": {"version": 4},
            "net_colors": None,
            "netclass_assignments": None,
            "netclass_patterns": patterns,
        },
        "meta": {"filename": f"{name}.kicad_pro", "version": 3},
    }
    return json.dumps(pro, indent=2)


def class_for(net: str, extra_classes: dict | None = None) -> dict:
    for cname, spec in (extra_classes or {}).items():
        if net in spec.get("nets", []):
            return dict(DEFAULT_CLASS, name=cname, track_width=float(spec.get("track", 0.25)),
                        clearance=float(spec.get("clearance", 0.2)))
    return POWER_CLASS if is_power_net(net) else DEFAULT_CLASS
