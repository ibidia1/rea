"""Le journal des erreurs du logiciel, lisible dans Administration → Journal.

Une erreur du serveur ne laissait de trace que dans la fenêtre du PC
serveur — fermée, elle était perdue, et personne ne pouvait dire ce qui
s'était passé à 3 h du matin (VERIFICATION.md, critique du fonctionnement
n° 7). Chaque erreur est maintenant écrite, une ligne JSON par erreur, dans
`journaux/erreurs.log` à côté des données ; le fichier tourne à 512 Ko, trois
générations gardées.

Le message et la pile d'appel peuvent contenir une valeur saisie : le
fichier reste sur le PC serveur, comme la base, et n'est montré qu'à
l'administrateur.
"""

from __future__ import annotations

import json
import threading
import traceback
from datetime import datetime
from pathlib import Path

from .. import config

TAILLE_MAX = 512 * 1024
GENERATIONS = 3
_VERROU = threading.Lock()


def fichier() -> Path:
    return config.RACINE / "journaux" / "erreurs.log"


def _tourner(chemin: Path) -> None:
    if not chemin.exists() or chemin.stat().st_size < TAILLE_MAX:
        return
    for rang in range(GENERATIONS - 1, 0, -1):
        ancien = chemin.with_name(f"{chemin.name}.{rang}")
        if ancien.exists():
            ancien.replace(chemin.with_name(f"{chemin.name}.{rang + 1}"))
    chemin.replace(chemin.with_name(f"{chemin.name}.1"))
    chemin.with_name(f"{chemin.name}.{GENERATIONS + 1}").unlink(missing_ok=True)


def consigner(exc: BaseException, *, chemin: str, methode: str, compte: str | None) -> dict:
    """Écrit l'erreur ; rend la ligne écrite (son heure sert de référence à
    l'écran d'erreur). Ne lève jamais : un journal qui casse ne doit pas
    remplacer l'erreur qu'il note."""
    ligne = {
        "le": datetime.now().isoformat(timespec="seconds"),
        "methode": methode, "chemin": chemin, "compte": compte or "",
        "type": type(exc).__name__, "message": str(exc)[:500],
        "pile": "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))[-4000:],
    }
    try:
        with _VERROU:
            cible = fichier()
            cible.parent.mkdir(parents=True, exist_ok=True)
            _tourner(cible)
            with cible.open("a", encoding="utf-8") as sortie:
                sortie.write(json.dumps(ligne, ensure_ascii=False) + "\n")
    except OSError:
        pass
    return ligne


def dernieres(n: int = 30) -> list[dict]:
    """Les n dernières erreurs, la plus récente d'abord."""
    lignes: list[dict] = []
    base = fichier()
    for rang in range(0, GENERATIONS + 1):
        chemin = base if rang == 0 else base.with_name(f"{base.name}.{rang}")
        if not chemin.exists():
            continue
        try:
            contenu = chemin.read_text(encoding="utf-8").splitlines()
        except OSError:
            continue
        for brute in reversed(contenu):
            try:
                lignes.append(json.loads(brute))
            except ValueError:
                continue
            if len(lignes) >= n:
                return lignes
    return lignes
