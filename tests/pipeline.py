"""Test de bout en bout (nécessite KiCad) : exemple ESP32 -> ERC -> DRC -> routage -> export."""
import json, sys, time

from openpcb import config, fab, route
from openpcb.kicad import detect
from openpcb.kicadlib import KiCadLibs
from openpcb.examples import esp32_usb

cfg = config.load()
k = detect(cfg)
print("KiCad :", k.as_dict())
libs = KiCadLibs(k.symbol_dir, k.footprint_dir)
p = esp32_usb.build()
t = time.time()
print("ERC", json.dumps(fab.run_erc(p, k), ensure_ascii=False, indent=1)[:1500])
d = fab.run_drc(p, k)
print("DRC avant routage : erreurs", d["error_count"], "non routés", d["unrouted"], d["errors"][:5], d["schematic_parity_issues"][:5])
if "--route" in sys.argv:
    print("Routage", route.autoroute(p, k, cfg))
    d = fab.run_drc(p, k)
    print("DRC après routage : erreurs", d["error_count"], "non routés", d["unrouted"], d["errors"][:8])
print("Export", fab.export_fabrication(p, k, libs))
print("JLC", json.dumps(fab.check_jlcpcb(p, k, libs)["issues"], ensure_ascii=False))
print(f"{time.time()-t:.1f} s")
