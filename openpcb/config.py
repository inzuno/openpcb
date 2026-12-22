"""Configuration OpenPCB (fichier JSON dans le dossier utilisateur).

Windows : %APPDATA%\\OpenPCB\\config.json
Linux   : ~/.config/openpcb/config.json
Les variables d'environnement OPENPCB_* et ANTHROPIC_API_KEY sont prises en compte.
"""
from __future__ import annotations

import copy
import json
import os
import sys
from pathlib import Path

DEFAULTS: dict = {
    "ai": {
        # "claude" (API Anthropic), "local" (serveur compatible OpenAI : Ollama, LM Studio, llama.cpp...)
        # ou "openwebui" (votre Open WebUI accessible par Internet : URL + clé API)
        "provider": "claude",
        # en mode "local", basculer sur Open WebUI si le serveur local ne répond pas (hors de chez soi)
        "fallback_openwebui": False,
        "claude": {
            "api_key": "",
            "model": "claude-opus-5-5",
            "effort": "medium",
        },
        "local": {
            "base_url": "http://localhost:11434/v1",
            "api_key": "ollama",
            "model": "qwen3:latest",
        },
        "openwebui": {
            "base_url": "",
            "api_key": "",
            "model": "",
        },
    },
    "jlcpcb": {
        # "manuel" : ZIP + ouverture de la page de devis JLCPCB
        # "api"    : API officielle JLCPCB (accès sur demande sur api.jlcpcb.com)
        "mode": "manuel",
        "api": {
            "base_url": "https://open.jlcpcb.com",
            "app_id": "",
            "access_key": "",
            "secret_key": "",
        },
        "options": {
            "layers": 2,
            "thickness_mm": 1.6,
            "color": "green",
            "surface_finish": "HASL(with lead)",
            "quantity": 5,
        },
    },
    "kicad": {
        # vides = détection automatique
        "install_dir": "",
        "cli": "",
        "python": "",
        "symbol_dir": "",
        "footprint_dir": "",
    },
    "freerouting": {
        "jar": "",
        "java": "java",
        "passes": 20,
    },
    "projects_dir": "",
}


def config_dir() -> Path:
    if os.environ.get("OPENPCB_HOME"):
        return Path(os.environ["OPENPCB_HOME"])
    if sys.platform == "win32":
        return Path(os.environ.get("APPDATA", Path.home())) / "OpenPCB"
    return Path.home() / ".config" / "openpcb"


def config_path() -> Path:
    return config_dir() / "config.json"


def _merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in over.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


def load() -> dict:
    cfg = copy.deepcopy(DEFAULTS)
    p = config_path()
    if p.exists():
        try:
            cfg = _merge(cfg, json.loads(p.read_text(encoding="utf-8")))
        except (OSError, json.JSONDecodeError):
            pass
    if not cfg["ai"]["claude"]["api_key"] and os.environ.get("ANTHROPIC_API_KEY"):
        cfg["ai"]["claude"]["api_key"] = os.environ["ANTHROPIC_API_KEY"]
    if os.environ.get("OPENPCB_AI_PROVIDER"):
        cfg["ai"]["provider"] = os.environ["OPENPCB_AI_PROVIDER"]
    if not cfg["projects_dir"]:
        cfg["projects_dir"] = str(Path.home() / "Documents" / "OpenPCB")
    return cfg


def save(cfg: dict) -> None:
    p = config_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")


SECRET_KEYS = {"api_key", "access_key", "secret_key"}


def redacted(cfg: dict) -> dict:
    """Copie de la config sans les secrets (pour l'interface)."""
    def walk(d):
        out = {}
        for k, v in d.items():
            if isinstance(v, dict):
                out[k] = walk(v)
            elif k in SECRET_KEYS and v and v != "ollama":
                out[k] = "••••" + str(v)[-4:]
            else:
                out[k] = v
        return out
    return walk(cfg)


def update_from_ui(cfg: dict, incoming: dict) -> dict:
    """Fusionne la config reçue de l'interface ; un secret masqué n'écrase pas l'ancien."""
    def walk(cur, inc):
        for k, v in inc.items():
            if isinstance(v, dict) and isinstance(cur.get(k), dict):
                walk(cur[k], v)
            elif k in SECRET_KEYS and isinstance(v, str) and v.startswith("••••"):
                continue
            elif k in cur or k in DEFAULTS:
                cur[k] = v
    new = copy.deepcopy(cfg)
    walk(new, incoming)
    return new
