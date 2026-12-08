"""Le poste infirmier : mon poste, à faire, un patient, la page du lit.

Le droit exigé est `administrations` (cocher les traitements donnés). Rien
ici n'écrit dans le prescrit : on note ce qui a été donné ou prélevé, et
pourquoi pas.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta

from fastapi import APIRouter, Depends, Request
from fastapi.responses import PlainTextResponse, RedirectResponse
from starlette.datastructures import FormData

from .... import listes
from ....models import vacations as dom_vacations
from ....services import alertes as alertes_service
from ....services import constantes as constantes_service
from ....services import administrations as adm_service
from ....services import affectations as affectations_service
from ....services import lits as lits_service
from ....services import prelevements as prelevements_service
from ....services import sejours as sejours_service
from ... import formulaires as f
from ... import session
from ...gabarits import rendre
from ..surveillance import vue as surveillance_vue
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
        "groupes_alertes": alertes_service.regrouper(
            [a for a in alertes_service.ouvertes(base)
             if a["sejour_id"] in {m["sejour_id"] for m in malades}]),
        "conduites": alertes_service.conduites("infirmier"),
        "rafraichir": True,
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
    vue_choisie = vue_choisie if vue_choisie in ("donner", "prelever", "surveiller") else "donner"
    return _page_patient(request, compte, sejour, poste, t, vue_choisie)


def _heure_du_releve(poste: dict, demandee: str | None) -> int:
    """L'heure demandée si elle est du poste ; sinon l'heure en cours (ou la
    dernière heure d'un poste de rattrapage)."""
    heures = dom_vacations.heures(poste["vacation"])
    try:
        heure = int(demandee) if demandee is not None else None
    except ValueError:
        heure = None
    if heure in heures:
        return heure
    if poste["precedent"]:
        return heures[-1]
    maintenant = _maintenant().hour
    return maintenant if maintenant in heures else heures[0]


def _page_patient(request: Request, compte: dict, sejour: dict, poste: dict, t: dict,
                  vue_choisie: str, *, heure: int | None = None, saisies: dict | None = None,
                  erreurs: list | None = None, statut: int = 200):
    base = session.base(request)
    sejour_id = sejour["id"]
    mes = affectations_service.du_soignant(base, compte["id"], poste["jour"], poste["vacation"])
    contexte = {
        "poste": poste, "postes": vue.postes(_maintenant()), "patient": vue.identification(base, sejour),
        "vue": vue_choisie, "t": t, "resume": vue.resume(t),
        "groupes": vue.par_heure(t["prises"] if vue_choisie == "donner" else t["prelevements"]),
        "est_a_moi": any(a["sejour_id"] == sejour_id for a in mes),
        "groupes_alertes": alertes_service.regrouper(alertes_service.ouvertes(base, sejour_id)),
        "conduites": alertes_service.conduites("infirmier"),
        # Pas sur le relevé : un formulaire de vingt cases ne se redessine
        # pas sous les doigts de celui qui le remplit.
        "rafraichir": vue_choisie != "surveiller",
    }
    if vue_choisie == "surveiller":
        heures = dom_vacations.heures(poste["vacation"])
        heure = heure if heure is not None else _heure_du_releve(poste, request.query_params.get("heure"))
        remplies = set(constantes_service.du_jour(base, sejour_id, poste["jour"])) | set(
            constantes_service.etats_du_jour(base, sejour_id, poste["jour"]))
        contexte.update({
            "releve": surveillance_vue.formulaire(base, sejour, poste["jour"], heure, saisies),
            "heures": [(h, h in remplies) for h in heures], "erreurs": erreurs or [],
            "g": surveillance_vue.grille(base, sejour, poste["jour"], heures),
            "normes_signees": surveillance_vue.dom.normes_signees(),
            "peut_relever": session.peut(compte, "constantes"),
        })
    return _rendre(request, "patient.html", compte, contexte, statut)


@routeur.post("/poste/sejour/{sejour_id}/releve", dependencies=[session.Protege])
def enregistrer_releve(request: Request, sejour_id: str,
                       compte: dict = Depends(session.exiger("constantes")),
                       form: FormData = Depends(f.lire)):
    """Le relevé d'une heure. Une valeur hors norme ouvre une alerte (dans le
    service, quel que soit l'écran) ; on le dit tout de suite à celui qui
    vient de la saisir."""
    sejour = _sejour(request, sejour_id)
    if request.headers.get("x-rea-differe"):
        return _releve_differe(request, form, compte, sejour)
    if sejour is None:
        return _introuvable(request, compte)
    base = session.base(request)
    poste = vue.poste_choisi(form.get("vacation"), form.get("jour"), _maintenant())
    heures = dom_vacations.heures(poste["vacation"])
    try:
        heure = int(form.get("heure") or "")
    except ValueError:
        heure = -1
    if heure not in heures:
        session.annoncer(request, "Cette heure n'est pas sur ce poste : rien n'a été enregistré.",
                         "alerte")
        return RedirectResponse(f"/poste/sejour/{sejour_id}?vue=surveiller", status_code=303)
    valeurs, textes, jetes, saisies, erreurs = surveillance_vue.lire_releve(form)
    if erreurs:
        t = vue.taches(base, sejour, poste, _maintenant())
        return _page_patient(request, compte, sejour, poste, t, "surveiller", heure=heure,
                             saisies=saisies, erreurs=erreurs, statut=400)
    avant = {a["id"] for a in alertes_service.ouvertes(base, sejour_id)}
    constantes_service.enregistrer(base, sejour_id, poste["jour"], heure, valeurs, textes=textes,
                                   sacs_jetes=jetes, utilisateur_id=compte["id"])
    instant = dom_vacations.instant_du_releve(poste["jour"], heure)
    session.annoncer(request, f"Relevé de {instant:%H:%M} · {instant:%d/%m} enregistré.")
    for a in alertes_service.ouvertes(base, sejour_id):
        if a["id"] not in avant:
            session.annoncer(request, f"Alerte : {a['message']}. Prévenir le médecin, puis "
                                      "le noter sous l'alerte.", "alerte")
    suite = f"/poste/sejour/{sejour_id}?vue=surveiller&heure={heure}"
    if poste["precedent"]:
        suite += f"&vacation={poste['vacation']}&jour={poste['jour']}"
    return RedirectResponse(suite, status_code=303)


def _releve_differe(request: Request, form, compte: dict, sejour: dict | None):
    """Un relevé gardé par le téléphone pendant une coupure du Wi-Fi. Il garde
    le jour et la vacation où il a été saisi — la relève a pu passer entre
    la saisie et le retour du réseau — à condition qu'ils datent d'au plus
    deux jours. Il n'écrase rien (409 en texte pour le script du téléphone)."""
    if sejour is None:
        return PlainTextResponse("Ce séjour n'existe plus : rien n'a été enregistré.", status_code=422)
    vacation, jour_saisi = form.get("vacation") or "", form.get("jour") or ""
    try:
        jour = date.fromisoformat(jour_saisi)
        heure = int(form.get("heure") or "")
    except ValueError:
        return PlainTextResponse("Relevé illisible : rien n'a été enregistré.", status_code=422)
    aujourdhui = _maintenant().date()
    if (vacation not in dom_vacations.codes() or heure not in dom_vacations.heures(vacation)
            or not aujourdhui - timedelta(days=2) <= jour <= aujourdhui):
        return PlainTextResponse("Relevé trop ancien ou hors du poste : rien n'a été enregistré.",
                                 status_code=422)
    valeurs, textes, jetes, _saisies, erreurs = surveillance_vue.lire_releve(form)
    if erreurs:
        return PlainTextResponse("Relevé illisible : " + " ; ".join(erreurs), status_code=422)
    conflits = constantes_service.enregistrer_sans_ecraser(
        session.base(request), sejour["id"], jour.isoformat(), heure, valeurs, textes=textes,
        sacs_jetes=jetes, utilisateur_id=compte["id"])
    instant = dom_vacations.instant_du_releve(jour.isoformat(), heure)
    if conflits:
        return PlainTextResponse(
            f"Relevé de {instant:%H:%M} · {instant:%d/%m} : {', '.join(conflits)} déjà noté(s) "
            "autrement — votre saisie différée ne l'a pas écrasé ; le reste est enregistré.",
            status_code=409)
    return PlainTextResponse("Enregistré.")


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
    if request.headers.get("x-rea-differe"):
        return _noter_differe(request, form, compte, sejour_id, poste, element, genre, cle, heure)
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


def _noter_differe(request: Request, form, compte: dict, sejour_id: str, poste: dict,
                   element: dict | None, genre: str, cle: str, heure: int):
    """Une saisie gardée par le téléphone pendant une coupure du Wi-Fi, qui
    part au retour du réseau (Dossier NéoParcours §13.1, D33).

    Seuls les ajouts attendent : « donné », « non donné ». Elle garde l'heure
    du geste ; elle n'écrase jamais ce que quelqu'un a noté entre-temps
    (409, et le téléphone le dit) ; renvoyée deux fois, elle ne compte
    qu'une. Réponses en texte : c'est le script du téléphone qui les lit."""
    action = form.get("action")
    if element is None or action not in ("fait", "non_fait"):
        return PlainTextResponse("Cette prise n'est plus sur ce poste : rien n'a été enregistré.",
                                 status_code=422)
    base = session.base(request)
    quand = request.headers.get("x-rea-saisi-le")
    motif_code = form.get("motif_code") or None
    try:
        if genre == "prise":
            if action == "non_fait" and motif_code not in listes.codes(listes.MOTIFS_NON_ADMINISTRATION):
                return PlainTextResponse("Motif manquant.", status_code=422)
            adm_service.noter(base, sejour_id=sejour_id, ligne_id=cle, date_jour=poste["jour"],
                              heure_prevue=heure,
                              statut=adm_service.DONNE if action == "fait" else adm_service.NON_DONNE,
                              motif_code=motif_code if action == "non_fait" else None,
                              motif=form.get("motif") or "", utilisateur_id=compte["id"],
                              quand=quand, sans_ecraser=True)
        else:
            if action == "non_fait" and motif_code not in listes.codes(listes.MOTIFS_NON_PRELEVEMENT):
                return PlainTextResponse("Motif manquant.", status_code=422)
            prelevements_service.noter(
                base, sejour_id=sejour_id, date_jour=poste["jour"], examen_code=cle, heure_prevue=heure,
                statut=prelevements_service.FAIT if action == "fait" else prelevements_service.NON_FAIT,
                motif_code=motif_code if action == "non_fait" else None, motif=form.get("motif") or "",
                utilisateur_id=compte["id"], quand=quand, sans_ecraser=True)
    except adm_service.DejaNotee as exc:
        deja = exc.existante
        statuts = adm_service.STATUTS if genre == "prise" else prelevements_service.STATUTS
        return PlainTextResponse(
            f"{element['texte']} ({element['quand']}) : déjà noté « {statuts.get(deja['statut'], deja['statut'])} »"
            + (f" par {deja['soignant']}" if deja.get("soignant") else "")
            + " — votre saisie différée n'a rien écrasé.", status_code=409)
    return PlainTextResponse("Enregistré.")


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

