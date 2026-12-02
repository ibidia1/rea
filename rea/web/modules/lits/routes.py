"""Le tableau des lits (SPEC §4.1)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request

from ... import session
from ...gabarits import rendre
from . import vue

routeur = APIRouter()


@routeur.get("/lits")
def tableau_des_lits(request: Request, compte: dict = Depends(session.exiger("dossier_lire"))):
    return rendre(request, "lits/tableau.html",
                  {**vue.tableau(session.base(request)), "rafraichir": True}, compte=compte)
