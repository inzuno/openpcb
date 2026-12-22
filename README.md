# OpenPCB

**Concevez un circuit imprimé en le décrivant à une IA, vérifiez-le avec KiCad, envoyez-le à JLCPCB.**

OpenPCB est un logiciel Windows (libre, MIT) qui ajoute une couche « IA + fabrication » au-dessus de
[KiCad](https://www.kicad.org) :

- **Assistant intégré** : vous décrivez la carte (« ESP32 alimenté en USB-C avec un capteur I2C »),
  l'IA choisit les composants, câble le schéma, place, route et vérifie.
- **Trois moteurs d'IA au choix**, dans les Paramètres :
  - **Claude** (API Anthropic, clé personnelle) ;
  - **modèle local** compatible OpenAI : Ollama, LM Studio, llama.cpp… (aucune donnée ne sort du réseau) ;
  - **votre Open WebUI à distance** (URL + clé API), pratique hors de chez soi. Une case permet de
    basculer automatiquement sur Open WebUI quand le serveur local ne répond pas.
- **Serveur MCP** : les 28 outils d'OpenPCB sont utilisables depuis Claude Desktop, Claude Code ou tout
  client MCP.
- **Vrais fichiers KiCad** (`.kicad_sch`, `.kicad_pcb`, `.kicad_pro`) que vous pouvez retoucher dans KiCad.
- **Contrôles réels** : ERC et DRC de KiCad, règles de fabrication JLCPCB, cohérence schéma/PCB.
- **Routage automatique** avec [Freerouting](https://github.com/freerouting/freerouting), téléchargé
  automatiquement au premier usage.
- **Fichiers de fabrication JLCPCB** : ZIP Gerber + perçages, BOM et CPL (assemblage).
- **Commande JLCPCB**, deux modes au choix dans les Paramètres :
  - **manuel** : les fichiers sont prêts et la page de devis s'ouvre ;
  - **API** : utilise l'API officielle JLCPCB (voir plus bas).
- **Bibliothèque de 58 composants standards** dont les codes LCSC ont été vérifiés dans le catalogue JLCPCB
  (« Basic » ou « Extended »), plus une recherche en ligne dans le catalogue LCSC :
  - passifs ;
  - LED, diodes et transistors ;
  - régulateurs ;
  - microcontrôleurs : ESP32, RP2040, STM32, ATmega ;
  - circuits d'interface : CH340C, flash SPI, NE555, LM358 ;
  - quartz, USB-C, JST, borniers, boutons, relais.

## Installation (Windows)

1. Installez **KiCad 9 ou 10** : <https://www.kicad.org/download/windows/>.
2. Téléchargez `OpenPCB-x.y.z-setup.exe` depuis les
   [Releases](https://github.com/inzuno/openpcb/releases) et installez-le. Une version portable
   (`.zip`) est aussi disponible.
3. Lancez OpenPCB, ouvrez **Paramètres** et choisissez l'IA :
   - **Claude** : collez votre clé API (<https://console.anthropic.com>). Le modèle par défaut est
     `claude-opus-5-5`.
   - **Local** : indiquez l'URL du serveur (ex. `http://localhost:11434/v1` pour Ollama) et le nom du modèle.
     Prenez un modèle qui sait appeler des outils (Qwen 3/4, Mistral Small…).
   - **Open WebUI** :
     1. indiquez l'adresse publique de votre Open WebUI (ex. `https://mon-domaine.fr`, OpenPCB ajoute
        `/api` tout seul) ;
     2. collez la clé API créée dans Open WebUI › Réglages › Compte › Clés API. Les clés API doivent être
        autorisées par l'administrateur ;
     3. indiquez le nom du modèle tel qu'Open WebUI l'affiche ;
     4. en mode Local, cochez « Si injoignable, passer par Open WebUI » pour basculer automatiquement à
        l'extérieur.
4. Cliquez **Tester la connexion**.

Les projets sont enregistrés dans `Documents\OpenPCB\<projet>`, la configuration dans
`%APPDATA%\OpenPCB\config.json`.

## Utilisation

1. **+ Nouveau projet** : donnez un nom et une taille de carte.
2. Onglet **Assistant** : décrivez votre carte. L'IA travaille dans cet ordre, en vous montrant chaque appel
   d'outil :
   1. choix des composants ;
   2. câblage ;
   3. ERC ;
   4. placement ;
   5. routage ;
   6. DRC ;
   7. contrôle JLCPCB ;
   8. export.
3. Onglet **Carte** : aperçu et actions manuelles (générer, placer, router, ERC, DRC, ouvrir dans KiCad).
4. Onglet **Fabrication** :
   1. vérifiez ;
   2. exportez ;
   3. **Envoyer à JLCPCB**. L'IA ne commande jamais sans votre accord explicite.

### Utiliser OpenPCB depuis Claude Desktop / Claude Code (MCP)

Dans `claude_desktop_config.json` :

```json
{
  "mcpServers": {
    "openpcb": { "command": "C:\\Program Files\\OpenPCB\\openpcb-mcp.exe" }
  }
}
```

Claude Code : `claude mcp add openpcb -- "C:\Program Files\OpenPCB\openpcb-mcp.exe"`

Principaux outils :

| Domaine | Outils |
|---|---|
| Projets | `create_project`, `project_summary`, `set_board` |
| Composants | `search_parts`, `lcsc_search`, `symbol_pins`, `add_component` |
| Câblage | `connect`, `set_net_class` |
| Placement | `place_component`, `auto_place` |
| Génération | `generate_kicad` |
| Contrôles | `run_erc`, `run_drc`, `check_jlcpcb` |
| Routage | `autoroute` |
| Fabrication | `export_fabrication`, `order_jlcpcb` |
| Divers | `preview_board`, `open_in_kicad`… |

### Commande JLCPCB : mode manuel ou API

- **Manuel** (par défaut) :
  1. OpenPCB vérifie la carte et produit `fab\<projet>_gerber_jlcpcb.zip`, la BOM et le CPL ;
  2. il ouvre <https://cart.jlcpcb.com/quote> et le dossier des fichiers ;
  3. vous déposez le ZIP. Pour l'assemblage, ajoutez la BOM et le CPL et contrôlez les rotations dans
     l'aperçu JLCPCB.
- **API** : l'API de commande JLCPCB (dépôt des Gerber, devis, commande, suivi) n'est accessible qu'après
  acceptation d'un dossier sur <https://api.jlcpcb.com>, et sa documentation n'est fournie qu'à ce moment-là.
  OpenPCB contient le client (`openpcb/jlcpcb.py`) et les champs de configuration. L'authentification des
  requêtes reste à compléter avec cette documentation, dans la méthode `_signed_request`. En attendant,
  le mode API se replie automatiquement sur le mode manuel.

## Exécution depuis les sources (Windows, Linux, macOS)

```bash
git clone https://github.com/inzuno/openpcb && cd openpcb
python -m venv .venv && .venv/bin/pip install -e ".[dev]"   # Windows : .venv\Scripts\pip
python -m openpcb            # interface (fenêtre native si pywebview est installé, sinon navigateur)
python -m openpcb mcp        # serveur MCP stdio
python -m openpcb doctor     # diagnostic KiCad / Freerouting / IA
python -m openpcb example    # projet d'exemple ESP32 USB-C
```

Tests : `pytest`. Pour inclure la chaîne complète avec KiCad, ajoutez `OPENPCB_KICAD_TESTS=1`. Pour le
routage Freerouting, ajoutez aussi `OPENPCB_ROUTE_TESTS=1`. La CI GitHub exécute toute la chaîne dans
l'image officielle `kicad/kicad:10.0` :

1. génération ;
2. ERC ;
3. DRC ;
4. routage ;
5. DRC sans erreur ;
6. export Gerber.

## Comment ça marche

```
IA (Claude ou local) ─┐
Client MCP ───────────┼─> outils OpenPCB ─> modèle de projet (openpcb.json)
Interface ────────────┘          │
                                 ├─> .kicad_sch : symboles officiels KiCad, connexions par étiquettes,
                                 │                « no connect », PWR_FLAG (ERC propre)
                                 ├─> .kicad_pcb : empreintes officielles, nets, contour, plans de masse,
                                 │                zone sans cuivre sous les antennes
                                 ├─> .kicad_pro : règles de conception JLCPCB, classes de nets
                                 ├─> kicad-cli  : ERC, DRC, remplissage des zones, Gerber, perçages, SVG
                                 ├─> pcbnew + Freerouting : export DSN -> routage -> import SES
                                 └─> BOM / CPL JLCPCB, commande
```

Placement automatique :

- les modules radio vont au bord, antenne vers l'extérieur ;
- les connecteurs vont au bord ;
- les gros circuits sont placés près du centre ;
- les petits composants vont au plus près de ce à quoi ils sont reliés, par exemple le découplage près de
  son circuit.

C'est une base raisonnable. Sur une carte dense, placez les pièces critiques vous-même avec
`place_component` et `locked`, ou retouchez dans KiCad.

## Limites actuelles (v0.1)

- **Composants** : uniquement sur la face avant.
- **Schéma** : une seule feuille, connexions par étiquettes. Il est lisible mais n'est pas un schéma
  « dessiné ».
- **Placement et routage** : automatiques corrects sur des cartes simples à moyennes (1 à 2 couches,
  quelques dizaines de composants). Pour le RF, l'USB haute vitesse ou la puissance, une relecture humaine
  reste nécessaire.
- **Rotations CPL** : elles suivent une table indicative et doivent être vérifiées dans l'aperçu JLCPCB.
- **Eagle** : pas d'export. Autodesk a arrêté Eagle, et KiCad importe les projets Eagle si besoin.

## Projets similaires

| Projet | Différence |
|---|---|
| [KiCad](https://www.kicad.org) | Le moteur utilisé par OpenPCB |
| [KiCAD-MCP-Server](https://github.com/mixelpixx/KiCAD-MCP-Server), kicad-mcp-pro | Serveurs MCP pour KiCad, sans application ni chaîne JLCPCB intégrée |
| [atopile](https://atopile.io), [tscircuit](https://tscircuit.com) | Le circuit s'écrit en code et se compile vers KiCad |
| Flux.ai, EasyEDA Pro | Commerciaux, propriétaires |

## Licence

Code OpenPCB : MIT.

Les bibliothèques KiCad (symboles et empreintes) ne sont pas redistribuées : OpenPCB utilise celles de votre
installation KiCad (CC-BY-SA 4.0 avec exception d'utilisation dans vos conceptions).

Freerouting est sous GPL-3.0 et téléchargé séparément.
