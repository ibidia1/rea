"""L'onglet Évolution (SPEC §8).

Règles reprises de `rea/ui/evolution.py` : l'écran s'ouvre sur la dernière
journée close ; les rappels proposent, ne prescrivent pas (un protocole
signé s'ajoute d'un clic, sans dose) ; deux internes qui enregistrent la
même journée ne s'écrasent pas — le second est refusé, et ce qu'il a tapé
lui revient à l'écran.
"""

from __future__ import annotations

from datetime import date
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Request
from fastapi.responses import RedirectResponse
from starlette.datastructures import FormData

from .... import config, listes, protocoles
from ....database import ConflitDeVersion
from ....models import prescription as dom
from ....services import avis as avis_service
from ....services import evolution as evolution_service
from ....services import protocoles as protocoles_service
from ....services import scores as scores_service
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


def _jour(valeur: str | None) -> str:
    return (f.jour(valeur) or dom.dernier_jour_clos()).isoformat()


def _retour(sejour_id: str, jour: str, ancre: str = "") -> RedirectResponse:
    return RedirectResponse(f"/sejour/{sejour_id}/evolution?{urlencode({'jour': jour})}"
                            + (f"#{ancre}" if ancre else ""), status_code=303)


def _page(request: Request, compte: dict, sejour_id: str, jour: str, *,
          valeurs: dict | None = None, erreur: str | None = None, statut: int = 200):
    base = session.base(request)
    dossier = dossier_vue.entete(base, sejour_id, jour)
    if dossier is None:
        return _introuvable(request, compte)
    sejour = dossier["sejour"]
    q = request.query_params
    if session.peut(compte, "dossier_ecrire"):
        # Le score du jour laisse une trace datée pour la recherche (bloc 9).
        scores_service.historiser(base, sejour_id, jour, utilisateur_id=compte["id"])
    entree = evolution_service.journee(base, sejour_id, jour)
    try:
        lactate = f.nombre(q, "lactate", "Lactate")
    except f.Illisible:
        lactate = None
    return rendre(request, "evolution/evolution.html", {
        "dossier": dossier, "onglet": "evolution", "jour": jour,
        "close": dom.journee_close(jour), "dernier_clos": dom.dernier_jour_clos().isoformat(),
        "heure_journee": config.HEURE_DEBUT_JOURNEE,
        "rappels": vue.rappels(base, sejour_id, jour),
        "scores": vue.scores(base, sejour_id, jour),
        "definitions": vue.definitions(base, sejour_id, jour, infection=bool(q.get("infection")),
                                       vaso=bool(q.get("vaso")), hypotension=bool(q.get("hypotension")),
                                       lactate=lactate),
        "sepsis": {"infection": bool(q.get("infection")), "vaso": bool(q.get("vaso")),
                   "hypotension": bool(q.get("hypotension")), "lactate": q.get("lactate", "")},
        "plans": vue.plans(base, sejour, jour, valeurs),
        "bilan": vue.bilan_hydrique(base, sejour, jour),
        "conduite": valeurs.get("conduite", "") if valeurs is not None else ((entree or {}).get("conduite") or ""),
        # « version_journee » et non « version » : ce nom-là est le numéro
        # du logiciel, affiché en pied de page.
        "version_journee": valeurs.get("version", "") if valeurs is not None
        else (str(entree["version"]) if entree else "nouvelle"),
        "escarres": vue.escarres(base, sejour_id, jour),
        "avis": vue.avis(base, sejour_id),
        "compte_rendu": evolution_service.texte_genere(base, sejour_id, jour),
        "erreur": erreur,
    }, statut=statut, compte=compte)


@routeur.get("/sejour/{sejour_id}/evolution")
def evolution(request: Request, sejour_id: str, jour: str | None = None, compte: dict = Lecteur):
    return _page(request, compte, sejour_id, _jour(jour))


def _lire_elements(formulaire, base, sejour_id: str, jour: str) -> dict:
    elements: dict = {}
    for plan in evolution_service.PLANS:
        for cle, libelle, _u, type_, _p in listes.ELEMENTS_PLAN.get(plan.replace("plan_", ""), ()):
            if type_ == "nombre":
                elements[cle] = f.nombre(formulaire, f"e_{cle}", libelle)
            else:
                choix = f.texte(formulaire, f"e_{cle}")
                permis = {c for c, _l in vue._options(type_)}
                elements[cle] = (choix or None) if choix in permis else None
    for d in evolution_service.drains_du_jour(base, sejour_id, jour):
        elements[d["cle"]] = f.nombre(formulaire, f"e_{d['cle']}", d["libelle"])
    return elements


@routeur.post("/sejour/{sejour_id}/evolution", dependencies=[session.Protege])
def enregistrer(request: Request, sejour_id: str, formulaire: FormData = Formulaire,
                compte: dict = Redacteur):
    base = session.base(request)
    jour = _jour(f.texte(formulaire, "jour"))
    if dossier_vue.entete(base, sejour_id) is None:
        return _introuvable(request, compte)
    valeurs = {k: str(v) for k, v in formulaire.multi_items()}
    try:
        elements = _lire_elements(formulaire, base, sejour_id, jour)
    except f.Illisible as exc:
        return _page(request, compte, sejour_id, jour, valeurs=valeurs, erreur=str(exc), statut=400)
    version = f.texte(formulaire, "version")
    conflit = ("Quelqu'un d'autre a enregistré cette évolution pendant que vous la "
               "remplissiez. Rien n'a été écrasé : relisez ce qui est enregistré (rouvrir le "
               "jour), puis reportez vos ajouts — ce que vous aviez tapé est ci-dessous.")
    if version == "nouvelle" and evolution_service.journee(base, sejour_id, jour) is not None:
        return _page(request, compte, sejour_id, jour, valeurs=valeurs, erreur=conflit, statut=409)
    try:
        evolution_service.enregistrer_journee(
            base, sejour_id, jour, elements=elements,
            textes={**{p: f.texte(formulaire, f"t_{p}") for p in evolution_service.PLANS},
                    "conduite": f.texte(formulaire, "conduite")},
            version_attendue=int(version) if version.isdigit() else None,
            utilisateur_id=compte["id"])
    except ConflitDeVersion:
        return _page(request, compte, sejour_id, jour, valeurs=valeurs, erreur=conflit, statut=409)
    session.annoncer(request, f"Évolution du {date.fromisoformat(jour):%d/%m} enregistrée.")
    return _retour(sejour_id, jour)


@routeur.post("/sejour/{sejour_id}/evolution/protocole", dependencies=[session.Protege])
def appliquer_protocole(request: Request, sejour_id: str, formulaire: FormData = Formulaire,
                        compte: dict = Redacteur):
    """Proposé par un rappel, jamais appliqué seul (SPEC §4.5) : les lignes
    posées sont des lignes ordinaires, sans dose (SPEC §3.1)."""
    base = session.base(request)
    jour = _jour(f.texte(formulaire, "jour"))
    if dossier_vue.entete(base, sejour_id) is None:
        return _introuvable(request, compte)
    regle, code = f.texte(formulaire, "regle"), f.texte(formulaire, "protocole")
    proposes = {p.code: p for p in protocoles.protocoles_pour_regle(regle)}
    if code not in proposes:
        session.annoncer(request, "Ce protocole n'est pas proposé pour ce rappel.", "alerte")
        return _retour(sejour_id, jour)
    posees = protocoles_service.appliquer(base, sejour_id, [proposes[code]], date_debut=jour,
                                          utilisateur_id=compte["id"])
    session.annoncer(request, f"{posees} ligne(s) ajoutée(s) au prescrit, sans dose — à compléter "
                              "et à signer dans l'onglet Prescrit.")
    return _retour(sejour_id, jour)


@routeur.post("/sejour/{sejour_id}/avis", dependencies=[session.Protege])
def ajouter_avis(request: Request, sejour_id: str, formulaire: FormData = Formulaire,
                 compte: dict = Redacteur):
    """Une consigne datée et signée, pas un commentaire : sa date est celle
    de l'avis, pas celle de la frappe."""
    base = session.base(request)
    jour = _jour(f.texte(formulaire, "jour"))
    if dossier_vue.entete(base, sejour_id) is None:
        return _introuvable(request, compte)
    specialite, texte = f.texte(formulaire, "specialite"), f.texte(formulaire, "texte")
    grade = f.texte(formulaire, "grade")
    if specialite not in listes.codes(listes.SPECIALITES_AVIS) or not texte:
        session.annoncer(request, "La spécialité et le texte de l'avis sont nécessaires.", "alerte")
        return _retour(sejour_id, jour, "avis")
    try:
        date_avis = f.date_saisie(formulaire, "date_avis", "Date de l'avis")
    except f.Illisible as exc:
        session.annoncer(request, str(exc), "alerte")
        return _retour(sejour_id, jour, "avis")
    avis_service.demander(base, sejour_id=sejour_id, specialite=specialite, texte=texte,
                          date_avis=date_avis.isoformat(), nom=f.texte(formulaire, "nom") or None,
                          grade=grade if grade in listes.codes(listes.GRADES_AVIS) else None,
                          utilisateur_id=compte["id"])
    session.annoncer(request, "Avis ajouté.")
    return _retour(sejour_id, jour, "avis")


@routeur.post("/sejour/{sejour_id}/avis/{avis_id}/supprimer", dependencies=[session.Protege])
def retirer_avis(request: Request, sejour_id: str, avis_id: str, formulaire: FormData = Formulaire,
                 compte: dict = Redacteur):
    base = session.base(request)
    if not any(a["id"] == avis_id for a in avis_service.du_sejour(base, sejour_id)):
        return _introuvable(request, compte, "Cet avis")
    avis_service.supprimer(base, avis_id, utilisateur_id=compte["id"])
    session.annoncer(request, "Avis retiré.")
    return _retour(sejour_id, _jour(f.texte(formulaire, "jour")), "avis")


@routeur.post("/sejour/{sejour_id}/escarres", dependencies=[session.Protege])
def ajouter_escarre(request: Request, sejour_id: str, formulaire: FormData = Formulaire,
                    compte: dict = Redacteur):
    base = session.base(request)
    jour = _jour(f.texte(formulaire, "jour"))
    if dossier_vue.entete(base, sejour_id) is None:
        return _introuvable(request, compte)
    localisation = f.texte(formulaire, "localisation")
    grades = {str(g): g for g, _l in listes.GRADES_ESCARRE}
    if localisation not in listes.LOCALISATIONS_ESCARRE or f.texte(formulaire, "grade") not in grades:
        session.annoncer(request, "Choisir la localisation et le grade.", "alerte")
        return _retour(sejour_id, jour, "escarres")
    evolution_service.ajouter_escarre(base, sejour_id=sejour_id, localisation=localisation,
                                      grade=grades[f.texte(formulaire, "grade")], date_constat=jour,
                                      utilisateur_id=compte["id"])
    session.annoncer(request, "Escarre ajoutée.")
    return _retour(sejour_id, jour, "escarres")


@routeur.post("/sejour/{sejour_id}/escarres/{escarre_id}/guerie", dependencies=[session.Protege])
def escarre_guerie(request: Request, sejour_id: str, escarre_id: str,
                   formulaire: FormData = Formulaire, compte: dict = Redacteur):
    base = session.base(request)
    jour = _jour(f.texte(formulaire, "jour"))
    if not any(e["id"] == escarre_id for e in evolution_service.escarres(base, sejour_id)):
        return _introuvable(request, compte, "Cette escarre")
    evolution_service.modifier_escarre(base, escarre_id, {"date_guerison": jour},
                                       utilisateur_id=compte["id"])
    session.annoncer(request, "Escarre notée guérie.")
    return _retour(sejour_id, jour, "escarres")
