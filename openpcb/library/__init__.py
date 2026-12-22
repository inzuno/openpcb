"""Bibliothèque de composants standards OpenPCB + recherche dans le catalogue JLCPCB/LCSC."""
from __future__ import annotations

import json
import re
import unicodedata
import urllib.parse
import urllib.request
from functools import lru_cache
from pathlib import Path

import yaml

_HERE = Path(__file__).parent
USER_AGENT = "OpenPCB/0.1"


@lru_cache(maxsize=1)
def _builtin() -> tuple[dict, ...]:
    data = yaml.safe_load((_HERE / "components.yaml").read_text(encoding="utf-8"))
    return tuple(data)


def user_library_path() -> Path:
    from ..config import config_dir
    return config_dir() / "composants_perso.yaml"


def all_parts() -> list[dict]:
    parts = [dict(p) for p in _builtin()]
    up = user_library_path()
    if up.exists():
        try:
            parts += [dict(p) for p in (yaml.safe_load(up.read_text(encoding="utf-8")) or [])]
        except yaml.YAMLError:
            pass
    for p in parts:
        p["lcsc"] = str(p.get("lcsc") or "")
    return parts


def get_part(part_id: str) -> dict | None:
    for p in all_parts():
        if p["id"].lower() == part_id.lower():
            return p
    return None


def _fold(s: str) -> str:
    """Minuscules sans accents, virgule décimale -> point (« 5,08 » == « 5.08 »)."""
    s = unicodedata.normalize("NFKD", str(s).lower())
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    return re.sub(r"(\d),(\d)", r"\1.\2", s)


SYNONYMS = {"bornier": "bornier terminal screw", "vis": "screw bornier", "resistance": "resistance r",
            "condensateur": "condensateur capacitor", "regulateur": "regulateur ldo regulator",
            "quartz": "quartz crystal", "bouton": "bouton switch interrupteur", "led": "led"}


def search(query: str = "", category: str = "", basic_only: bool = False, limit: int = 50) -> list[dict]:
    """Recherche tolérante : chaque mot trouvé ajoute des points, résultats triés par pertinence."""
    words = [w for w in re.split(r"[\s/]+", _fold(query)) if w]
    scored = []
    for p in all_parts():
        if category and p.get("category") != category:
            continue
        if basic_only and not p.get("basic"):
            continue
        hay = _fold(" ".join(str(p.get(k, "")) for k in ("id", "value", "description", "category", "symbol",
                                                         "footprint", "lcsc")))
        if not words:
            scored.append((0, p))
            continue
        score = 0
        for w in words:
            alts = SYNONYMS.get(w, w).split()
            if any(a in hay for a in alts):
                score += 2
            elif len(w) > 3 and w.rstrip("s") in hay:
                score += 1
        if score:
            scored.append((score, p))
    scored.sort(key=lambda sp: -sp[0])
    return [p for _, p in scored[:limit]]


def categories() -> list[str]:
    seen = []
    for p in all_parts():
        if p.get("category") not in seen:
            seen.append(p.get("category"))
    return seen


def add_user_part(part: dict) -> dict:
    required = ("id", "symbol", "value")
    for k in required:
        if not part.get(k):
            raise ValueError(f"Champ obligatoire manquant : {k}")
    up = user_library_path()
    up.parent.mkdir(parents=True, exist_ok=True)
    existing = []
    if up.exists():
        existing = yaml.safe_load(up.read_text(encoding="utf-8")) or []
    existing = [p for p in existing if p.get("id") != part["id"]]
    clean = {k: part.get(k, "") for k in ("id", "category", "value", "symbol", "footprint", "lcsc", "basic", "description")}
    clean["basic"] = bool(clean["basic"])
    existing.append(clean)
    up.write_text(yaml.safe_dump(existing, allow_unicode=True, sort_keys=False), encoding="utf-8")
    return clean


def lcsc_search(query: str, limit: int = 10) -> list[dict]:
    """Recherche dans le catalogue JLCPCB via le service public jlcsearch (tscircuit)."""
    url = "https://jlcsearch.tscircuit.com/api/search?" + urllib.parse.urlencode({"q": query, "limit": limit})
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=20) as r:
        data = json.load(r)
    out = []
    for c in data.get("components", []):
        out.append({
            "lcsc": f"C{c['lcsc']}",
            "mfr": c.get("mfr", ""),
            "package": c.get("package", ""),
            "basic": bool(c.get("is_basic")),
            "stock": c.get("stock"),
            "price_usd": c.get("price"),
            "description": c.get("description", ""),
        })
    return out
