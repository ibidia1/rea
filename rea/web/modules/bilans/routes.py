"""L'onglet Bilans (SPEC §6.0).

Règles reprises de `rea/ui/bilans.py` : jour et heure du prélèvement, pas de
la frappe ; « anormal » informe, « hors bornes physiologiques » demande de
forcer, et la valeur forcée est marquée ; un bilan faux se retire avec un
motif, jamais ne s'efface ; l'antibiogramme se coche (S / I / R) dans une
liste fermée.

Nouveauté : « Vérifier » montre les signalements et les valeurs calculées
avant d'enregistrer — l'écran Streamlit les montrait à la frappe.
"""

from __future__ import annotations

from datetime import date, datetime
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from starlette.datastructures import FormData

from .... import listes
from ....models import coherence
from ....services import analytes_locaux
from ....services import bilans as bilans_service
from ....services import microbiologie as micro_service
from ... import formulaires as f
from ... import session
from ...gabarits import rendre
from ..dossier import vue as dossier_vue
from . import vue

routeur = APIRouter()

Lecteur = Depends(session.exiger("dossier_lire"))
Redacteur = Depends(session.exiger("dossier_ecrire"))
Formulaire = Depends(f.lire)


def _introuvable(request: Request, compte: dict, quoi: str = "Ce séjour"):
    return rendre(request, "erreur.html", {"titre": "Introuvable",
                  "texte": f"{quoi} n'existe pas, ou a été supprimé."}, statut=404, compte=compte)


def _retour(sejour_id: str, ancre: str = "", **params) -> RedirectResponse:
    requete = urlencode({k: v for k, v in params.items() if v})
    return RedirectResponse(f"/sejour/{sejour_id}/bilans" + (f"?{requete}" if requete else "")
                            + (f"#{ancre}" if ancre else ""), status_code=303)


def _page(request: Request, compte: dict, sejour_id: str, *, mode: str = "saisie",
          valeurs: dict | None = None, verifie: bool = False, avertissements=None,
          erreur: str | None = None, panel: str | None = None, jour: str | None = None,
          prelevement: str | None = None, statut: int = 200):
    base = session.base(request)
    dossier = dossier_vue.entete(base, sejour_id)
    if dossier is None:
        return _introuvable(request, compte)
    sejour = dossier["sejour"]
    maintenant = datetime.now()
    valeurs = valeurs or {"jour": (f.jour(jour) or maintenant.date()).strftime("%d/%m/%Y"),
                          "heure": maintenant.strftime("%H:%M")}
    jour_texte = (f.jour(jour) or date.today()).isoformat()
    contexte = {"dossier": dossier, "onglet": "bilans", "mode": mode, "v": valeurs,
                "erreur": erreur, "avertissements": avertissements or [],
                "suppression": vue.suppression(base, sejour_id, prelevement)
                if session.peut(compte, "dossier_ecrire") else None}
    if mode == "saisie":
        contexte["s"] = vue.saisie(base, sejour, valeurs, verifie=verifie)
        contexte["m"] = vue.microbiologie(base, sejour)
        contexte["aujourdhui"] = maintenant.strftime("%d/%m/%Y")
    else:
        contexte["c"] = vue.cinetique(base, sejour_id, panel)
        contexte["jour_texte"] = jour_texte
        contexte["texte"] = bilans_service.texte_genere(base, sejour_id, jour_texte)
    return rendre(request, "bilans/bilans.html", contexte, statut=statut, compte=compte)


@routeur.get("/sejour/{sejour_id}/bilans")
def bilans(request: Request, sejour_id: str, mode: str = "saisie", panel: str | None = None,
           jour: str | None = None, prelevement: str | None = None, compte: dict = Lecteur):
    if not session.peut(compte, "dossier_ecrire"):
        mode = "lecture"
    return _page(request, compte, sejour_id, mode="lecture" if mode == "lecture" else "saisie",
                 panel=panel, jour=jour, prelevement=prelevement)


@routeur.get("/bilans/ventilation", response_class=HTMLResponse)
def ventilation(request: Request, mode: str = "", compte: dict = Lecteur):
    """Les paramètres qui ont un sens pour ce mode ventilatoire (HTMX) : une
    PEP sous air ambiant serait une case qu'on finit par remplir avec le
    paramètre d'à côté."""
    return rendre(request, "bilans/_ventilation.html", {
        "ventilation": vue.champs_ventilation(mode or None),
        "debit": "debit_o2" in listes.parametres_du_mode(mode or None), "v": {}}, compte=compte)


@routeur.post("/sejour/{sejour_id}/bilans/resultats", dependencies=[session.Protege])
def enregistrer(request: Request, sejour_id: str, formulaire: FormData = Formulaire,
                compte: dict = Redacteur):
    base = session.base(request)
    if dossier_vue.entete(base, sejour_id) is None:
        return _introuvable(request, compte)
    valeurs = {k: str(v) for k, v in formulaire.multi_items()}
    s = vue.saisie(base, {}, valeurs, verifie=False)

    def refaire(message=None, avertissements=None, statut=400):
        return _page(request, compte, sejour_id, valeurs=valeurs, verifie=True,
                     avertissements=avertissements, erreur=message, statut=statut)

    try:
        jour = f.date_saisie(formulaire, "jour", "Jour du prélèvement")
        heure = f.heure_saisie(formulaire, "heure", "Heure", obligatoire=True)
        resultats: dict[str, float | None] = {}
        for groupe in s["groupes"]:
            for champ in groupe["champs"]:
                valeur = f.nombre(formulaire, f"a_{champ['id']}", champ["libelle"])
                if groupe["code"] == "lipidique" and valeurs.get("unite_lipides") == "g/L":
                    valeur = bilans_service.gl_vers_mmol(champ["id"], valeur)
                resultats[champ["id"]] = valeur
        mode = f.texte(formulaire, "mode") or None
        if mode and mode not in listes.codes(listes.MODES_VENTILATOIRES):
            raise f.Illisible("Mode ventilatoire inconnu.")
        parametres = listes.parametres_du_mode(mode)
        gaz = {c: f.nombre(formulaire, f"g_{c}", l) for c, l, _p in vue.SANG}
        gaz.update({c: f.nombre(formulaire, f"g_{c}", l)
                    for c, l, _p in vue.VENTILATION if c in parametres})
        debit = f.nombre(formulaire, "debit_o2", "Débit O₂") if "debit_o2" in parametres else None
    except f.Illisible as exc:
        return refaire(str(exc))

    if f.texte(formulaire, "action") == "verifier":
        return refaire(None, coherence.verifier_bilan(resultats)
                       + coherence.verifier_gaz_du_sang(gaz), statut=200)
    saisi = (any(v is not None for v in resultats.values())
             or any(v is not None for v in gaz.values()) or mode is not None)
    if not saisi:
        return refaire("Rien à enregistrer : aucune valeur saisie.")
    avertissements = coherence.verifier_bilan(resultats) + coherence.verifier_gaz_du_sang(gaz)
    forcer = f.coche(formulaire, "forcer")
    if avertissements and not forcer:
        return refaire("Corriger les valeurs signalées, ou cocher « Forcer l'enregistrement ».",
                       avertissements)
    date_heure = f"{jour.isoformat()}T{heure}"
    with base.transaction():
        bilans_service.enregistrer_resultats(base, sejour_id, date_heure, resultats,
                                             utilisateur_id=compte["id"], saisie_forcee=forcer)
        if mode is not None or any(v is not None for v in gaz.values()):
            bilans_service.enregistrer_gaz_du_sang(base, sejour_id, date_heure,
                                                   mode_ventilatoire=mode, debit_o2=debit,
                                                   utilisateur_id=compte["id"], **gaz)
    session.annoncer(request, f"Bilan du {jour:%d/%m} à {heure} enregistré.")
    # Le jour et l'heure survivent à l'enregistrement : un même prélèvement
    # se saisit souvent en deux fois.
    return RedirectResponse(f"/sejour/{sejour_id}/bilans?" + urlencode(
        {"jour": jour.isoformat()}) + "#saisie", status_code=303)


@routeur.post("/sejour/{sejour_id}/bilans/supprimer", dependencies=[session.Protege])
def supprimer(request: Request, sejour_id: str, formulaire: FormData = Formulaire,
              compte: dict = Redacteur):
    """La valeur quitte la cinétique, la visite et la feuille ; le journal
    garde qui l'a retirée et pourquoi."""
    base = session.base(request)
    if dossier_vue.entete(base, sejour_id) is None:
        return _introuvable(request, compte)
    prelevement = f.texte(formulaire, "prelevement")
    choix = vue.suppression(base, sejour_id, prelevement)
    if choix is None or choix["choisi"] != prelevement:
        return _retour(sejour_id, "supprimer")
    if f.coche(formulaire, "tout"):
        coches = [(t, i) for t, i, _l in choix["valeurs"]]
    else:
        demandes = set(f.plusieurs(formulaire, "valeur"))
        coches = [(t, i) for t, i, _l in choix["valeurs"] if f"{t}:{i}" in demandes]
    if not coches or not f.coche(formulaire, "confirmer"):
        session.annoncer(request, "Cocher les valeurs à retirer et la confirmation.", "alerte")
        return _retour(sejour_id, "supprimer", prelevement=prelevement)
    try:
        n = bilans_service.supprimer_valeurs(
            base, sejour_id, resultats=[i for t, i in coches if t == "resultat"],
            gaz=[i for t, i in coches if t == "gaz"], motif=f.texte(formulaire, "motif"),
            utilisateur_id=compte["id"])
    except ValueError as exc:
        session.annoncer(request, str(exc), "alerte")
        return _retour(sejour_id, "supprimer", prelevement=prelevement)
    session.annoncer(request, f"{n} valeur(s) supprimée(s).")
    return _retour(sejour_id)


# -- microbiologie -----------------------------------------------------------------------

@routeur.post("/sejour/{sejour_id}/microbiologie/prelevements", dependencies=[session.Protege])
def prelever(request: Request, sejour_id: str, formulaire: FormData = Formulaire,
             compte: dict = Redacteur):
    base = session.base(request)
    if dossier_vue.entete(base, sejour_id) is None:
        return _introuvable(request, compte)
    type_ = f.texte(formulaire, "type_prelevement")
    try:
        jour = f.date_saisie(formulaire, "date", "Date du prélèvement")
    except f.Illisible as exc:
        session.annoncer(request, str(exc), "alerte")
        return _retour(sejour_id, "microbiologie")
    if type_ not in listes.codes(listes.PRELEVEMENTS):
        session.annoncer(request, "Choisir le prélèvement.", "alerte")
        return _retour(sejour_id, "microbiologie")
    micro_service.enregistrer(base, sejour_id=sejour_id, date_prelevement=jour.isoformat(),
                              type_prelevement=type_, utilisateur_id=compte["id"])
    session.annoncer(request, f"Prélèvement noté : {listes.libelle(listes.PRELEVEMENTS, type_)}.")
    return _retour(sejour_id, "microbiologie")


@routeur.post("/sejour/{sejour_id}/microbiologie/infections", dependencies=[session.Protege])
def declarer_infection(request: Request, sejour_id: str, formulaire: FormData = Formulaire,
                       compte: dict = Redacteur):
    base = session.base(request)
    if dossier_vue.entete(base, sejour_id) is None:
        return _introuvable(request, compte)
    type_ = f.texte(formulaire, "type_infection")
    try:
        jour = f.date_saisie(formulaire, "date", "Date du diagnostic")
    except f.Illisible as exc:
        session.annoncer(request, str(exc), "alerte")
        return _retour(sejour_id, "microbiologie")
    if type_ not in listes.codes(listes.INFECTIONS_NOSOCOMIALES):
        session.annoncer(request, "Choisir le type d'infection.", "alerte")
        return _retour(sejour_id, "microbiologie")
    micro_service.declarer_infection_nosocomiale(
        base, sejour_id=sejour_id, type_=type_, date_diagnostic=jour.isoformat(),
        germe=f.texte(formulaire, "germe") or None, utilisateur_id=compte["id"])
    session.annoncer(request, "Infection déclarée.")
    return _retour(sejour_id, "microbiologie")


@routeur.post("/sejour/{sejour_id}/microbiologie/{ligne_id}/resultat",
              dependencies=[session.Protege])
def resultat_micro(request: Request, sejour_id: str, ligne_id: str,
                   formulaire: FormData = Formulaire, compte: dict = Redacteur):
    base = session.base(request)
    if not any(l["id"] == ligne_id for l in micro_service.du_sejour(base, sejour_id)):
        return _introuvable(request, compte, "Ce prélèvement")
    resultat = f.texte(formulaire, "resultat")
    if resultat not in listes.codes(listes.RESULTATS_MICROBIO):
        session.annoncer(request, "Choisir le résultat.", "alerte")
        return _retour(sejour_id, "microbiologie")
    connus = set(listes.codes(listes.ANTIBIOTIQUES_ANTIBIOGRAMME))
    choix = {cle: [c for c in f.plusieurs(formulaire, cle) if c in connus]
             for _l, cle in micro_service.CATEGORIES_ANTIBIOGRAMME}
    micro_service.completer(base, ligne_id, {
        "resultat": resultat, "germe": f.texte(formulaire, "germe") or None,
        "antibiogramme": micro_service.texte_antibiogramme(**choix)},
        utilisateur_id=compte["id"])
    session.annoncer(request, "Résultat enregistré.")
    return _retour(sejour_id, "microbiologie")


# -- le catalogue des bilans du service ------------------------------------------------------

@routeur.post("/bilans/analytes", dependencies=[session.Protege])
def ajouter_analyte(request: Request, formulaire: FormData = Formulaire,
                    compte: dict = Redacteur):
    """Une troponine que le logiciel ne connaît pas encore : elle entre au
    catalogue du service, et se compare d'un jour à l'autre."""
    sejour_id = f.texte(formulaire, "sejour_id")
    try:
        basse = f.nombre(formulaire, "borne_basse", "Borne basse")
        haute = f.nombre(formulaire, "borne_haute", "Borne haute")
        analytes_locaux.ajouter(session.base(request), libelle=f.texte(formulaire, "libelle"),
                                unite=f.texte(formulaire, "unite") or None,
                                borne_basse=basse, borne_haute=haute, utilisateur_id=compte["id"])
    except ValueError as exc:  # Illisible en fait partie
        session.annoncer(request, str(exc), "alerte")
    else:
        session.annoncer(request, "Bilan ajouté au catalogue du service.")
    return _retour(sejour_id, "catalogue")


@routeur.post("/bilans/analytes/{analyte_id}/retirer", dependencies=[session.Protege])
def retirer_analyte(request: Request, analyte_id: str, formulaire: FormData = Formulaire,
                    compte: dict = Redacteur):
    base = session.base(request)
    if not any(a["id"] == analyte_id for a in analytes_locaux.tous(base)):
        return _introuvable(request, compte, "Ce bilan")
    analytes_locaux.retirer(base, analyte_id, utilisateur_id=compte["id"])
    session.annoncer(request, "Retiré de la liste à saisir.")
    return _retour(f.texte(formulaire, "sejour_id"), "catalogue")
