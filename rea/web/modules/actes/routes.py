"""Dispositifs, explorations et actes (SPEC §6).

Règles reprises de `rea/ui/actes.py` : un retrait porte sa date et, si le
type en déclare, son motif (une extubation accidentelle est un événement à
compter) ; une canule posée chez un patient intubé propose de clore
l'intubation dans le même geste ; les dates impossibles se confirment et se
journalisent.
"""

from __future__ import annotations

from datetime import date, datetime
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse
from starlette.datastructures import FormData

from .... import listes
from ....models import coherence
from ....models import dispositifs as dom_dispositifs
from ....services import dispositifs as dispositifs_service
from ....services import explorations as explorations_service
from ... import formulaires as f
from ... import session
from ...controle import controler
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
    return RedirectResponse(f"/sejour/{sejour_id}/actes" + (f"?{requete}" if requete else "")
                            + (f"#{ancre}" if ancre else ""), status_code=303)


def _page(request: Request, compte: dict, sejour_id: str, *, pose: str | None = None,
          exploration: str | None = None, cinetique: str | None = None,
          erreur: str | None = None, zone: str = "", verdict=None, valeurs: dict | None = None,
          statut: int = 200):
    base = session.base(request)
    dossier = dossier_vue.entete(base, sejour_id)
    if dossier is None:
        return _introuvable(request, compte)
    return rendre(request, "actes/actes.html", {
        "dossier": dossier, "onglet": "actes",
        "a": vue.actes(base, dossier["sejour"], type_pose=pose, type_exploration=exploration,
                       cinetique=cinetique),
        "aujourdhui": date.today().strftime("%d/%m/%Y"),
        "maintenant": datetime.now().strftime("%H:%M"),
        "erreur": erreur, "zone": zone, "verdict": verdict, "v": valeurs or {},
    }, statut=statut, compte=compte)


@routeur.get("/sejour/{sejour_id}/actes")
def actes(request: Request, sejour_id: str, pose: str | None = None,
          exploration: str | None = None, cinetique: str | None = None, compte: dict = Lecteur):
    return _page(request, compte, sejour_id, pose=pose, exploration=exploration,
                 cinetique=cinetique)


def _dispositif(request: Request, dispositif_id: str) -> tuple[dict | None, dict | None]:
    base = session.base(request)
    ligne = dispositifs_service.dispositif(base, dispositif_id)
    if ligne is None:
        return None, None
    dossier = dossier_vue.entete(base, ligne["sejour_id"])
    return ligne, (dossier["sejour"] if dossier else None)


@routeur.post("/dispositif/{dispositif_id}/retirer", dependencies=[session.Protege])
def retirer(request: Request, dispositif_id: str, formulaire: FormData = Formulaire,
            compte: dict = Redacteur):
    ligne, sejour = _dispositif(request, dispositif_id)
    if ligne is None or sejour is None:
        return _introuvable(request, compte, "Ce dispositif")
    try:
        date_retrait = f.date_saisie(formulaire, "date_retrait", "Date du retrait")
    except f.Illisible as exc:
        session.annoncer(request, str(exc), "alerte")
        return _retour(sejour["id"])
    motifs = dict(listes.TYPES_DISPOSITIF.get(ligne["type"], {}).get("motifs_retrait") or [])
    motif = f.texte(formulaire, "motif_retrait") or None
    if motifs and motif not in motifs:
        session.annoncer(request, "Choisir le motif du retrait.", "alerte")
        return _retour(sejour["id"])
    verdict = controler(
        request, coherence.verifier_dispositif(date_pose=ligne["date_pose"],
                                               date_retrait=date_retrait,
                                               date_admission=sejour["date_admission"]),
        forcer=f.coche(formulaire, "forcer"), cible="dispositif", ligne_id=dispositif_id,
        utilisateur_id=compte["id"])
    if not verdict.enregistrer:
        return _page(request, compte, sejour["id"], erreur="Vérifier avant d'enregistrer :",
                     zone=f"retrait-{dispositif_id}", verdict=verdict,
                     valeurs={"date_retrait": f.texte(formulaire, "date_retrait"),
                              "motif_retrait": motif or ""}, statut=400)
    dispositifs_service.retirer(session.base(request), dispositif_id,
                                date_retrait=date_retrait.isoformat(), motif_retrait=motif,
                                utilisateur_id=compte["id"])
    session.annoncer(request, f"Retrait noté le {date_retrait:%d/%m}.")
    return _retour(sejour["id"])


@routeur.post("/dispositif/{dispositif_id}/vitesse", dependencies=[session.Protege])
def regler_vitesse(request: Request, dispositif_id: str, formulaire: FormData = Formulaire,
                   compte: dict = Redacteur):
    """L'allègement quotidien d'une sédation se fait en descendant : la vitesse
    réglée ici part au bloc P.S.E. de la feuille, horodatée."""
    ligne, sejour = _dispositif(request, dispositif_id)
    if ligne is None or sejour is None:
        return _introuvable(request, compte, "Ce dispositif")
    try:
        vitesse = f.nombre(formulaire, "vitesse", "Vitesse")
    except f.Illisible as exc:
        session.annoncer(request, str(exc), "alerte")
        return _retour(sejour["id"])
    if vitesse is None:
        session.annoncer(request, "Indiquer la vitesse en cc/h.", "alerte")
        return _retour(sejour["id"])
    dispositifs_service.regler_vitesse(session.base(request), dispositif_id,
                                       date_heure=datetime.now().isoformat(timespec="minutes"),
                                       vitesse=vitesse, utilisateur_id=compte["id"])
    session.annoncer(request, "Vitesse réglée.")
    return _retour(sejour["id"])


@routeur.post("/sejour/{sejour_id}/relais-tracheotomie", dependencies=[session.Protege])
def relais_tracheotomie(request: Request, sejour_id: str, compte: dict = Redacteur):
    """Le geste qui éteint le rappel « retirer l'intubation »."""
    base = session.base(request)
    if dossier_vue.entete(base, sejour_id) is None:
        return _introuvable(request, compte)
    etats = dispositifs_service.etats(base, sejour_id)
    intubation = dom_dispositifs.intubation_a_retirer(etats)
    canule = next((e for e in etats if e.en_place and e.type == "tracheotomie"), None)
    if intubation is not None and canule is not None:
        dispositifs_service.retirer(base, intubation.id, date_retrait=canule.date_pose,
                                    motif_retrait=dom_dispositifs.RELAIS_TRACHEOTOMIE,
                                    utilisateur_id=compte["id"])
        session.annoncer(request, "Intubation retirée (relais par trachéotomie).")
    return _retour(sejour_id)


@routeur.post("/sejour/{sejour_id}/dispositifs", dependencies=[session.Protege])
def poser(request: Request, sejour_id: str, formulaire: FormData = Formulaire,
          compte: dict = Redacteur):
    base = session.base(request)
    dossier = dossier_vue.entete(base, sejour_id)
    if dossier is None:
        return _introuvable(request, compte)
    sejour = dossier["sejour"]
    type_ = f.texte(formulaire, "type")
    if type_ not in listes.TYPES_DISPOSITIF:
        return _retour(sejour_id)
    config = listes.TYPES_DISPOSITIF[type_]
    valeurs = {k: str(v) for k, v in formulaire.multi_items()}

    def refuser(message, verdict=None):
        return _page(request, compte, sejour_id, pose=type_, erreur=message, zone="pose",
                     verdict=verdict, valeurs=valeurs, statut=400)

    try:
        date_pose = f.date_saisie(formulaire, "date_pose", "Date de pose")
        details: dict = {}
        for champ in config["champs"]:
            libelle = listes.CHAMPS_DISPOSITIF[champ][0]
            if champ == "nature_drain":
                # Une liste, mais ouverte : « Autre » demande une précision.
                nature = f.texte(formulaire, "nature_drain")
                precision = f.texte(formulaire, "nature_precision")
                if nature == "autre" and not precision:
                    raise f.Illisible("Nature du drain « Autre » : la préciser.")
                nom = listes.libelle(listes.NATURES_DRAIN, nature) if nature and nature != "autre" else ""
                details[champ] = f"{nom} — {precision}" if nom and precision else (nom or precision)
            elif champ in ("molecules", "technique"):
                details[champ] = f.texte(formulaire, champ)
            else:
                details[champ] = f.nombre(formulaire, champ, libelle)
    except f.Illisible as exc:
        return refuser(str(exc))
    site = f.texte(formulaire, "site") or None
    if site and site not in config["sites"]:
        return refuser("Site inconnu pour ce dispositif.")
    verdict = controler(
        request, coherence.verifier_dispositif(date_pose=date_pose,
                                               date_admission=sejour["date_admission"]),
        forcer=f.coche(formulaire, "forcer"), cible="dispositif", ligne_id=sejour_id,
        utilisateur_id=compte["id"])
    if not verdict.enregistrer:
        return refuser("Vérifier avant d'enregistrer :", verdict)
    relais = None
    if type_ == "tracheotomie" and f.coche(formulaire, "relais"):
        relais = next((e for e in dispositifs_service.etats(base, sejour_id)
                       if e.en_place and e.type == "intubation"), None)
    with base.transaction():
        dispositifs_service.poser(base, sejour_id=sejour_id, type_=type_,
                                  date_pose=date_pose.isoformat(), site=site,
                                  details={k: v for k, v in details.items() if v},
                                  commentaire=f.texte(formulaire, "commentaire") or None,
                                  utilisateur_id=compte["id"])
        if relais is not None:
            dispositifs_service.retirer(base, relais.id, date_retrait=date_pose.isoformat(),
                                        motif_retrait=dom_dispositifs.RELAIS_TRACHEOTOMIE,
                                        utilisateur_id=compte["id"])
    session.annoncer(request, f"{listes.libelle_dispositif(type_)} : posé le {date_pose:%d/%m}.")
    return _retour(sejour_id)


@routeur.post("/sejour/{sejour_id}/explorations", dependencies=[session.Protege])
def ajouter_exploration(request: Request, sejour_id: str, formulaire: FormData = Formulaire,
                        compte: dict = Redacteur):
    """Un acte fait à 3 h et saisi à la relève appartient à la nuit : la date
    et l'heure se choisissent."""
    base = session.base(request)
    if dossier_vue.entete(base, sejour_id) is None:
        return _introuvable(request, compte)
    type_ = f.texte(formulaire, "type")
    if type_ not in listes.TYPES_EXPLORATION:
        return _retour(sejour_id)
    valeurs_form = {k: str(v) for k, v in formulaire.multi_items()}
    try:
        jour = f.date_saisie(formulaire, "date", "Date de l'acte")
        heure = f.heure_saisie(formulaire, "heure", "Heure", obligatoire=True)
        valeurs: dict = {}
        for champ in listes.champs_exploration(type_):
            cle = champ["cle"]
            if champ["type"] == "nombre":
                valeurs[cle] = f.nombre(formulaire, f"v_{cle}", champ["libelle"])
            elif champ["type"] == "liste":
                choix = f.texte(formulaire, f"v_{cle}")
                valeurs[cle] = choix if choix in champ["options"] else None
            elif champ["type"] == "trois_etats":
                choix = f.texte(formulaire, f"v_{cle}")
                valeurs[cle] = choix if choix in ("Présent", "Absent", "Non renseigné") else None
            else:
                valeurs[cle] = f.texte(formulaire, f"v_{cle}")
    except f.Illisible as exc:
        return _page(request, compte, sejour_id, exploration=type_, erreur=str(exc),
                     zone="exploration", valeurs=valeurs_form, statut=400)
    explorations_service.enregistrer(
        base, sejour_id=sejour_id, date_heure=f"{jour.isoformat()}T{heure}", type_=type_,
        valeurs={k: v for k, v in valeurs.items() if v not in (None, "")},
        conclusion=f.texte(formulaire, "conclusion") or None,
        operateur=f.texte(formulaire, "operateur") or None, utilisateur_id=compte["id"])
    session.annoncer(request, f"{listes.TYPES_EXPLORATION[type_]['libelle']} enregistré(e).")
    return _retour(sejour_id, exploration=type_)
