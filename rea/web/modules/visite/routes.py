"""L'onglet Visite : la pancarte à l'écran, lue debout au pied du lit.

Rien ne s'y écrit : à la visite on lit et on discute ; ce qui doit changer
se change ensuite, dans les onglets qui servent à ça.
"""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, Request
from markupsafe import Markup

from ... import couleurs, formulaires as f
from ... import session
from ...gabarits import rendre
from ..dossier import vue as dossier_vue
from . import vue

routeur = APIRouter()


@routeur.get("/sejour/{sejour_id}/visite")
def visite(request: Request, sejour_id: str, jour: str | None = None,
           compte: dict = Depends(session.exiger("dossier_lire"))):
    base = session.base(request)
    jour = (f.jour(jour) or date.today()).isoformat()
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
    return rendre(request, "visite/visite.html", {
        "dossier": dossier, "onglet": "visite", "jour": jour,
        "aujourdhui": date.today().isoformat(), "colonnes": colonnes,
    }, compte=compte)
