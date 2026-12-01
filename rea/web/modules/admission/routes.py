"""Admettre un patient dans un lit libre, et corriger une admission (SPEC §4.1).

L'admission entière — patient, séjour, motifs, protocoles — s'écrit d'un seul
tenant : une erreur au milieu ne laisse plus un patient sans séjour.
"""

from __future__ import annotations

from datetime import datetime, time

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from starlette.datastructures import FormData

from ....models import coherence
from ....services import lits as lits_service
from ....services import protocoles as protocoles_service
from ....services import sejours as sejours_service
from ... import formulaires as f
from ... import session
from ...controle import Verdict, controler
from ...gabarits import rendre
from ..dossier import vue as dossier_vue
from . import vue

routeur = APIRouter()

Lecteur = Depends(session.exiger("dossier_lire"))
Redacteur = Depends(session.exiger("dossier_ecrire"))
Formulaire = Depends(f.lire)


def _formulaire(request: Request, compte: dict, *, mode: str, valeurs: dict,
                lit: int | None = None, sejour: dict | None = None, erreur: str | None = None,
                verdict: Verdict | None = None, statut: int = 200):
    proposes = vue.protocoles_proposes(
        traumatique=valeurs.get("traumatique") == "1", regions=sorted(valeurs.get("regions", ())),
        motif_principal=valeurs.get("motif_principal") or None,
        motifs_associes=sorted(valeurs.get("motifs_associes", ()))) if mode == "creation" else []
    return rendre(request, "admission/formulaire.html", {
        "mode": mode, "lit": lit, "sejour": sejour, "v": valeurs, "o": vue.options(),
        "erreur": erreur, "verdict": verdict, "protocoles": proposes,
        "coches": valeurs.get("protocoles", set()),
    }, statut=statut, compte=compte)


@routeur.get("/admission")
def nouvelle_admission(request: Request, lit: int, compte: dict = Redacteur):
    if lit not in lits_service.lits_libres(session.base(request)):
        session.annoncer(request, f"Le lit {lit} n'est pas libre.", "alerte")
        return RedirectResponse("/lits", status_code=303)
    return _formulaire(request, compte, mode="creation", valeurs=vue.valeurs_neuves(), lit=lit)


@routeur.post("/admission", dependencies=[session.Protege])
def admettre(request: Request, formulaire: FormData = Formulaire, compte: dict = Redacteur):
    base = session.base(request)
    valeurs = vue.valeurs_envoyees(formulaire)
    try:
        lit = int(f.texte(formulaire, "lit"))
    except ValueError:
        return RedirectResponse("/lits", status_code=303)

    def refuser(message: str, verdict: Verdict | None = None):
        return _formulaire(request, compte, mode="creation", valeurs=valeurs, lit=lit,
                           erreur=message, verdict=verdict, statut=400)

    if lit not in lits_service.lits_libres(base):
        return refuser(f"Le lit {lit} n'est plus libre : un autre poste vient d'y admettre "
                       "un patient.")
    try:
        a = vue.lire(formulaire, creation=True)
    except f.Illisible as exc:
        return refuser(str(exc))
    if not a["non_identifie"] and not a["matricule"]:
        return refuser("Le matricule est obligatoire.")
    verdict = controler(
        request, coherence.verifier_sejour(date_admission=a["date_admission"],
                                           date_naissance=a["date_naissance"]),
        forcer=f.coche(formulaire, "forcer"), cible="sejour", ligne_id=None,
        utilisateur_id=compte["id"])
    if not verdict.enregistrer:
        return refuser("Vérifier avant d'enregistrer :", verdict)

    proposes = {p.code: p for p in vue.protocoles_proposes(
        traumatique=a["traumatique"], regions=a["regions"],
        motif_principal=a["motif_principal"], motifs_associes=a["motifs_associes"])}
    choisis = [proposes[c] for c in f.plusieurs(formulaire, "protocole") if c in proposes]
    uid = compte["id"]
    with base.transaction():
        matricule = (sejours_service.prochain_matricule_non_identifie(base)
                     if a["non_identifie"] else a["matricule"])
        pid = sejours_service.creer_patient(
            base, matricule=matricule, nom_affichage=a["nom"] or "Non identifié",
            date_naissance=a["date_naissance"].isoformat() if a["date_naissance"] else None,
            sexe=a["sexe"], groupe_sanguin=a["groupe"], non_identifie=a["non_identifie"],
            utilisateur_id=uid)
        sid = sejours_service.creer_sejour(
            base, patient_id=pid,
            date_admission=datetime.combine(a["date_admission"], time.min).isoformat(),
            heure_admission=a["heure_admission"], lit_admission=lit,
            provenance_type=a["provenance"], provenance_detail=a["provenance_detail"],
            est_readmission=a["readmission"], motif_readmission=a["motif_readmission"],
            traumatique=a["traumatique"], mecanisme=a["mecanisme"],
            mecanisme_detail=a["mecanisme_detail"], poids_kg=a["poids"], taille_cm=a["taille"],
            creatinine_base=a["creatinine"], glasgow_initial=a["glasgow"],
            type_admission=a["type_admission"], maladie_chronique_igs2=a["maladie_chronique"],
            utilisateur_id=uid)
        if a["traumatique"] and a["regions"]:
            sejours_service.definir_regions_traumatiques(
                base, sid, a["regions"], precisions=a["precisions"], utilisateur_id=uid)
        if a["motif_principal"] or a["motifs_associes"]:
            sejours_service.definir_motifs(
                base, sid, motif_principal=a["motif_principal"],
                motifs_associes=a["motifs_associes"], utilisateur_id=uid)
        if choisis:
            # Jamais appliqué tout seul (règle de sécurité 1) : chaque ligne
            # posée reste une ligne de prescription ordinaire.
            protocoles_service.appliquer(base, sid, choisis,
                                         date_debut=a["date_admission"].isoformat(),
                                         utilisateur_id=uid)
    session.annoncer(request, f"Séjour créé — lit {lit}.")
    return RedirectResponse(f"/sejour/{sid}/identite", status_code=303)


@routeur.get("/admission/protocoles", response_class=HTMLResponse)
def protocoles(request: Request, compte: dict = Lecteur):
    """Les protocoles proposés pour les motifs cochés, à mesure qu'on coche."""
    q = request.query_params
    tous = vue.protocoles_proposes(
        traumatique=q.get("traumatique") == "1", regions=q.getlist("region"),
        motif_principal=q.get("motif_principal") or None,
        motifs_associes=q.getlist("motif_associe"))
    return rendre(request, "admission/_protocoles.html",
                  {"protocoles": tous, "coches": set(q.getlist("protocole"))}, compte=compte)


@routeur.get("/sejour/{sejour_id}/admission/modifier")
def corriger(request: Request, sejour_id: str, compte: dict = Redacteur):
    base = session.base(request)
    dossier = dossier_vue.entete(base, sejour_id)
    if dossier is None:
        return rendre(request, "erreur.html", {"titre": "Introuvable",
                      "texte": "Ce séjour n'existe pas."}, statut=404, compte=compte)
    return _formulaire(request, compte, mode="modification", sejour=dossier["sejour"],
                       valeurs=vue.valeurs_du_sejour(base, dossier["sejour"]))


@routeur.post("/sejour/{sejour_id}/admission/modifier", dependencies=[session.Protege])
def enregistrer_corrections(request: Request, sejour_id: str, formulaire: FormData = Formulaire,
                            compte: dict = Redacteur):
    """Une erreur de saisie ou un complément appris après coup : les mêmes
    lignes sont mises à jour, tracées au journal. Le lit ne change pas ici —
    c'est un transfert."""
    base = session.base(request)
    dossier = dossier_vue.entete(base, sejour_id)
    if dossier is None:
        return rendre(request, "erreur.html", {"titre": "Introuvable",
                      "texte": "Ce séjour n'existe pas."}, statut=404, compte=compte)
    sejour = dossier["sejour"]
    valeurs = vue.valeurs_envoyees(formulaire)

    def refuser(message: str, verdict: Verdict | None = None):
        return _formulaire(request, compte, mode="modification", sejour=sejour, valeurs=valeurs,
                           erreur=message, verdict=verdict, statut=400)

    try:
        a = vue.lire(formulaire, creation=False)
    except f.Illisible as exc:
        return refuser(str(exc))
    if not a["matricule"]:
        return refuser("Le matricule est obligatoire.")
    verdict = controler(
        request, coherence.verifier_sejour(date_admission=a["date_admission"],
                                           date_naissance=a["date_naissance"]),
        forcer=f.coche(formulaire, "forcer"), cible="sejour", ligne_id=sejour_id,
        utilisateur_id=compte["id"])
    if not verdict.enregistrer:
        return refuser("Vérifier avant d'enregistrer :", verdict)
    with base.transaction():
        sejours_service.modifier_identite(
            base, sejour["patient_id"], matricule=a["matricule"],
            nom_affichage=a["nom"] or "Non identifié",
            date_naissance=a["date_naissance"].isoformat() if a["date_naissance"] else None,
            sexe=a["sexe"], groupe_sanguin=a["groupe"], utilisateur_id=compte["id"])
        sejours_service.modifier_admission(
            base, sejour_id,
            date_admission=datetime.combine(a["date_admission"], time.min).isoformat(),
            heure_admission=a["heure_admission"],
            provenance_type=a["provenance"], provenance_detail=a["provenance_detail"],
            poids_kg=a["poids"], taille_cm=a["taille"], creatinine_base=a["creatinine"],
            type_admission=a["type_admission"], maladie_chronique_igs2=a["maladie_chronique"],
            glasgow_initial=a["glasgow"], traumatique=a["traumatique"],
            regions_traumatiques_choisies=a["regions"],
            regions_traumatiques_precisions=a["precisions"],
            mecanisme=a["mecanisme"], mecanisme_detail=a["mecanisme_detail"],
            motif_principal=a["motif_principal"], motifs_associes=a["motifs_associes"],
            utilisateur_id=compte["id"])
    session.annoncer(request, "Admission modifiée.")
    return RedirectResponse(f"/sejour/{sejour_id}/identite", status_code=303)
