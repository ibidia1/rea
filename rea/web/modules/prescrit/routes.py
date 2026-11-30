"""La pancarte : la lire, préparer et valider celle du lendemain, l'imprimer.

Imprimer garde une copie figée de ce qui sort sur l'imprimante (SPEC §5) :
c'est elle qui fait foi, et c'est elle que `/impression/{id}` renvoie — pas
une feuille regénérée à partir de données qui ont bougé depuis.
"""

from __future__ import annotations

from datetime import date, timedelta

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from ....models.dates import lendemain
from ....services import pancarte as pancarte_service
from ....services import prescriptions as prescriptions_service
from ... import session
from ...gabarits import rendre
from ..dossier import vue as dossier_vue
from . import vue

routeur = APIRouter()

Lecteur = Depends(session.exiger("dossier_lire"))
Redacteur = Depends(session.exiger("dossier_ecrire"))


def _jour(valeur: str | None) -> str:
    """Le jour demandé — « 30/11/2026 » tel qu'on le tape, ou la forme ISO
    des liens — ou aujourd'hui si absent ou illisible."""
    texte = (valeur or "").strip()
    try:
        if "/" in texte:
            j, m, a = (int(x) for x in texte.split("/"))
            return date(a, m, j).isoformat()
        return date.fromisoformat(texte).isoformat()
    except ValueError:
        return date.today().isoformat()


def _introuvable(request: Request, compte: dict):
    return rendre(request, "erreur.html", {
        "titre": "Dossier introuvable",
        "texte": "Ce séjour n'existe pas, ou a été supprimé.",
    }, statut=404, compte=compte)


def _page(request: Request, compte: dict, sejour_id: str, jour: str, *,
          erreur: str | None = None, message: str | None = None, statut: int = 200):
    base = session.base(request)
    dossier = dossier_vue.entete(base, sejour_id, jour)
    if dossier is None:
        return _introuvable(request, compte)
    j = date.fromisoformat(jour)
    return rendre(request, "prescrit/pancarte.html", {
        "dossier": dossier,
        "onglet": "prescrit",
        "p": vue.pancarte(base, dossier["sejour"], jour),
        "veille": (j - timedelta(days=1)).isoformat(),
        "lendemain": (j + timedelta(days=1)).isoformat(),
        "erreur": erreur,
        "message": message,
    }, statut=statut, compte=compte)


@routeur.get("/sejour/{sejour_id}/prescrit")
def prescrit(request: Request, sejour_id: str, jour: str | None = None,
             compte: dict = Lecteur):
    return _page(request, compte, sejour_id, _jour(jour))


def _retour(sejour_id: str, jour: str) -> RedirectResponse:
    return RedirectResponse(f"/sejour/{sejour_id}/prescrit?jour={jour}", status_code=303)


@routeur.post("/sejour/{sejour_id}/pancarte/preparer", dependencies=[session.Protege])
def preparer(request: Request, sejour_id: str, jour: str = Form(...), compte: dict = Redacteur):
    jour = _jour(jour)
    prescriptions_service.preparer_pancarte_de_demain(
        session.base(request), sejour_id, aujourdhui=jour, utilisateur_id=compte["id"])
    return _retour(sejour_id, jour)


@routeur.post("/sejour/{sejour_id}/pancarte/valider", dependencies=[session.Protege])
def valider(request: Request, sejour_id: str, jour: str = Form(...), compte: dict = Redacteur):
    jour = _jour(jour)
    try:
        prescriptions_service.valider_pancarte_de_demain(
            session.base(request), sejour_id, aujourdhui=jour, utilisateur_id=compte["id"])
    except ValueError as exc:
        return _page(request, compte, sejour_id, jour, erreur=str(exc), statut=409)
    return _retour(sejour_id, jour)


@routeur.post("/sejour/{sejour_id}/pancarte/imprimer", dependencies=[session.Protege])
def imprimer(request: Request, sejour_id: str, jour: str = Form(...),
             pour: str = Form("jour"), compte: dict = Redacteur):
    """`pour` = « jour » (la pancarte affichée) ou « demain » (celle du
    lendemain, une fois validée)."""
    jour = _jour(jour)
    base = session.base(request)
    if dossier_vue.entete(base, sejour_id) is None:
        return _introuvable(request, compte)
    cible = str(lendemain(jour)) if pour == "demain" else jour
    if pour == "demain":
        journee = prescriptions_service.etat_journee(base, sejour_id, cible) or {}
        if not journee.get("validee_le"):
            return _page(request, compte, sejour_id, jour, statut=409, erreur=(
                "La pancarte du lendemain doit être préparée puis validée avant "
                "d'être imprimée."))
    snap = pancarte_service.imprimer(base, sejour_id, cible, utilisateur_id=compte["id"])
    return RedirectResponse(f"/impression/{snap['id']}", status_code=303)


@routeur.get("/impression/{snapshot_id}")
def impression(request: Request, snapshot_id: str, compte: dict = Lecteur):
    """La copie figée telle qu'elle est sortie, à imprimer depuis le
    navigateur (Ctrl + P)."""
    snap = pancarte_service.snapshot(session.base(request), snapshot_id)
    if snap is None:
        return rendre(request, "erreur.html", {
            "titre": "Impression introuvable", "texte": "Cette feuille n'existe pas."},
            statut=404, compte=compte)
    return HTMLResponse(snap["html"])
