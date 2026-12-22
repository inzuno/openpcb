"""Vérifie les codes LCSC de la bibliothèque via jlcsearch (réseau requis)."""
import json, sys, urllib.request, urllib.parse, pathlib, yaml
lib = yaml.safe_load((pathlib.Path(__file__).parent.parent / "openpcb/library/components.yaml").read_text(encoding="utf-8"))
for c in lib:
    code = str(c.get("lcsc") or "")
    if not code:
        continue
    url = "https://jlcsearch.tscircuit.com/api/search?" + urllib.parse.urlencode({"q": code, "limit": 1})
    try:
        d = json.load(urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "OpenPCB/0.1"}), timeout=20))["components"]
    except Exception as e:
        print("ERR", c["id"], e); continue
    hit = next((x for x in d if f"C{x['lcsc']}" == code), None)
    if not hit:
        print("NOTFOUND", c["id"], code); continue
    flag = "" if bool(hit["is_basic"]) == bool(c["basic"]) else f" [basic={hit['is_basic']}]"
    print(f"{c['id']:20} {code:8} {hit['mfr'][:24]:24} {hit['package'][:14]:14} {hit['description'][:70]}{flag}")
