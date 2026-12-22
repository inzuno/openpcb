"""Script exécuté par le Python de KiCad (module pcbnew disponible).

Usage :
    python pcbnew_helper.py export_dsn <carte.kicad_pcb> <sortie.dsn>
    python pcbnew_helper.py import_ses <carte.kicad_pcb> <session.ses>
    python pcbnew_helper.py fill_zones <carte.kicad_pcb>
    python pcbnew_helper.py stats <carte.kicad_pcb>
"""
import json
import sys

import pcbnew


def fill(board):
    filler = pcbnew.ZONE_FILLER(board)
    filler.Fill(board.Zones())


def main():
    action, path = sys.argv[1], sys.argv[2]
    board = pcbnew.LoadBoard(path)
    if action == "export_dsn":
        ok = pcbnew.ExportSpecctraDSN(board, sys.argv[3])
        print(json.dumps({"ok": bool(ok)}))
    elif action == "import_ses":
        ok = pcbnew.ImportSpecctraSES(board, sys.argv[3])
        if ok:
            fill(board)
            board.Save(path)
        print(json.dumps({"ok": bool(ok)}))
    elif action == "fill_zones":
        fill(board)
        board.Save(path)
        print(json.dumps({"ok": True}))
    elif action == "stats":
        board.BuildConnectivity()
        conn = board.GetConnectivity()
        print(json.dumps({
            "ok": True,
            "tracks": len([t for t in board.GetTracks() if t.GetClass() == "PCB_TRACK"]),
            "vias": len([t for t in board.GetTracks() if t.GetClass() == "PCB_VIA"]),
            "unrouted": conn.GetUnconnectedCount(False),
        }))
    else:
        print(json.dumps({"ok": False, "error": f"action inconnue {action}"}))
        sys.exit(2)


if __name__ == "__main__":
    main()
