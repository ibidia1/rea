"""Le poste infirmier : mon poste, à faire, un patient, la page du lit.

Le droit exigé est `administrations` (cocher les traitements donnés). Rien
ici n'écrit dans le prescrit : on note ce qui a été donné ou prélevé, et
pourquoi pas.
"""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, Request
from fastapi.responses import RedirectResponse
from starlette.datastructures import FormData

from .... import listes
from ....services import administrations as adm_service
from ....services import affectations as affectations_service
from ....services import lits as lits_service
from ....services import prelevements as prelevements_service
from ....services import sejours as sejours_service
from ... import formulaires as f
from ... import session
from ...gabarits import rendre
from . import vue

routeur = APIRouter()
Infirmier = Depends(session.exiger("administrations"))


def _maintenant() -> datetime:
    return datetime.now()


def _poste(request: Request) -> dict:
    q = request.query_params
    return vue.poste_choisi(q.get("vacation"), q.get("jour"), _maintenant())


def _rendre(request: Request, gabarit: str, compte: dict, contexte: dict, statut: int = 200):
    ici = request.url.path + (f"?{request.url.query}" if request.url.query else "")
    return rendre(request, f"poste/{gabarit}",
                  {"motifs": vue.motifs(), "retour": ici, **contexte},
                  statut=statut, compte=compte)


@routeur.get("/poste")
def mon_poste(request: Request, compte: dict = Infirmier):
    poste = _poste(request)
    base = session.base(request)
    malades = vue.mes_malades(base, compte["id"], poste, _maintenant())
    return _rendre(request, "poste.html", compte, {
        "poste": poste, "postes": vue.postes(_maintenant()), "malades": malades,
        "a_faire": vue.a_faire(malades, _maintenant()) if not poste["precedent"] else [],
        "horizon": vue.HORIZON_HEURES,
        "a_prendre": vue.sejours_a_prendre(base, malades) if not malades else [],
    })


@routeur.get("/poste/malades")
def choisir_malades(request: Request, compte: dict = Infirmier):
    poste = _poste(request)
    base = session.base(request)
    malades = vue.mes_malades(base, compte["id"], poste, _maintenant())
    return _rendre(request, "malades.html", compte, {
        "poste": poste, "a_prendre": vue.sejours_a_prendre(base, malades)})


@routeur.post("/poste/malades", dependencies=[session.Protege])
def prendre_ou_rendre(request: Request, compte: dict = Infirmier, form: FormData = Depends(f.lire)):
    """Le choix se refait à chaque prise de poste : c'est lui qui dit au
    surveillant qui appeler pour ce lit."""
    base = session.base(request)
    poste = vue.poste_choisi(form.get("vacation"), form.get("jour"), _maintenant())
    sid = form.get("sejour_id") or ""
    if form.get("action") == "rendre":
        mes = affectations_service.du_soignant(base, compte["id"], poste["jour"], poste["vacation"])
        a = next((a for a in mes if a["sejour_id"] == sid), None)
        if a is not None:
            affectations_service.retirer(base, a["id"], utilisateur_id=compte["id"])
    else:
        ouverts = {s["sejour_id"] for s in vue.sejours_a_prendre(base, [])}
        if sid in ouverts:
            affectations_service.affecter(base, sejour_id=sid, soignant_id=compte["id"],
                                          date_jour=poste["jour"], vacation=poste["vacation"],
                                          utilisateur_id=compte["id"])
    retour = form.get("retour") or "/poste/malades"
    return RedirectResponse(retour if retour.startswith("/poste") else "/poste", status_code=303)


def _sejour(request: Request, sejour_id: str) -> dict | None:
    sejour = sejours_service.sejour_avec_patient(session.base(request), sejour_id)
    if sejour is None or sejour.get("supprime") or sejour.get("date_sortie"):
        return None
    return sejour


def _introuvable(request: Request, compte: dict):
    return rendre(request, "erreur.html", {
        "titre": "Patient introuvable",
        "texte": "Ce séjour n'existe pas ou le patient est sorti. Revenir à Mon poste."},
        statut=404, compte=compte)


@routeur.get("/poste/sejour/{sejour_id}")
def patient(request: Request, sejour_id: str, compte: dict = Infirmier):
    sejour = _sejour(request, sejour_id)
    if sejour is None:
        return _introuvable(request, compte)
    base = session.base(request)
    poste = _poste(request)
    t = vue.taches(base, sejour, poste, _maintenant())
    vue_choisie = request.query_params.get("vue")
    vue_choisie = vue_choisie if vue_choisie in ("donner", "prelever") else "donner"
    mes = affectations_service.du_soignant(base, compte["id"], poste["jour"], poste["vacation"])
    return _rendre(request, "patient.html", compte, {
        "poste": poste, "postes": vue.postes(_maintenant()), "patient": vue.identification(base, sejour),
        "vue": vue_choisie, "t": t, "resume": vue.resume(t),
        "groupes": vue.par_heure(t["prises"] if vue_choisie == "donner" else t["prelevements"]),
        "est_a_moi": any(a["sejour_id"] == sejour_id for a in mes),
    })


def _element(request: Request, sejour: dict, poste: dict, genre: str, cle: str, heure: int):
    t = vue.taches(session.base(request), sejour, poste, _maintenant())
    liste = t["prises"] if genre == "prise" else t["prelevements"]
    champ = "ligne_id" if genre == "prise" else "examen_code"
    return next((e for e in liste if e[champ] == cle and e["heure"] == heure), None)


@routeur.post("/poste/sejour/{sejour_id}/noter", dependencies=[session.Protege])
def noter(request: Request, sejour_id: str, compte: dict = Infirmier,
          form: FormData = Depends(f.lire)):
    """Une prise ou un prélèvement : donné, non donné (avec un motif de la
    liste), ou annulé. Le geste nomme l'état voulu — il n'inverse jamais
    l'état courant : deux appuis sur « Donné » ne font pas « pas donné »."""
    sejour = _sejour(request, sejour_id)
    if sejour is None:
        return _introuvable(request, compte)
    base = session.base(request)
    poste = vue.poste_choisi(form.get("vacation"), form.get("jour"), _maintenant())
    genre = form.get("genre")
    cle = form.get("cle") or ""
    try:
        heure = int(form.get("heure") or "")
    except ValueError:
        heure = -1
    element = _element(request, sejour, poste, genre, cle, heure) if genre in ("prise", "prelevement") else None
    if element is None:
        # Une prise qui n'est pas sur ce poste — ligne arrêtée entre-temps,
        # autre patient, heure inventée : rien n'est écrit.
        session.annoncer(request, "Cette prise n'est plus sur ce poste : la page est rechargée.",
                         "attention")
        return _retour(request, form, sejour_id, poste)
    action = form.get("action")
    motif_code = form.get("motif_code") or None
    precision = form.get("motif") or ""
    jour = poste["jour"]
    if genre == "prise":
        if action == "fait":
            adm_service.noter(base, sejour_id=sejour_id, ligne_id=cle, date_jour=jour,
                              heure_prevue=heure, statut=adm_service.DONNE,
                              utilisateur_id=compte["id"])
        elif action == "non_fait":
            if motif_code not in listes.codes(listes.MOTIFS_NON_ADMINISTRATION):
                return _refus(request, form, sejour_id, poste, element, "Choisir un motif.")
            adm_service.noter(base, sejour_id=sejour_id, ligne_id=cle, date_jour=jour,
                              heure_prevue=heure, statut=adm_service.NON_DONNE,
                              motif_code=motif_code, motif=precision, utilisateur_id=compte["id"])
            _annoncer_action(request, adm_service.action_du_motif(motif_code),
                             adm_service.ACTIONS, "au surveillant et au médecin")
        elif action == "annuler":
            adm_service.effacer(base, ligne_id=cle, date_jour=jour, heure_prevue=heure,
                                utilisateur_id=compte["id"])
    else:
        if action == "fait":
            prelevements_service.noter(base, sejour_id=sejour_id, date_jour=jour, examen_code=cle,
                                       heure_prevue=heure, statut=prelevements_service.FAIT,
                                       utilisateur_id=compte["id"])
        elif action == "non_fait":
            if motif_code not in listes.codes(listes.MOTIFS_NON_PRELEVEMENT):
                return _refus(request, form, sejour_id, poste, element, "Choisir un motif.")
            prelevements_service.noter(base, sejour_id=sejour_id, date_jour=jour, examen_code=cle,
                                       heure_prevue=heure, statut=prelevements_service.NON_FAIT,
                                       motif_code=motif_code, motif=precision,
                                       utilisateur_id=compte["id"])
            _annoncer_action(request, prelevements_service.action_du_motif(motif_code),
                             prelevements_service.ACTIONS, "au médecin")
        elif action == "annuler":
            prelevements_service.effacer(base, sejour_id=sejour_id, date_jour=jour,
                                         examen_code=cle, heure_prevue=heure,
                                         utilisateur_id=compte["id"])
    if request.headers.get("hx-request"):
        mis_a_jour = _element(request, sejour, poste, genre, cle, heure)
        if mis_a_jour is not None:
            mis_a_jour = {**mis_a_jour, "patient": vue.identification(base, sejour)}
        return _rendre(request, "_element.html", compte, {
            "e": mis_a_jour, "poste": poste, "avec_patient": form.get("avec_patient") == "1",
            "retour": form.get("retour") or ""})
    return _retour(request, form, sejour_id, poste)


def _annoncer_action(request: Request, action: str | None, actions: dict, destinataires: str):
    if action:
        session.annoncer(request, f"Ce motif remonte {destinataires} : "
                                  f"{actions[action].lower()}.", "info")


def _refus(request, form, sejour_id, poste, element, texte):
    if request.headers.get("hx-request"):
        sejour = _sejour(request, sejour_id)
        return _rendre(request, "_element.html", {}, {
            "e": {**element, "patient": vue.identification(session.base(request), sejour)}, "poste": poste, "avec_patient": form.get("avec_patient") == "1",
            "retour": form.get("retour") or "", "erreur": texte}, statut=400)
    session.annoncer(request, texte, "alerte")
    return _retour(request, form, sejour_id, poste)


def _retour(request: Request, form, sejour_id: str, poste: dict) -> RedirectResponse:
    retour = form.get("retour") or ""
    if not retour.startswith("/poste"):
        retour = f"/poste/sejour/{sejour_id}"
    return RedirectResponse(retour, status_code=303)


# -- la page du lit -----------------------------------------------------------------------

@routeur.get("/lit/{numero}")
def page_du_lit(request: Request, numero: int, compte: session.Connecte):
    """L'adresse que porte l'étiquette du lit (Dossier NéoParcours §13.6) :
    elle ne contient aucune donnée de patient, seulement le numéro. Elle mène
    au poste du patient pour l'infirmier, à son prescrit pour le médecin."""
    base = session.base(request)
    lit = next((l for l in lits_service.etat_des_lits(base) if l["lit"] == numero), None)
    if lit is None:
        return rendre(request, "erreur.html", {
            "titre": "Lit inconnu", "texte": f"Il n'y a pas de lit {numero} dans le service."},
            statut=404, compte=compte)
    if not lit["occupe"]:
        return rendre(request, "poste/lit_libre.html", {"lit": lit}, compte=compte)
    if session.peut(compte, "administrations") and not session.peut(compte, "dossier_ecrire"):
        return RedirectResponse(f"/poste/sejour/{lit['sejour_id']}", status_code=303)
    if session.peut(compte, "dossier_lire"):
        return RedirectResponse(f"/sejour/{lit['sejour_id']}/prescrit", status_code=303)
    raise session.Interdit("dossier_lire")

