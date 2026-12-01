"""L'onglet Identité : lire, compléter les antécédents, transférer, et —
pour l'administrateur — supprimer une admission créée par erreur.

Les règles sont celles de `rea/ui/identite.py` : antécédents à trois états
(oui / non / inconnu, SPEC §4.2 bis), retirés logiquement et jamais
effacés, habitudes quantifiées plutôt que « présent / absent ».
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse
from starlette.datastructures import FormData

from ....services import sejours as sejours_service
from ... import formulaires as f
from ... import session
from ...gabarits import rendre
from ..dossier import vue as dossier_vue
from . import vue

routeur = APIRouter()

Lecteur = Depends(session.exiger("dossier_lire"))
Redacteur = Depends(session.exiger("dossier_ecrire"))
Administrateur = Depends(session.exiger("comptes"))
Formulaire = Depends(f.lire)

HABITUDES = {"tabagisme": "Tabagisme", "ethylisme": "Éthylisme", "toxicomanie": "Toxicomanie"}


def _introuvable(request: Request, compte: dict):
    return rendre(request, "erreur.html", {"titre": "Introuvable",
                  "texte": "Ce séjour n'existe pas, ou a été supprimé."}, statut=404, compte=compte)


def _retour(sejour_id: str, ancre: str = "") -> RedirectResponse:
    return RedirectResponse(f"/sejour/{sejour_id}/identite" + (f"#{ancre}" if ancre else ""),
                            status_code=303)


@routeur.get("/sejour/{sejour_id}/identite")
def identite(request: Request, sejour_id: str, compte: dict = Lecteur):
    base = session.base(request)
    dossier = dossier_vue.entete(base, sejour_id)
    if dossier is None:
        return _introuvable(request, compte)
    return rendre(request, "identite/identite.html", {
        "dossier": dossier, "onglet": "identite",
        "i": vue.identite(base, dossier["sejour"]),
    }, compte=compte)


def _sejour(request: Request, sejour_id: str) -> dict | None:
    dossier = dossier_vue.entete(session.base(request), sejour_id)
    return dossier["sejour"] if dossier else None


@routeur.post("/sejour/{sejour_id}/antecedents/etat", dependencies=[session.Protege])
def etat_antecedents(request: Request, sejour_id: str, etat: str = Form(...),
                     compte: dict = Redacteur):
    """« Non » et « Inconnu » se distinguent en base (trois états, pas deux)."""
    sejour = _sejour(request, sejour_id)
    if sejour is None:
        return _introuvable(request, compte)
    if etat in ("absent", "non_renseigne"):
        sejours_service.definir_etat_antecedents(session.base(request), sejour["patient_id"], etat,
                                                 utilisateur_id=compte["id"])
    return _retour(sejour_id, "antecedents")


@routeur.post("/sejour/{sejour_id}/antecedents", dependencies=[session.Protege])
def ajouter_antecedents(request: Request, sejour_id: str, formulaire: FormData = Formulaire,
                        compte: dict = Redacteur):
    """Plusieurs d'un coup : cochés dans la liste courte, ou écrits à la
    main (séparés par « ; »)."""
    base = session.base(request)
    sejour = _sejour(request, sejour_id)
    if sejour is None:
        return _introuvable(request, compte)
    categorie = f.texte(formulaire, "categorie")
    courts = dict(vue.identite(base, sejour)["courts"].get(categorie, []))
    if categorie not in ("personnel", "chirurgical", "allergie", "familial"):
        session.annoncer(request, "Catégorie inconnue.", "alerte")
        return _retour(sejour_id, "antecedents")
    ajoutes = []
    for code in f.plusieurs(formulaire, "code"):
        if code in courts:
            sejours_service.ajouter_antecedent(base, patient_id=sejour["patient_id"],
                                               categorie=categorie, libelle=courts[code],
                                               code=code, utilisateur_id=compte["id"])
            ajoutes.append(courts[code])
    for libre in (x.strip() for x in f.texte(formulaire, "autres").split(";")):
        if libre:
            sejours_service.ajouter_antecedent(base, patient_id=sejour["patient_id"],
                                               categorie=categorie, libelle=libre,
                                               utilisateur_id=compte["id"])
            ajoutes.append(libre)
    if ajoutes:
        session.annoncer(request, "Ajouté : " + ", ".join(ajoutes) + ".")
    else:
        session.annoncer(request, "Rien à ajouter : cocher ou écrire un antécédent.", "info")
    return _retour(sejour_id, "antecedents")


@routeur.post("/sejour/{sejour_id}/habitudes", dependencies=[session.Protege])
def ajouter_habitude(request: Request, sejour_id: str, formulaire: FormData = Formulaire,
                     compte: dict = Redacteur):
    """Tabagisme en paquets-années, toxicomanie avec ses substances : jamais
    un simple « présent » qui perdrait l'information utile."""
    base = session.base(request)
    sejour = _sejour(request, sejour_id)
    if sejour is None:
        return _introuvable(request, compte)
    habitude = f.texte(formulaire, "habitude")
    precision = f.texte(formulaire, "precision") or None
    commun = {"patient_id": sejour["patient_id"], "categorie": "habitude",
              "utilisateur_id": compte["id"]}
    try:
        if habitude == "tabagisme":
            pa = f.nombre(formulaire, "paquets_annees", "Paquets-années")
            sejours_service.ajouter_antecedent(
                base, **commun, libelle="Tabagisme", code="tabagisme", quantification_valeur=pa,
                quantification_unite="paquets-année" if pa is not None else None,
                precision=precision)
        elif habitude == "toxicomanie":
            if not precision:
                raise f.Illisible("Toxicomanie : préciser la ou les substances.")
            sejours_service.ajouter_antecedent(base, **commun, libelle="Toxicomanie",
                                               code="toxicomanie", precision=precision)
        elif habitude == "ethylisme":
            sejours_service.ajouter_antecedent(base, **commun, libelle="Éthylisme",
                                               code="ethylisme", precision=precision)
        else:
            libelle = f.texte(formulaire, "libelle")
            if not libelle:
                raise f.Illisible("Écrire l'habitude.")
            sejours_service.ajouter_antecedent(base, **commun, libelle=libelle, precision=precision)
    except f.Illisible as exc:
        session.annoncer(request, str(exc), "alerte")
        return _retour(sejour_id, "antecedents")
    session.annoncer(request, "Habitude de vie ajoutée.")
    return _retour(sejour_id, "antecedents")


def _antecedent_du_sejour(request: Request, antecedent_id: str, sejour_id: str):
    sejour = _sejour(request, sejour_id)
    antecedent = sejours_service.antecedent(session.base(request), antecedent_id)
    if sejour is None or antecedent is None or antecedent["patient_id"] != sejour["patient_id"]:
        return None
    return antecedent


@routeur.post("/antecedent/{antecedent_id}/supprimer", dependencies=[session.Protege])
def retirer_antecedent(request: Request, antecedent_id: str, sejour_id: str = Form(...),
                       compte: dict = Redacteur):
    """Retiré logiquement : la ligne reste en base, tracée au journal."""
    antecedent = _antecedent_du_sejour(request, antecedent_id, sejour_id)
    if antecedent is None:
        return _introuvable(request, compte)
    sejours_service.supprimer_antecedent(session.base(request), antecedent_id,
                                         utilisateur_id=compte["id"])
    session.annoncer(request, f"Retiré : {antecedent['libelle']}.")
    return _retour(sejour_id, "antecedents")


@routeur.post("/antecedent/{antecedent_id}/precision", dependencies=[session.Protege])
def preciser_antecedent(request: Request, antecedent_id: str, sejour_id: str = Form(...),
                        precision: str = Form(""), compte: dict = Redacteur):
    """« Diabète » → « Diabète (sous insuline) » sur la feuille."""
    antecedent = _antecedent_du_sejour(request, antecedent_id, sejour_id)
    if antecedent is None:
        return _introuvable(request, compte)
    sejours_service.preciser_antecedent(session.base(request), antecedent_id,
                                        precision.strip() or None, utilisateur_id=compte["id"])
    return _retour(sejour_id, "antecedents")


@routeur.post("/sejour/{sejour_id}/transferer", dependencies=[session.Protege])
def transferer(request: Request, sejour_id: str, lit: int = Form(...), compte: dict = Redacteur):
    """Un transfert déplace le patient ; ce n'est pas une correction de saisie."""
    base = session.base(request)
    if _sejour(request, sejour_id) is None:
        return _introuvable(request, compte)
    from ....services import lits as lits_service

    if lit not in lits_service.lits_libres(base):
        session.annoncer(request, f"Le lit {lit} n'est pas libre.", "alerte")
        return _retour(sejour_id)
    sejours_service.changer_de_lit(base, sejour_id, lit, utilisateur_id=compte["id"])
    session.annoncer(request, f"Transféré vers le lit {lit}.")
    return _retour(sejour_id)


@routeur.post("/sejour/{sejour_id}/supprimer", dependencies=[session.Protege])
def supprimer_admission(request: Request, sejour_id: str, motif: str = Form(""),
                        confirmer: str = Form(""), compte: dict = Administrateur):
    """Une admission créée par erreur disparaît des lits et des statistiques ;
    la ligne reste en base avec son motif. Réservé à l'administrateur, motif
    exigé, confirmation cochée."""
    if _sejour(request, sejour_id) is None:
        return _introuvable(request, compte)
    if not motif.strip() or confirmer != "1":
        session.annoncer(request, "Indiquer le motif et cocher la confirmation avant de supprimer.",
                         "alerte")
        return _retour(sejour_id, "supprimer")
    try:
        sejours_service.supprimer_admission(session.base(request), sejour_id, motif=motif.strip(),
                                            utilisateur_id=compte["id"])
    except ValueError as exc:
        session.annoncer(request, str(exc), "alerte")
        return _retour(sejour_id, "supprimer")
    session.annoncer(request, "Admission supprimée.")
    return RedirectResponse("/lits", status_code=303)
