"""Tests OpenPCB. Les tests marqués « libs » exigent les bibliothèques KiCad, « kicad » exigent kicad-cli."""
import json
import os

import pytest

from openpcb import config, library, model, pcb, schematic, sexpr
from openpcb.kicad import detect
from openpcb.kicadlib import KiCadLibs, expand_pin_number


@pytest.fixture(scope="session")
def kicad():
    return detect(config.load())


@pytest.fixture(scope="session")
def libs(kicad):
    if not (kicad.symbol_dir and kicad.footprint_dir):
        pytest.skip("bibliothèques KiCad absentes")
    return KiCadLibs(kicad.symbol_dir, kicad.footprint_dir)


@pytest.fixture()
def cfg(tmp_path, monkeypatch):
    c = config.load()
    c["projects_dir"] = str(tmp_path / "projets")
    return c


def test_sexpr_roundtrip():
    src = '(kicad_pcb (version 20241229) (net 1 "GND") (at 1.5 -2 90) (name "a \\"b\\""))'
    node = sexpr.parse(src)
    again = sexpr.parse(sexpr.dumps(node))
    assert again == node
    assert sexpr.find(node, "net")[2] == "GND"


def test_expand_pin_number():
    assert expand_pin_number("[1,15,38,39]") == ("1", "15", "38", "39")
    assert expand_pin_number("[1-3]") == ("1", "2", "3")
    assert expand_pin_number("A5") == ("A5",)


def test_library_search():
    ids = [p["id"] for p in library.search("bornier vis 2 points 5mm")]
    assert ids[0] == "J_BORNIER_2P"
    assert library.search("régulateur 3,3")[0]["id"] == "U_AMS1117_3V3"
    assert all(p["lcsc"].startswith("C") for p in library.all_parts() if p["lcsc"])


def test_library_parts_valid(libs, cfg):
    """Chaque composant de la bibliothèque : symbole, empreinte et correspondance broches/pastilles."""
    p = model.create_project(cfg, "lib_check", width=200, height=200)
    for part in library.all_parts():
        p.add_component(libs, part["id"])
    assert len(p.components) == len(library.all_parts())


def test_build_files(libs, cfg):
    from openpcb.examples import esp32_usb
    proj = esp32_usb.build(cfg["projects_dir"])
    sch = (proj.path / "esp32_usb.kicad_sch").read_text(encoding="utf-8")
    brd = (proj.path / "esp32_usb.kicad_pcb").read_text(encoding="utf-8")
    sexpr.parse(sch)
    root = sexpr.parse(brd)
    nets = {n[2] for n in sexpr.find_all(root, "net") if len(n) > 2}
    assert "/GND" in nets and "/+3V3" in nets
    assert all(c.x is not None for c in proj.components.values())
    pro = json.loads((proj.path / "esp32_usb.kicad_pro").read_text())
    assert pro["board"]["design_settings"]["rules"]["min_copper_edge_clearance"] == 0.3


def test_connect_by_name_and_errors(libs, cfg):
    p = model.create_project(cfg, "pins", width=40, height=30)
    p.add_component(libs, "U_AMS1117_3V3")
    r = p.connect(libs, "VIN", ["U1.VI"])
    assert r["pins"] == ["U1.3"]
    with pytest.raises(ValueError):
        p.connect(libs, "X", ["U1.NOPE"])
    p.connect(libs, "GND", ["U1.3"])          # déplacement d'un net à l'autre
    assert "VIN" not in p.nets


@pytest.mark.skipif(not os.environ.get("OPENPCB_KICAD_TESTS"), reason="OPENPCB_KICAD_TESTS non défini")
def test_full_pipeline(kicad, libs, cfg, monkeypatch):
    from openpcb import fab, route
    from openpcb.examples import esp32_usb
    if not kicad.cli:
        pytest.skip("kicad-cli absent")
    proj = esp32_usb.build(cfg["projects_dir"])
    assert fab.run_erc(proj, kicad)["error_count"] == 0
    d = fab.run_drc(proj, kicad)
    assert d["error_count"] == 0 and not d["schematic_parity_issues"]
    if kicad.python and os.environ.get("OPENPCB_ROUTE_TESTS"):
        res = route.autoroute(proj, kicad, cfg)
        assert res["unrouted"] == 0
        d = fab.run_drc(proj, kicad)
        assert d["error_count"] == 0 and d["unrouted"] == 0
    out = fab.export_fabrication(proj, kicad, libs)
    assert any(f.endswith(".gtl") for f in out["gerber_files"])
    assert open(out["bom"], encoding="utf-8").readline().startswith("Comment,Designator")


def test_openwebui_url():
    from openpcb.ai import normalize_openwebui_url as n
    assert n("mon-domaine.fr") == "https://mon-domaine.fr/api"
    assert n("https://mon-domaine.fr/") == "https://mon-domaine.fr/api"
    assert n("https://mon-domaine.fr/api/v1") == "https://mon-domaine.fr/api"
    assert n("http://192.168.1.10:8080/api") == "http://192.168.1.10:8080/api"


def test_parse_text_tool_calls():
    from openpcb.ai import parse_text_tool_calls as p
    calls, rest = p('Je cherche.\n<tool_call>{"name": "search_parts", "arguments": {"query": "10k"}}</tool_call>')
    assert calls == [{"name": "search_parts", "arguments": {"query": "10k"}}] and rest == "Je cherche."
    calls, _ = p("<function=connect><parameter=project>x</parameter><parameter=pins>[\"R1.1\"]</parameter></function>")
    assert calls == [{"name": "connect", "arguments": {"project": "x", "pins": ["R1.1"]}}]
    assert p("rien")[0] == []
