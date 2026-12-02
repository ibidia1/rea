"""L'écran du surveillant : droit `supervision`."""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, Request
from fastapi.responses import RedirectResponse
from starlette.datastructures import FormData

from ....models import vacations as dom_vacations
from ....services import affectations as affectations_service
from ....services import alertes as alertes_service
from ....services import supervision as supervision_service
from ....services import utilisateurs as utilisateurs_service
from ... import formulaires as f
from ... import session
from ...gabarits import rendre
from . import vue

routeur = APIRouter()
Surveillant = Depends(session.exiger("supervision"))


def _maintenant() -> datetime:
    return datetime.now()


@routeur.get("/surveillant")
def surveillant(request: Request, compte: dict = Surveillant):
    base = session.base(request)
    q = request.query_params
    choisie = q.get("vue") if q.get("vue") in dict(vue.VUES) else "urgent"
    jour = f.jour(q.get("jour")) or vue.jour_par_defaut(_maintenant())
    try:
        jours = min(14, max(1, int(q.get("jours") or 2)))
    except ValueError:
        jours = 2
    contexte = {"vue": choisie, "vues": vue.VUES, "jour": jour.isoformat(), "jours": jours,
                "conduites": alertes_service.conduites(
                    "medecin" if session.peut(compte, "dossier_ecrire") else "infirmier"),
                "retour": str(request.url.path) + (f"?{request.url.query}" if request.url.query else ""),
                "rafraichir": True}
    if choisie == "urgent":
        contexte["u"] = vue.urgent(base, _maintenant())
    elif choisie == "equipe":
        contexte["e"] = vue.equipe(base, jour.isoformat())
    elif choisie == "nouveautes":
        contexte["evenements"] = vue.nouveautes(base, jours)
    else:
        contexte["patients"] = vue.medicaments(base, jour.isoformat())
    return rendre(request, "surveillant/surveillant.html", contexte, compte=compte)


@routeur.post("/surveillant/affecter", dependencies=[session.Protege])
def affecter(request: Request, compte: dict = Surveillant, form: FormData = Depends(f.lire)):
    """Rattraper un oubli, ou réaffecter quelqu'un appelé ailleurs : en temps
    normal, l'infirmier choisit ses malades en prenant son poste."""
    base = session.base(request)
    jour = f.jour(form.get("jour")) or vue.jour_par_defaut(_maintenant())
    soignant = utilisateurs_service.par_id(base, form.get("soignant") or "")
    ouverts = {s["id"] for s in supervision_service.sejours_ouverts(base)}
    vacation = form.get("vacation")
    if (soignant is None or not soignant["actif"] or form.get("sejour") not in ouverts
            or vacation not in dom_vacations.codes()):
        session.annoncer(request, "Choisir un soignant, un patient et une vacation.", "alerte")
    else:
        affectations_service.affecter(base, sejour_id=form.get("sejour"), soignant_id=soignant["id"],
                                      date_jour=jour.isoformat(), vacation=vacation,
                                      utilisateur_id=compte["id"])
        session.annoncer(request, f"{soignant['nom']} affecté(e).")
    return RedirectResponse(f"/surveillant?vue=equipe&jour={jour.isoformat()}", status_code=303)


@routeur.post("/surveillant/affectation/{affectation_id}/retirer", dependencies=[session.Protege])
def retirer(request: Request, affectation_id: str, compte: dict = Surveillant,
            form: FormData = Depends(f.lire)):
    base = session.base(request)
    jour = f.jour(form.get("jour")) or vue.jour_par_defaut(_maintenant())
    connues = {a["id"] for a in affectations_service.du_jour(base, jour.isoformat())}
    if affectation_id in connues:
        affectations_service.retirer(base, affectation_id, utilisateur_id=compte["id"])
        session.annoncer(request, "Affectation retirée.")
    return RedirectResponse(f"/surveillant?vue=equipe&jour={jour.isoformat()}", status_code=303)
