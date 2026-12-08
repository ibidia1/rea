"""La page « Sigles » : chaque sigle que l'écran affiche, développé.

Liée en pied de chaque page. Sur un poste, le développé s'affiche aussi au
survol (`rea/web/sigles.py`) ; un téléphone n'a pas de survol, d'où cette
page. Ouverte à tout compte connecté : un sigle ne se lit pas qu'au bureau
des médecins.
"""

from __future__ import annotations

from fastapi import APIRouter, Request

from ... import session, sigles
from ...gabarits import rendre

routeur = APIRouter()


@routeur.get("/sigles")
def page_des_sigles(request: Request, compte: session.Connecte):
    return rendre(request, "aide/sigles.html", {"sigles": sigles.table()}, compte=compte)
