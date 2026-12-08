"""Les gabarits HTML et ce qu'ils savent tous faire.

Chaque module range ses gabarits dans son propre dossier `templates/<module>/`
— le nom du module en préfixe évite qu'un gabarit d'un module en masque un
autre. La page commune (`base.html`) vit dans `rea/web/templates/`.
"""

from __future__ import annotations

import re
import time
import unicodedata
from pathlib import Path

from fastapi import Request
from fastapi.templating import Jinja2Templates
from jinja2 import ChoiceLoader, Environment, FileSystemLoader, StrictUndefined, select_autoescape

from .. import config
from ..models import droits as dom_droits
from ..models.dates import format_date_fr
from . import session

ICI = Path(__file__).resolve().parent


def _dossiers_de_gabarits() -> list[Path]:
    dossiers = [ICI / "templates"]
    dossiers += sorted(p for p in (ICI / "modules").glob("*/templates") if p.is_dir())
    return dossiers


def nombre(valeur) -> str:
    """« 2,5 » et non « 2.5 » ; « 8 » et non « 8.0 » ; « — » si absent."""
    if valeur is None or valeur == "":
        return "—"
    try:
        flottant = float(valeur)
    except (TypeError, ValueError):
        return str(valeur)
    texte = str(int(flottant)) if flottant.is_integer() else f"{flottant:g}"
    return texte.replace(".", ",")


def date_fr(valeur, court: bool = False) -> str:
    """« 30/11/2026 », ou « 30/11 » en court. Jamais « hier » ni « demain »."""
    if not valeur:
        return "—"
    texte = format_date_fr(str(valeur)[:10])
    return texte[:5] if court else texte


def heure(valeur) -> str:
    """« 14:05 » depuis un horodatage ISO."""
    texte = str(valeur or "")
    return texte[11:16] if len(texte) >= 16 else ""


def ancre(texte: str) -> str:
    """Un identifiant de lien interne tiré d'un titre : « Gaz du sang » →
    `gaz-du-sang` (la barre de liens de la Visite)."""
    sans_accents = "".join(c for c in unicodedata.normalize("NFD", str(texte))
                           if unicodedata.category(c) != "Mn")
    return re.sub(r"[^a-z0-9]+", "-", sans_accents.lower()).strip("-")


def _environnement() -> Environment:
    env = Environment(
        loader=ChoiceLoader([FileSystemLoader(str(d)) for d in _dossiers_de_gabarits()]),
        autoescape=select_autoescape(["html"]),
        # Une variable oubliée lève une erreur au lieu d'afficher un vide :
        # sur une pancarte, une case vide se lit « rien à faire ».
        undefined=StrictUndefined,
        trim_blocks=True,
        lstrip_blocks=True,
    )
    from .sigles import expliquer

    env.filters.update(nombre=nombre, date_fr=date_fr, heure=heure, sigles=expliquer,
                       ancre=ancre)
    env.globals.update(version=config.VERSION, nb_lits=config.NB_LITS,
                       libelle_role=dom_droits.libelle,
                       verrou_secondes=session.VERROU_SECONDES)
    return env


gabarits = Jinja2Templates(env=_environnement())


#: Les pages où le bandeau des alertes ne s'affiche pas : on n'y soigne pas,
#: ou elles montrent déjà les leurs. Un bandeau rouge sur la Recherche ou
#: l'Administration apprend à ne plus le voir là où il compte ; au poste
#: infirmier, il doublait le rappel des alertes de ses malades, sur un
#: téléphone où chaque ligne compte (critique de l'interface, décembre 2026).
PAGES_SANS_BANDEAU = ("/administration", "/recherche", "/mon-code", "/alertes", "/verrou",
                      "/connexion", "/essai", "/poste")


def _alertes_ouvertes(request: Request, compte: dict | None) -> int:
    """Le nombre d'alertes de surveillance à traiter, pour le bandeau qui
    reste sur toutes les pages cliniques tant qu'il y en a (règle D48)."""
    if not compte or not (session.peut(compte, "dossier_ecrire")
                          or session.peut(compte, "administrations")):
        return 0
    if request.url.path.startswith(PAGES_SANS_BANDEAU):
        return 0
    from ..services import alertes

    return alertes.nombre_ouvertes(session.base(request))


def _normes_signees() -> bool:
    from ..models import surveillance

    return surveillance.normes_signees()


def rendre(request: Request, nom: str, contexte: dict | None = None, *,
           statut: int = 200, compte: dict | None = None):
    """Rend un gabarit avec ce que toutes les pages utilisent : le compte, ses
    droits, le jeton du formulaire, le mode démonstration."""
    if compte is None:
        compte = session.compte_de_la_session(request)
        if compte:
            compte = session.avec_essai(request, compte)
    valeurs = {
        "compte": compte,
        "peut": lambda droit: session.peut(compte, droit),
        "csrf": session.jeton(request),
        "demonstration": config.DEMONSTRATION,
        "chemin": request.url.path,
        # Un rafraîchissement automatique ne consomme pas les messages : ils
        # attendent la prochaine page que quelqu'un ouvre vraiment.
        "messages": [] if request.headers.get("x-rea-battement") else session.messages(request),
        "alertes_ouvertes": _alertes_ouvertes(request, compte),
        "normes_signees": _normes_signees(),
        "adresse": request.url.path + (f"?{request.url.query}" if request.url.query else ""),
        # L'heure du serveur, en millisecondes : le téléphone compare la sienne
        # et prévient s'il dérive (une mesure mal datée est une mesure fausse).
        "heure_serveur": int(time.time() * 1000),
    }
    valeurs.update(contexte or {})
    if valeurs.get("rafraichir"):
        valeurs["revision"] = session.revision(request)
    return gabarits.TemplateResponse(request, nom, valeurs, status_code=statut)
