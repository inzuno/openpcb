"""Exemple : carte ESP32 alimentée en USB-C (régulateur 3,3 V, LED, bouton reset).

Usage : python -m openpcb example
"""
import sys
from pathlib import Path

from openpcb import config, model, pcb, schematic
from openpcb.kicad import detect
from openpcb.kicadlib import KiCadLibs


def build(projects_dir: str | None = None) -> model.Project:
    cfg = config.load()
    if projects_dir:
        cfg["projects_dir"] = projects_dir
    k = detect(cfg)
    libs = KiCadLibs(k.symbol_dir, k.footprint_dir)
    folder = Path(cfg["projects_dir"]) / "esp32_usb"
    if (folder / model.PROJECT_FILE).exists():
        (folder / model.PROJECT_FILE).unlink()
    p = model.create_project(cfg, "esp32_usb", "ESP32 USB-C, LDO 3,3 V, LED", width=50, height=62)
    for part in ["J_USB_C_16P", "U_AMS1117_3V3", "U_ESP32_WROOM_32E", "C_0805_10U", "C_0805_10U", "C_0603_100N",
                 "R_0603_5K1", "R_0603_5K1", "LED_0603_GREEN", "R_0603_1K", "SW_TACT_SMD", "R_0603_10K", "C_0603_1U"]:
        p.add_component(libs, part)
    c = lambda net, *pins: p.connect(libs, net, list(pins))
    c("VBUS", "J1.VBUS", "U1.VI", "C1.1")
    c("GND", "J1.GND", "J1.SHIELD", "U1.GND", "C1.2", "C2.2", "C3.2", "U2.GND", "R1.2", "R2.2", "D1.K", "SW1.2", "C4.2")
    c("+3V3", "U1.VO", "C2.1", "C3.1", "U2.VDD", "R4.1", "R3.1")
    c("CC1", "J1.CC1", "R1.1")
    c("CC2", "J1.CC2", "R2.1")
    c("LED", "R3.2", "D1.A")
    c("EN", "U2.EN", "R4.2", "SW1.1", "C4.1")
    p.save()
    schematic.write(p, libs)
    pcb.write(p, libs)
    p.save()
    return p


if __name__ == "__main__":
    proj = build(sys.argv[1] if len(sys.argv) > 1 else None)
    print("Projet généré :", proj.path)
