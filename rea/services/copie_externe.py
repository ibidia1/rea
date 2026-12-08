"""La copie des sauvegardes hors du PC serveur (VERIFICATION.md, plan
d'action n° 4).

Les sauvegardes automatiques vivent sur le disque du PC serveur : elles ne
protègent ni d'un disque en panne, ni d'un vol, ni d'un incendie. Une fois
par jour, la dernière sauvegarde est donc **copiée dans un dossier hors du
poste** — une clé USB, un disque externe, un dossier partagé d'un autre PC —
que l'administrateur désigne dans Administration → Sauvegardes (ou la
variable `REA_COPIE_SAUVEGARDES`). On y garde les 14 dernières copies.

L'état (dernière copie, dernière erreur) est écrit à côté des sauvegardes :
l'écran le montre, et dit quand la copie a plus de sept jours — une clé
débranchée depuis un mois ne se remarque pas autrement.
"""

from __future__ import annotations

import json
import os
import re
import shutil
from datetime import datetime, timedelta
from pathlib import Path

from .. import config, locaux

#: Une copie par jour au plus : la sauvegarde périodique tourne toutes les
#: quinze minutes, la copie ne la suit pas à ce rythme.
INTERVALLE = timedelta(hours=20)
#: Au-delà, l'écran le signale.
ALERTE_APRES = timedelta(days=7)
#: Les copies gardées dans le dossier externe.
COPIES_GARDEES = 14
#: Les sauvegardes qui valent d'être emportées (pas les gels ni les exports).
MOTIFS_COPIES = ("periodique", "ouverture", "fermeture", "manuelle")


def _reglages() -> Path:
    return config.RACINE / "reglages_locaux.json"


def _etat_fichier() -> Path:
    return config.DOSSIER_SAUVEGARDES / "copie_externe.json"


def _lire(chemin: Path) -> dict:
    try:
        return json.loads(chemin.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _ecrire(chemin: Path, contenu: dict) -> None:
    chemin.parent.mkdir(parents=True, exist_ok=True)
    provisoire = chemin.with_name(chemin.name + ".tmp")
    provisoire.write_text(json.dumps(contenu, ensure_ascii=False, indent=2), encoding="utf-8")
    provisoire.replace(chemin)


def dossier() -> Path | None:
    """Le dossier de copie : la variable d'environnement d'abord, sinon le
    réglage enregistré depuis l'écran. None : aucune copie prévue."""
    valeur = os.environ.get("REA_COPIE_SAUVEGARDES") or _lire(_reglages()).get("copie_sauvegardes")
    if not valeur or not _absolu(valeur):
        return None
    return Path(valeur)


def _absolu(chemin: str) -> bool:
    """Un chemin complet : `E:\\ReaCopies`, `\\\\poste2\\partage`, `/media/cle`.
    Un chemin relatif se résoudrait dans le dossier du programme — que
    chaque mise à jour remplace."""
    return Path(chemin).is_absolute() or bool(re.match(r"^([A-Za-z]:[\\/]|\\\\)", chemin))


def definir_dossier(chemin: str) -> None:
    """Enregistre le dossier choisi dans l'écran (vide : plus de copie)."""
    reglages = _lire(_reglages())
    chemin = (chemin or "").strip()
    if chemin and not _absolu(chemin):
        raise ValueError("Indiquer le chemin complet du dossier, par exemple E:\\ReaCopies.")
    if chemin:
        reglages["copie_sauvegardes"] = chemin
    else:
        reglages.pop("copie_sauvegardes", None)
    _ecrire(_reglages(), reglages)


def etat(maintenant: datetime | None = None) -> dict:
    """Ce que l'écran affiche : le dossier, la dernière copie, la dernière
    erreur, et s'il faut s'inquiéter."""
    maintenant = maintenant or datetime.now()
    lu = _lire(_etat_fichier())
    derniere = lu.get("derniere_copie")
    age = maintenant - datetime.fromisoformat(derniere) if derniere else None
    cible = dossier()
    return {
        "dossier": str(cible) if cible else "",
        "derniere_copie": derniere,
        "fichier": lu.get("fichier"),
        "erreur": lu.get("erreur"),
        "erreur_le": lu.get("erreur_le"),
        "en_retard": bool(cible) and (age is None or age > ALERTE_APRES),
    }


def copier(fichier: Path, *, forcer: bool = False, maintenant: datetime | None = None) -> Path | None:
    """Copie `fichier` dans le dossier externe si la dernière copie a plus de
    20 h (ou si `forcer`). Rend le chemin de la copie, ou None s'il n'y avait
    rien à faire. Une erreur est notée dans l'état, puis relancée."""
    cible = dossier()
    if cible is None:
        return None
    maintenant = maintenant or datetime.now()
    lu = _lire(_etat_fichier())
    derniere = lu.get("derniere_copie")
    if not forcer and derniere and maintenant - datetime.fromisoformat(derniere) < INTERVALLE:
        return None
    try:
        cible.mkdir(parents=True, exist_ok=True)
        destination = cible / fichier.name
        provisoire = destination.with_name(destination.name + ".tmp")
        shutil.copy2(fichier, provisoire)
        provisoire.replace(destination)
        # Les règles et protocoles écrits sur place partent avec la base :
        # ils font partie de ce qu'il faudrait reconstruire après une panne.
        if locaux.racine().exists():
            shutil.copytree(locaux.racine(), cible / "locaux", dirs_exist_ok=True)
        anciennes = sorted((f for f in cible.glob("rea-*.db*") if not f.name.endswith(".tmp")),
                           key=lambda f: f.name, reverse=True)
        for ancienne in anciennes[COPIES_GARDEES:]:
            ancienne.unlink(missing_ok=True)
    except OSError as exc:
        lu.update(erreur=f"{type(exc).__name__} : {exc}", erreur_le=maintenant.isoformat(timespec="seconds"))
        _ecrire(_etat_fichier(), lu)
        raise
    _ecrire(_etat_fichier(), {"derniere_copie": maintenant.isoformat(timespec="seconds"),
                              "fichier": destination.name})
    return destination


def apres_sauvegarde(fichier: Path, motif: str) -> None:
    """Le rappel branché sur la base : chaque sauvegarde automatique ou
    manuelle peut déclencher la copie du jour."""
    if motif in MOTIFS_COPIES:
        copier(fichier)


def brancher(base) -> None:
    """À l'ouverture du logiciel : la base appellera la copie après chaque
    sauvegarde."""
    if apres_sauvegarde not in base.apres_sauvegarde:
        base.apres_sauvegarde.append(apres_sauvegarde)


def copier_maintenant(base) -> Path:
    """Le bouton « Copier maintenant » : une sauvegarde fraîche, copiée
    aussitôt, quel que soit l'âge de la précédente."""
    if dossier() is None:
        raise ValueError("Choisir d'abord le dossier de copie (une clé USB, un disque externe).")
    fichier = base.sauvegarder(motif="manuelle")
    copie = copier(fichier, forcer=True)
    assert copie is not None
    return copie
