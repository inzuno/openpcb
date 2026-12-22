"""Envoi à JLCPCB : mode « manuel » (ZIP + page de devis) ou mode « api » (API officielle JLCPCB).

L'API de commande JLCPCB (envoi des Gerber, devis, commande, suivi) n'est ouverte qu'aux comptes
acceptés sur https://api.jlcpcb.com ; la documentation (URL, signature des requêtes) n'est fournie
qu'après validation. Le client ci-dessous centralise donc l'authentification dans `_signed_request`,
à compléter avec la documentation reçue. En attendant, le mode « api » se replie sur le mode manuel.
"""
from __future__ import annotations

import os
import subprocess
import sys
import webbrowser
from pathlib import Path

from . import fab
from .kicad import KiCad
from .kicadlib import KiCadLibs
from .model import Project

QUOTE_URL = "https://cart.jlcpcb.com/quote"


class JlcApiError(RuntimeError):
    pass


class JlcApiClient:
    def __init__(self, api_cfg: dict):
        self.base_url = api_cfg.get("base_url", "").rstrip("/")
        self.app_id = api_cfg.get("app_id", "")
        self.access_key = api_cfg.get("access_key", "")
        self.secret_key = api_cfg.get("secret_key", "")

    @property
    def configured(self) -> bool:
        return bool(self.base_url and self.app_id and self.access_key and self.secret_key)

    def _signed_request(self, method: str, path: str, **kwargs):
        """Point unique d'authentification : à implémenter selon la documentation transmise par JLCPCB
        (en-têtes, signature HMAC éventuelle). Volontairement non deviné ici."""
        raise JlcApiError(
            "Intégration API JLCPCB à finaliser : renseignez la signature des requêtes d'après la "
            "documentation reçue de JLCPCB (openpcb/jlcpcb.py, méthode _signed_request).")

    def upload_gerber(self, zip_path: Path) -> str:
        return self._signed_request("POST", "/gerber/upload", files={"file": zip_path})

    def quote(self, file_id: str, options: dict) -> dict:
        return self._signed_request("POST", "/pcb/quote", json={"fileId": file_id, **options})

    def create_order(self, file_id: str, options: dict) -> dict:
        return self._signed_request("POST", "/pcb/order", json={"fileId": file_id, **options})


def _reveal(folder: Path):
    try:
        if sys.platform == "win32":
            os.startfile(str(folder))  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(folder)])
        else:
            subprocess.Popen(["xdg-open", str(folder)])
    except OSError:
        pass


def order(project: Project, cfg: dict, k: KiCad, libs: KiCadLibs, quantity: int | None = None,
          assembly: bool = False, open_browser: bool = True) -> dict:
    check = fab.check_jlcpcb(project, k, libs)
    if not check["ok"]:
        return {"ok": False, "message": "La carte n'est pas prête pour la fabrication", "issues": check["issues"]}
    files = fab.export_fabrication(project, k, libs)
    jcfg = cfg.get("jlcpcb", {})
    options = dict(jcfg.get("options", {}))
    options["layers"] = project.board.layers
    options["thickness_mm"] = project.board.thickness
    options["size_mm"] = [project.board.width, project.board.height]
    if quantity:
        options["quantity"] = quantity
    steps = [
        f"1. Sur la page JLCPCB, cliquez « Add gerber file » et choisissez {Path(files['gerber_zip']).name}",
        f"2. Vérifiez : {options['layers']} couches, {options['thickness_mm']} mm, quantité {options.get('quantity', 5)}, "
        f"couleur {options.get('color', 'green')}",
    ]
    if assembly:
        steps += ["3. Activez « PCB Assembly », puis envoyez la BOM et le CPL du dossier fab",
                  "4. Contrôlez la rotation de chaque composant dans l'aperçu JLCPCB avant de valider"]
    if jcfg.get("mode") == "api":
        client = JlcApiClient(jcfg.get("api", {}))
        if not client.configured:
            note = "Mode API choisi mais identifiants JLCPCB absents (Paramètres) : passage en mode manuel."
        else:
            try:
                file_id = client.upload_gerber(Path(files["gerber_zip"]))
                quote = client.quote(file_id, options)
                return {"ok": True, "mode": "api", "quote": quote, "files": files,
                        "message": "Devis obtenu par l'API JLCPCB. Validez la commande dans votre compte JLCPCB."}
            except JlcApiError as e:
                note = f"{e} Passage en mode manuel."
    else:
        note = ""
    if open_browser:
        webbrowser.open(QUOTE_URL)
        _reveal(Path(files["folder"]))
    return {"ok": True, "mode": "manuel", "url": QUOTE_URL, "files": files, "options": options,
            "steps": steps, "note": note, "notes": check["notes"]}
