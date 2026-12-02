"""La surveillance horaire vue par le médecin, et les alertes.

Le médecin lit la grille (l'onglet « Surveillance » du dossier) et ferme
les alertes en disant ce qu'il a fait ; l'infirmier saisit le relevé depuis
son poste (`modules/poste`) et peut signaler « médecin prévenu ».
"""

from __future__ import annotations

from datetime import date, timedelta

from fastapi import APIRouter, Depends, Request
from fastapi.responses import RedirectResponse
from starlette.datastructures import FormData

from ....models import surveillance as dom
from ....models import vacations as dom_vacations
from ....services import alertes as alertes_service
from ... import formulaires as f
from ... import session
from ...gabarits import rendre
from ..dossier import vue as dossier_vue
from . import vue

routeur = APIRouter()
Lecteur = Depends(session.exiger("dossier_lire"))


def qui_acquitte(compte: dict) -> str | None:
    """« medecin » s'il écrit dans le dossier, « infirmier » s'il coche les
    traitements, None sinon : ce rôle ne touche pas aux alertes."""
    if session.peut(compte, "dossier_ecrire"):
        return "medecin"
    if session.peut(compte, "administrations"):
        return "infirmier"
    return None


def _jour_de_service() -> str:
    return dom_vacations.jour_de_vacation()[1].isoformat()


@routeur.get("/sejour/{sejour_id}/surveillance")
def surveillance(request: Request, sejour_id: str, compte: dict = Lecteur):
    base = session.base(request)
    dossier = dossier_vue.entete(base, sejour_id)
    if dossier is None:
        return rendre(request, "erreur.html", {"titre": "Introuvable",
                      "texte": "Ce séjour n'existe pas, ou a été supprimé."}, statut=404,
                      compte=compte)
    choisi = f.jour(request.query_params.get("jour"))
    jour = choisi.isoformat() if choisi else _jour_de_service()
    j = date.fromisoformat(jour)
    qui = qui_acquitte(compte)
    return rendre(request, "surveillance/onglet.html", {
        "dossier": dossier, "onglet": "surveillance", "jour": jour,
        "veille": (j - timedelta(days=1)).isoformat(), "lendemain": (j + timedelta(days=1)).isoformat(),
        "aujourdhui": _jour_de_service(),
        "g": vue.grille(base, dossier["sejour"], jour, dom_vacations.heures_du_jour()),
        "groupes": alertes_service.regrouper(vue.alertes_du_jour(base, sejour_id, jour)),
        "conduites": alertes_service.conduites(qui) if qui else [],
        "normes_signees": dom.normes_signees(),
        "retour": f"/sejour/{sejour_id}/surveillance?jour={jour}", "rafraichir": True,
    }, compte=compte)


@routeur.get("/alertes")
def alertes(request: Request, compte: session.Connecte):
    qui = qui_acquitte(compte)
    if qui is None or not session.peut(compte, "dossier_lire"):
        raise session.Interdit("dossier_lire")
    return rendre(request, "surveillance/alertes.html", {
        "groupes": alertes_service.regrouper(alertes_service.ouvertes(session.base(request))),
        "conduites": alertes_service.conduites(qui), "retour": "/alertes",
        "normes_signees": dom.normes_signees(), "rafraichir": True,
    }, compte=compte)


@routeur.post("/alerte/{alerte_id}/conduite", dependencies=[session.Protege])
def conduite(request: Request, alerte_id: str, compte: session.Connecte,
             form: FormData = Depends(f.lire)):
    """La conduite tenue, à son nom et à son heure. Une alerte ne se ferme
    que par ce geste."""
    qui = qui_acquitte(compte)
    if qui is None:
        raise session.Interdit("administrations")
    retour = form.get("retour") or "/alertes"
    if not retour.startswith("/") or retour.startswith("//"):
        retour = "/alertes"
    try:
        statut = alertes_service.noter_conduite(
            session.base(request), alerte_id, form.get("conduite") or "", form.get("precision") or "",
            qui=qui, utilisateur_id=compte["id"], tout_le_releve=form.get("tout_le_releve") == "1")
    except ValueError as exc:
        session.annoncer(request, str(exc), "alerte")
    else:
        session.annoncer(request, "Alerte signalée : elle reste ouverte pour le médecin."
                         if statut == alertes_service.SIGNALEE else "Alerte traitée.", "ok")
    return RedirectResponse(retour, status_code=303)
