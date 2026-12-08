"""L'onglet Visite : la pancarte à l'écran, lue debout au pied du lit.

Rien ne s'y écrit : à la visite on lit et on discute ; ce qui doit changer
se change ensuite, dans les onglets qui servent à ça.
"""

from __future__ import annotations

from datetime import date, timedelta

from fastapi import APIRouter, Depends, Request
from markupsafe import Markup

from ... import couleurs, formulaires as f
from ... import session
from ...gabarits import rendre
from .... import listes
from ....models import surveillance as dom_surveillance
from ....models import vacations as dom_vacations
from ..dossier import vue as dossier_vue
from ..surveillance import vue as surveillance_vue
from . import vue

routeur = APIRouter()


@routeur.get("/sejour/{sejour_id}/visite")
def visite(request: Request, sejour_id: str, jour: str | None = None,
           constantes: str | None = None,
           compte: dict = Depends(session.exiger("dossier_lire"))):
    base = session.base(request)
    jour = (f.jour(jour) or date.today()).isoformat()
    # Les constantes ont leur propre date : on lit le traitement d'aujourd'hui
    # en regardant comment s'est passée la nuit d'avant-hier. Par défaut, la
    # journée de soins en cours (7 h → 7 h).
    jour_constantes = (f.jour(constantes) or dom_vacations.jour_de_vacation()[1]).isoformat()
    dossier = dossier_vue.entete(base, sejour_id, jour)
    if dossier is None:
        return rendre(request, "erreur.html", {"titre": "Introuvable",
                      "texte": "Ce séjour n'existe pas, ou a été supprimé."}, statut=404, compte=compte)
    colonnes = vue.blocs(base, dossier["sejour"], jour)
    # Le HTML des blocs est composé par la vue, qui échappe tout texte venu
    # du dossier (html.escape) — d'où Markup ici.
    for cote in colonnes.values():
        cote[:] = [(titre, Markup(corps), couleur, couleurs.style_bordure(couleur))
                   for titre, corps, couleur in cote]
    jc = date.fromisoformat(jour_constantes)
    # La barre de liens en tête de page : un lien par bloc, sauf les voies de
    # traitement, réunies sous « Traitements » (huit liens pour une colonne).
    titres_voies = {v["titre"] for v in listes.VOIES.values()}
    ancres: list[tuple[str, str]] = []
    for cote in ("gauche", "droite", "dessous"):
        for titre, *_reste in colonnes[cote]:
            if titre not in titres_voies:
                ancres.append((titre, titre))
            elif not any(libelle == "Traitements" for libelle, _t in ancres):
                ancres.append(("Traitements", titre))
    return rendre(request, "visite/visite.html", {
        "dossier": dossier, "onglet": "visite", "jour": jour,
        "aujourdhui": date.today().isoformat(), "colonnes": colonnes, "ancres": ancres,
        "jour_constantes": jour_constantes,
        "constantes_veille": (jc - timedelta(days=1)).isoformat(),
        "constantes_lendemain": (jc + timedelta(days=1)).isoformat(),
        "g": surveillance_vue.grille(base, dossier["sejour"], jour_constantes,
                                     dom_vacations.heures_du_jour()),
        "normes_signees": dom_surveillance.normes_signees(),
    }, compte=compte)
