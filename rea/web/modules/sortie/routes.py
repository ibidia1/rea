"""L'onglet Sortie (SPEC §4.7) et le devenir à J28 (SPEC §9.2).

Règles reprises de `rea/ui/sortie.py` : jour et heure choisis (une faute de
frappe ne fait plus planter l'écran), une sortie avant l'admission se
confirme et se journalise ; le devenir à J28 est affiché quand on le sait,
demandé quand on ne le sait pas.
"""

from __future__ import annotations

from datetime import date, datetime

from fastapi import APIRouter, Depends, Request
from fastapi.responses import RedirectResponse
from starlette.datastructures import FormData

from .... import listes
from ....models import coherence
from ....models import devenir as dom_devenir
from ....services import sejours as sejours_service
from ... import formulaires as f
from ... import session
from ...controle import controler
from ...gabarits import rendre
from ..dossier import vue as dossier_vue

routeur = APIRouter()

Lecteur = Depends(session.exiger("dossier_lire"))
Redacteur = Depends(session.exiger("dossier_ecrire"))
#: Annuler une sortie : un geste de senior. Le droit « protocoles » est celui
#: des seniors (et de l'administrateur) dans `referentiels/roles.json`.
Senior = Depends(session.exiger("protocoles"))
Formulaire = Depends(f.lire)

LIBELLES_J28 = {"vivant": "Vivant à J28", "decede": "Décédé avant J28",
                "perdu_de_vue": "Perdu de vue"}


def _introuvable(request: Request, compte: dict):
    return rendre(request, "erreur.html", {"titre": "Introuvable",
                  "texte": "Ce séjour n'existe pas, ou a été supprimé."}, statut=404, compte=compte)


def _page(request: Request, compte: dict, sejour_id: str, *, valeurs: dict | None = None,
          erreur: str | None = None, verdict=None, statut: int = 200):
    base = session.base(request)
    dossier = dossier_vue.entete(base, sejour_id)
    if dossier is None:
        return _introuvable(request, compte)
    sejour = dossier["sejour"]
    maintenant = datetime.now()
    statut_j28 = dom_devenir.statut_j28(sejour)
    return rendre(request, "sortie/sortie.html", {
        "dossier": dossier, "onglet": "sortie", "sejour": sejour,
        "v": valeurs or {"jour": maintenant.strftime("%d/%m/%Y"), "heure": maintenant.strftime("%H:%M")},
        "modes": [(c, listes.libelle(listes.MODES_SORTIE, c)) for c in listes.codes(listes.MODES_SORTIE)],
        "complications": [(c, listes.libelle(listes.TROIS_ETATS, c)) for c in listes.codes(listes.TROIS_ETATS)],
        "j28": {"saisi": sejour.get("statut_j28"), "date": sejour.get("date_statut_j28"),
                "deduit": statut_j28, "a_relancer": dom_devenir.a_relancer(sejour),
                "libelles": LIBELLES_J28},
        "compte_rendu": sejours_service.compte_rendu_sortie(base, sejour_id)
        if sejour.get("date_sortie") else "",
        "aujourdhui": date.today().strftime("%d/%m/%Y"),
        "erreur": erreur, "verdict": verdict,
    }, statut=statut, compte=compte)


@routeur.get("/sejour/{sejour_id}/sortie")
def sortie(request: Request, sejour_id: str, compte: dict = Lecteur):
    return _page(request, compte, sejour_id)


@routeur.post("/sejour/{sejour_id}/sortie", dependencies=[session.Protege])
def cloturer(request: Request, sejour_id: str, formulaire: FormData = Formulaire,
             compte: dict = Redacteur):
    base = session.base(request)
    dossier = dossier_vue.entete(base, sejour_id)
    if dossier is None:
        return _introuvable(request, compte)
    sejour = dossier["sejour"]
    if sejour.get("date_sortie"):
        session.annoncer(request, "Ce séjour est déjà clôturé.", "info")
        return RedirectResponse(f"/sejour/{sejour_id}/sortie", status_code=303)
    valeurs = {k: str(v) for k, v in formulaire.multi_items()}

    def refuser(message, verdict=None):
        return _page(request, compte, sejour_id, valeurs=valeurs, erreur=message, verdict=verdict,
                     statut=400)

    mode = f.texte(formulaire, "mode_sortie")
    if mode not in listes.codes(listes.MODES_SORTIE):
        return refuser("Choisir le mode de sortie.")
    try:
        jour = f.date_saisie(formulaire, "jour", "Date de sortie")
        heure = f.heure_saisie(formulaire, "heure", "Heure de sortie", obligatoire=True)
    except f.Illisible as exc:
        return refuser(str(exc))
    date_heure = f"{jour.isoformat()}T{heure}"
    complication = f.texte(formulaire, "complication") or "non_renseigne"
    if complication not in listes.codes(listes.TROIS_ETATS):
        complication = "non_renseigne"
    verdict = controler(
        request, coherence.verifier_sejour(date_admission=sejour["date_admission"],
                                           date_sortie=date_heure,
                                           date_naissance=sejour.get("date_naissance")),
        forcer=f.coche(formulaire, "forcer"), cible="sejour", ligne_id=sejour_id,
        utilisateur_id=compte["id"])
    if not verdict.enregistrer:
        return refuser("Vérifier avant d'enregistrer :", verdict)
    sejours_service.cloturer_sejour(
        base, sejour_id, date_heure_sortie=date_heure, mode_sortie=mode,
        destination=f.texte(formulaire, "destination") or None,
        meme_etablissement=f.coche(formulaire, "meme_etablissement"),
        complication_statut=complication,
        complication_texte=(f.texte(formulaire, "complication_texte") or None)
        if complication == "presente" else None,
        ordonnance_sortie=f.texte(formulaire, "ordonnance") or None,
        consultation_externe=f.texte(formulaire, "consultation") or None,
        utilisateur_id=compte["id"])
    session.annoncer(request, f"Séjour clôturé le {jour:%d/%m/%Y} à {heure}.")
    return RedirectResponse(f"/sejour/{sejour_id}/sortie", status_code=303)


@routeur.post("/sejour/{sejour_id}/rouvrir", dependencies=[session.Protege])
def rouvrir(request: Request, sejour_id: str, formulaire: FormData = Formulaire,
            compte: dict = Senior):
    """Annuler une sortie faite par erreur : motif et confirmation exigés,
    et le lit ne doit pas avoir été repris."""
    motif = f.texte(formulaire, "motif") or ""
    if not motif or not f.coche(formulaire, "confirmer"):
        session.annoncer(request, "Indiquer le motif et cocher la confirmation avant d'annuler "
                                  "la sortie.", "alerte")
        return RedirectResponse(f"/sejour/{sejour_id}/sortie", status_code=303)
    try:
        sejours_service.rouvrir_sejour(session.base(request), sejour_id, motif=motif,
                                       utilisateur_id=compte["id"])
    except ValueError as exc:
        session.annoncer(request, str(exc), "alerte")
        return RedirectResponse(f"/sejour/{sejour_id}/sortie", status_code=303)
    session.annoncer(request, "Sortie annulée : le séjour est de nouveau en cours, dans son lit.")
    return RedirectResponse(f"/sejour/{sejour_id}/sortie", status_code=303)


@routeur.post("/sejour/{sejour_id}/j28", dependencies=[session.Protege])
def noter_j28(request: Request, sejour_id: str, formulaire: FormData = Formulaire,
              compte: dict = Redacteur):
    """Le devenir à J28 d'un patient sorti vivant avant J28 : un appel, un
    dossier du service d'aval — c'est ce qui rend la mortalité à J28
    calculable."""
    base = session.base(request)
    if dossier_vue.entete(base, sejour_id) is None:
        return _introuvable(request, compte)
    statut = f.texte(formulaire, "statut")
    try:
        quand = f.date_saisie(formulaire, "date", "Vérifié le")
    except f.Illisible as exc:
        session.annoncer(request, str(exc), "alerte")
        return RedirectResponse(f"/sejour/{sejour_id}/sortie", status_code=303)
    if statut not in LIBELLES_J28:
        session.annoncer(request, "Choisir le devenir à J28.", "alerte")
        return RedirectResponse(f"/sejour/{sejour_id}/sortie", status_code=303)
    sejours_service.noter_statut_j28(base, sejour_id, statut=statut, date_statut=quand.isoformat(),
                                     utilisateur_id=compte["id"])
    session.annoncer(request, f"Devenir à J28 noté : {LIBELLES_J28[statut]}.")
    retour = f.texte(formulaire, "retour")
    return RedirectResponse(retour if retour.startswith("/") and not retour.startswith("//")
                            else f"/sejour/{sejour_id}/sortie", status_code=303)
