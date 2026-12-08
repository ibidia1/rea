"""Les fichiers que le service modifie sur place — règles d'aide, protocoles —
rangés à côté des données, jamais dans le programme (FEUILLE_DE_ROUTE.md,
question H).

Les règles et les protocoles sont livrés avec le logiciel (`regles/`,
`protocoles/`), mais un senior les corrige, les signe, en écrit de
nouveaux. Écrits dans le dossier du programme, ils étaient remplacés par
la version livrée à la mise à jour suivante — un protocole signé perdu sans
que personne le voie — et n'étaient pas copiés hors du poste.

Désormais :

* ce qui est livré reste la base, lu dans le programme ;
* ce que le service écrit va dans `C:\\ReaService\\locaux\\<genre>\\` : un
  fichier local du même nom **remplace** le fichier livré ;
* supprimer un fichier livré pose une marque `<nom>.retire` : il cesse
  d'exister pour le service, même si une mise à jour le livre encore ;
* `locaux/` est copié hors du poste avec les sauvegardes
  (`services/copie_externe.py`).

À la première ouverture de cette version, les fichiers du programme qui
différaient de la version livrée — des modifications faites sur place
avant — sont repris dans `locaux/` depuis la copie que l'installateur a
rangée dans `locaux\\avant-mise-a-jour\\` (`reprendre_avant_mise_a_jour`).
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

from . import config


def racine() -> Path:
    return config.RACINE / "locaux"


def dossier(genre: str) -> Path:
    return racine() / genre


def chemins(livre: Path, genre: str) -> dict[str, Path]:
    """nom → chemin du fichier qui fait foi : le local s'il existe, sinon le
    livré ; sans les fichiers retirés. Trié par nom."""
    noms: dict[str, Path] = {}
    if livre.exists():
        noms.update({p.stem: p for p in livre.glob("*.json")})
    local = dossier(genre)
    if local.exists():
        noms.update({p.stem: p for p in local.glob("*.json")})
        for marque in local.glob("*.retire"):
            noms.pop(marque.stem, None)
    return dict(sorted(noms.items()))


def ecrire(genre: str, nom: str, contenu: dict) -> Path:
    """Écrit (ou remplace) un fichier local ; lève une éventuelle marque de
    retrait du même nom."""
    local = dossier(genre)
    local.mkdir(parents=True, exist_ok=True)
    chemin = local / f"{nom}.json"
    provisoire = chemin.with_name(chemin.name + ".tmp")
    provisoire.write_text(json.dumps(contenu, ensure_ascii=False, indent=2) + "\n",
                          encoding="utf-8")
    provisoire.replace(chemin)
    (local / f"{nom}.retire").unlink(missing_ok=True)
    return chemin


def retirer(livre: Path, genre: str, nom: str) -> None:
    """Supprime pour le service : le fichier local s'il y en a un, et une
    marque si le logiciel en livre un du même nom."""
    local = dossier(genre)
    (local / f"{nom}.json").unlink(missing_ok=True)
    if (livre / f"{nom}.json").exists():
        local.mkdir(parents=True, exist_ok=True)
        (local / f"{nom}.retire").write_text("retiré sur place\n", encoding="utf-8")


def reprendre_avant_mise_a_jour(livre: Path, genre: str) -> list[str]:
    """Une fois : reprend dans `locaux/` les fichiers modifiés sur place avant
    cette version (copiés par l'installateur dans `avant-mise-a-jour`), quand
    ils diffèrent de ce qui est livré. Rend les noms repris."""
    sauvegarde = racine() / "avant-mise-a-jour" / genre
    temoin = dossier(genre) / ".repris"
    if temoin.exists() or not sauvegarde.exists():
        return []
    repris = []
    for ancien in sorted(sauvegarde.glob("*.json")):
        livre_meme = livre / ancien.name
        local = dossier(genre) / ancien.name
        if local.exists():
            continue
        if livre_meme.exists() and livre_meme.read_bytes() == ancien.read_bytes():
            continue
        local.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ancien, local)
        repris.append(ancien.stem)
    dossier(genre).mkdir(parents=True, exist_ok=True)
    temoin.write_text("\n".join(repris) + "\n", encoding="utf-8")
    return repris
