"""Aperçu SVG léger de la carte (sans dépendre de kicad-cli)."""
from __future__ import annotations

from html import escape
from pathlib import Path

from . import sexpr as sx
from .kicadlib import KiCadLibs, rotated_bbox
from .model import Project
from .pcb import pad_positions
from .sexpr import find, find_all, head

COLORS = {"F.Cu": "#c83434", "B.Cu": "#3a6fd8", "In1.Cu": "#c2a03a", "In2.Cu": "#3ac27a"}


def build_svg(project: Project, libs: KiCadLibs) -> str:
    b = project.board
    pad = 2
    W, H = b.width + 2 * pad, b.height + 2 * pad
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{-pad} {-pad} {W} {H}" '
           f'width="{W * 10:.0f}" height="{H * 10:.0f}" font-family="sans-serif">',
           f'<rect x="0" y="0" width="{b.width}" height="{b.height}" rx="{b.corner_radius}" '
           f'fill="#1d3b2a" stroke="#e8d44d" stroke-width="0.15"/>']
    pcbf = project.path / f"{project.name}.kicad_pcb"
    tracks, vias, zones = [], [], []
    if pcbf.exists():
        try:
            root = sx.parse(pcbf.read_text(encoding="utf-8"))
            for t in root[1:]:
                h = head(t)
                if h == "segment":
                    s, e, w, L = find(t, "start"), find(t, "end"), find(t, "width"), find(t, "layer")
                    tracks.append((float(s[1]), float(s[2]), float(e[1]), float(e[2]), float(w[1]), L[1]))
                elif h == "via":
                    at, size = find(t, "at"), find(t, "size")
                    vias.append((float(at[1]), float(at[2]), float(size[1])))
                elif h == "zone":
                    for fp in find_all(t, "filled_polygon"):
                        L = find(fp, "layer")
                        pts = find(fp, "pts")
                        xy = " ".join(f"{float(p[1]):.3f},{float(p[2]):.3f}" for p in find_all(pts, "xy"))
                        zones.append((L[1], xy))
        except Exception:
            pass
    for layer, xy in sorted(zones, key=lambda z: z[0] != "B.Cu"):
        out.append(f'<polygon points="{xy}" fill="{COLORS.get(layer, "#888")}" fill-opacity="0.18"/>')
    for layer in ("B.Cu", "In2.Cu", "In1.Cu", "F.Cu"):
        for x1, y1, x2, y2, w, L in tracks:
            if L == layer:
                out.append(f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="{COLORS.get(L, "#888")}" '
                           f'stroke-width="{w}" stroke-linecap="round" stroke-opacity="0.85"/>')
    for p in pad_positions(project, libs):
        color = "#d9a441" if p["kind"] == "thru_hole" else "#e0b050"
        title = f'{p["ref"]}.{p["pad"]} {p["net"]}'
        if p["shape"] in ("circle",) or (p["shape"] == "oval" and abs(p["w"] - p["h"]) < 1e-6):
            out.append(f'<circle cx="{p["x"]:.3f}" cy="{p["y"]:.3f}" r="{p["w"] / 2:.3f}" fill="{color}">'
                       f'<title>{escape(title)}</title></circle>')
        else:
            rx = min(p["w"], p["h"]) / 2 if p["shape"] in ("oval",) else (min(p["w"], p["h"]) * 0.25 if p["shape"] == "roundrect" else 0)
            out.append(f'<rect x="{p["x"] - p["w"] / 2:.3f}" y="{p["y"] - p["h"] / 2:.3f}" width="{p["w"]:.3f}" '
                       f'height="{p["h"]:.3f}" rx="{rx:.3f}" fill="{color}" '
                       f'transform="rotate({-p["angle"]:.1f} {p["x"]:.3f} {p["y"]:.3f})"><title>{escape(title)}</title></rect>')
        if p["drill"]:
            out.append(f'<circle cx="{p["x"]:.3f}" cy="{p["y"]:.3f}" r="{p["drill"] / 2:.3f}" fill="#1d3b2a"/>')
    for x, y, d in vias:
        out.append(f'<circle cx="{x}" cy="{y}" r="{d / 2}" fill="#bbb"/><circle cx="{x}" cy="{y}" r="{d / 4}" fill="#1d3b2a"/>')
    for c in project.components.values():
        if c.x is None:
            continue
        x0, y0, x1, y1 = rotated_bbox(libs.footprint(c.footprint).bbox, c.rotation)
        out.append(f'<rect x="{c.x + x0:.3f}" y="{c.y + y0:.3f}" width="{x1 - x0:.3f}" height="{y1 - y0:.3f}" '
                   f'fill="none" stroke="#ffffff" stroke-opacity="0.35" stroke-width="0.08"/>')
        size = max(0.8, min(2.0, (x1 - x0) / 4))
        out.append(f'<text x="{c.x:.3f}" y="{c.y + y0 - 0.3:.3f}" font-size="{size:.2f}" fill="#ffffff" '
                   f'text-anchor="middle">{escape(c.ref)}</text>')
    out.append("</svg>")
    return "\n".join(out)


def write_svg(project: Project, libs: KiCadLibs) -> Path:
    f = project.path / "apercu.svg"
    f.write_text(build_svg(project, libs), encoding="utf-8")
    return f
