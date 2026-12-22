"""Lecture / écriture des S-expressions KiCad (.kicad_sym, .kicad_mod, .kicad_sch, .kicad_pcb).

Représentation : une liste Python dont le premier élément est un Sym (le mot-clé),
les chaînes entre guillemets sont des str, les nombres restent des Sym (texte brut)
pour conserver exactement leur écriture d'origine.
"""
from __future__ import annotations

import re


class Sym(str):
    """Atome non quoté (mot-clé, nombre, yes/no...)."""

    __slots__ = ()


_TOKEN = re.compile(r'\s*(?:(\()|(\))|"((?:[^"\\]|\\.)*)"|([^\s()"]+))', re.S)


def parse(text: str) -> list:
    stack: list[list] = [[]]
    pos = 0
    n = len(text)
    while pos < n:
        m = _TOKEN.match(text, pos)
        if not m:
            if text[pos:].strip() == "":
                break
            raise ValueError(f"S-expression invalide à la position {pos}")
        pos = m.end()
        if m.group(1):
            stack.append([])
        elif m.group(2):
            node = stack.pop()
            stack[-1].append(node)
        elif m.group(3) is not None:
            stack[-1].append(_unescape(m.group(3)))
        elif m.group(4) is not None:
            stack[-1].append(Sym(m.group(4)))
    if len(stack) != 1 or not stack[0]:
        raise ValueError("S-expression incomplète")
    return stack[0][0]


def _unescape(s: str) -> str:
    return s.replace('\\"', '"').replace("\\n", "\n").replace("\\\\", "\\")


def _escape(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'


def fmt_num(v: float) -> Sym:
    s = f"{v:.6f}".rstrip("0").rstrip(".")
    if s in ("-0", ""):
        s = "0"
    return Sym(s)


def atom(v) -> str:
    if isinstance(v, Sym):
        return str(v)
    if isinstance(v, bool):
        return "yes" if v else "no"
    if isinstance(v, (int, float)):
        return str(fmt_num(float(v)))
    if isinstance(v, str):
        return _escape(v)
    raise TypeError(f"Atome non supporté : {v!r}")


def dumps(node, indent: int = 0) -> str:
    """Sérialise avec un retour à la ligne par sous-liste (style KiCad)."""
    if not isinstance(node, list):
        return atom(node)
    pad = "\t" * indent
    parts = []
    simple = True
    for child in node:
        if isinstance(child, list):
            simple = False
            break
    if simple:
        return pad + "(" + " ".join(atom(c) for c in node) + ")"
    out = pad + "("
    first = True
    for child in node:
        if isinstance(child, list):
            parts.append("\n" + dumps(child, indent + 1))
        else:
            parts.append(("" if first else " ") + atom(child))
        first = False
    out += "".join(parts) + "\n" + pad + ")"
    return out


# --- utilitaires de navigation -------------------------------------------------

def head(node) -> str | None:
    return str(node[0]) if isinstance(node, list) and node else None


def find(node: list, key: str):
    for c in node[1:]:
        if head(c) == key:
            return c
    return None


def find_all(node: list, key: str):
    return [c for c in node[1:] if head(c) == key]


def remove_all(node: list, key: str) -> None:
    node[:] = [node[0]] + [c for c in node[1:] if head(c) != key]


def S(*items) -> list:
    """Construit un nœud : S("at", 1.0, 2.0) -> (at 1 2)."""
    out = [Sym(items[0])]
    for it in items[1:]:
        if isinstance(it, (int, float)) and not isinstance(it, bool):
            out.append(fmt_num(float(it)))
        elif isinstance(it, bool):
            out.append(Sym("yes" if it else "no"))
        else:
            out.append(it)
    return out


def num(v) -> float:
    return float(v)
