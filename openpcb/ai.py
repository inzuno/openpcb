"""Assistant IA intégré : Claude (API Anthropic) ou modèle local compatible OpenAI (Ollama, LM Studio...)."""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Callable

from . import tools

SYSTEM_PROMPT = """Tu es l'assistant de conception électronique d'OpenPCB. Tu conçois des circuits imprimés
avec KiCad à travers les outils OpenPCB, jusqu'aux fichiers de fabrication JLCPCB. Réponds en français, de façon concise.

Méthode :
1. Clarifie le besoin si nécessaire (alimentation, tensions, courant, connecteurs, taille de carte), puis propose
   une architecture courte avant de construire.
2. Choisis les composants avec search_parts (bibliothèque vérifiée, préfère les « Basic parts » JLCPCB). Hors
   bibliothèque : search_kicad_symbols / search_kicad_footprints, et lcsc_search pour le code LCSC.
   N'invente jamais de code LCSC ni de nom de symbole ou d'empreinte. Quand tu associes toi-même un code LCSC
   à une empreinte KiCad, vérifie qu'ils décrivent le même boîtier (pas, nombre de broches, dimensions) ;
   sinon laisse lcsc vide et signale-le. La recherche d'empreintes combine les mots (ex. « TerminalBlock 5.08 1x02 »).
3. Avant de câbler un circuit intégré, lis ses broches avec symbol_pins. Respecte les règles de l'art :
   condensateur de découplage 100 nF par broche d'alimentation, condensateurs d'entrée/sortie des régulateurs,
   résistances 5,1 kΩ sur CC1/CC2 d'un USB-C en mode « device », pull-up sur EN/RESET, résistance série des LED.
4. Relie les broches avec connect (nets nommés clairement : GND, +3V3, +5V, VBUS, SDA, SCL...).
5. Dimensionne la carte (set_board), puis generate_kicad, run_erc et corrige jusqu'à zéro erreur.
6. auto_place (ou place_component pour les contraintes de l'utilisateur), autoroute, puis run_drc et corrige.
7. check_jlcpcb, puis export_fabrication. Présente le résultat (taille, nombre de composants, coût probable
   des pièces Extended, points à vérifier).
8. order_jlcpcb seulement après un accord explicite de l'utilisateur dans la conversation (confirm=true).

Coordonnées carte en mm, origine en haut à gauche, Y vers le bas. Si un outil renvoie une erreur, lis-la et corrige
ta démarche plutôt que de répéter le même appel. Ne prétends jamais qu'une étape a réussi sans le résultat de l'outil.
"""


@dataclass
class Event:
    kind: str          # text / tool_call / tool_result / error
    text: str = ""
    name: str = ""
    data: dict = field(default_factory=dict)

    def as_dict(self):
        return {"kind": self.kind, "text": self.text, "name": self.name, "data": self.data}


def _context(project: str | None) -> str:
    if not project:
        return ""
    return f"\n\nProjet actif dans l'interface : « {project} » (utilise ce nom pour le paramètre project)."


class Conversation:
    """Historique d'une conversation (un par projet dans l'interface)."""

    def __init__(self, project: str | None = None):
        self.project = project
        self.claude_messages: list = []
        self.openai_messages: list = []


MAX_STEPS = 60


def run(conv: Conversation, user_text: str, cfg: dict, on_event: Callable[[Event], None] | None = None) -> list[Event]:
    events: list[Event] = []

    def emit(e: Event):
        events.append(e)
        if on_event:
            on_event(e)

    provider = cfg["ai"].get("provider", "claude")
    try:
        if provider == "local":
            _run_local(conv, user_text, cfg["ai"]["local"], emit)
        else:
            _run_claude(conv, user_text, cfg["ai"]["claude"], emit)
    except Exception as e:  # noqa: BLE001
        emit(Event("error", text=f"{type(e).__name__}: {e}"))
    return events


# --------------------------------------------------------------------------- Claude (API Anthropic)
def _run_claude(conv: Conversation, user_text: str, c: dict, emit):
    import anthropic

    if not c.get("api_key"):
        raise RuntimeError("Clé API Anthropic absente : Paramètres > IA > Claude (ou variable ANTHROPIC_API_KEY)")
    client = anthropic.Anthropic(api_key=c["api_key"])
    tool_defs = tools.tool_schemas()
    system = [{"type": "text", "text": SYSTEM_PROMPT + _context(conv.project), "cache_control": {"type": "ephemeral"}}]
    conv.claude_messages.append({"role": "user", "content": user_text})
    use_fallbacks = True
    for _ in range(MAX_STEPS):
        kwargs = dict(model=c.get("model") or "claude-opus-5-5", max_tokens=16000, system=system,
                      tools=tool_defs, messages=conv.claude_messages,
                      output_config={"effort": c.get("effort") or "medium"})
        try:
            if use_fallbacks:
                resp = client.beta.messages.create(betas=["server-side-fallback-2026-07-01"], fallbacks="default", **kwargs)
            else:
                resp = client.beta.messages.create(**kwargs)
        except anthropic.BadRequestError as e:
            if use_fallbacks and "fallback" in str(e).lower():
                use_fallbacks = False
                continue
            raise
        conv.claude_messages.append({"role": "assistant", "content": [b.model_dump(exclude_none=True) for b in resp.content]})
        for b in resp.content:
            if b.type == "text" and b.text.strip():
                emit(Event("text", text=b.text))
        if resp.stop_reason == "refusal":
            emit(Event("error", text="Le modèle a refusé de répondre à cette demande."))
            return
        if resp.stop_reason == "pause_turn":
            continue
        uses = [b for b in resp.content if b.type == "tool_use"]
        if not uses:
            if resp.stop_reason == "max_tokens":
                emit(Event("error", text="Réponse tronquée (limite de longueur atteinte)."))
            return
        results = []
        for u in uses:
            emit(Event("tool_call", name=u.name, data=u.input if isinstance(u.input, dict) else {}))
            out = tools.call(u.name, u.input if isinstance(u.input, dict) else {})
            is_err = out.startswith('{"error"')
            emit(Event("tool_result", name=u.name, text=out[:4000], data={"error": is_err}))
            results.append({"type": "tool_result", "tool_use_id": u.id, "content": out[:60000], "is_error": is_err})
        conv.claude_messages.append({"role": "user", "content": results})
    emit(Event("error", text=f"Arrêt après {MAX_STEPS} étapes : relancez pour continuer."))


# --------------------------------------------------------------------------- modèle local (API compatible OpenAI)
def _run_local(conv: Conversation, user_text: str, c: dict, emit):
    from openai import OpenAI

    client = OpenAI(base_url=c.get("base_url") or "http://localhost:11434/v1", api_key=c.get("api_key") or "local")
    tool_defs = [{"type": "function", "function": {"name": t["name"], "description": t["description"],
                                                   "parameters": t["input_schema"]}} for t in tools.tool_schemas()]
    if not conv.openai_messages:
        conv.openai_messages.append({"role": "system", "content": SYSTEM_PROMPT + _context(conv.project)})
    conv.openai_messages.append({"role": "user", "content": user_text})
    for _ in range(MAX_STEPS):
        resp = client.chat.completions.create(model=c.get("model") or "qwen3:latest", messages=conv.openai_messages,
                                              tools=tool_defs, tool_choice="auto")
        msg = resp.choices[0].message
        entry = {"role": "assistant", "content": msg.content or ""}
        if msg.tool_calls:
            entry["tool_calls"] = [{"id": tc.id, "type": "function",
                                    "function": {"name": tc.function.name, "arguments": tc.function.arguments}}
                                   for tc in msg.tool_calls]
        conv.openai_messages.append(entry)
        if msg.content and msg.content.strip():
            emit(Event("text", text=msg.content))
        if not msg.tool_calls:
            return
        for tc in msg.tool_calls:
            try:
                args = json.loads(tc.function.arguments or "{}")
            except json.JSONDecodeError:
                args = None
            if not isinstance(args, dict):
                out = json.dumps({"error": "Arguments JSON invalides, renvoie un objet JSON valide."})
            else:
                emit(Event("tool_call", name=tc.function.name, data=args))
                out = tools.call(tc.function.name, args)
            emit(Event("tool_result", name=tc.function.name, text=out[:4000], data={"error": out.startswith('{"error"')}))
            conv.openai_messages.append({"role": "tool", "tool_call_id": tc.id, "content": out[:30000]})
    emit(Event("error", text=f"Arrêt après {MAX_STEPS} étapes : relancez pour continuer."))


def test_connection(cfg: dict) -> dict:
    """Vérifie rapidement la configuration IA active."""
    provider = cfg["ai"].get("provider", "claude")
    try:
        if provider == "local":
            from openai import OpenAI
            c = cfg["ai"]["local"]
            client = OpenAI(base_url=c["base_url"], api_key=c.get("api_key") or "local")
            models = [m.id for m in client.models.list().data]
            return {"ok": True, "provider": "local", "models": models[:30],
                    "model_found": c.get("model") in models}
        import anthropic
        c = cfg["ai"]["claude"]
        client = anthropic.Anthropic(api_key=c["api_key"])
        m = client.models.retrieve(c.get("model") or "claude-opus-5-5")
        return {"ok": True, "provider": "claude", "model": m.id}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "provider": provider, "error": f"{type(e).__name__}: {e}"}
