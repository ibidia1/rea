"""La pancarte : la lire, prescrire, préparer et valider celle du lendemain,
l'imprimer.

Imprimer garde une copie figée de ce qui sort sur l'imprimante (SPEC §5) :
c'est elle qui fait foi, et c'est elle que `/impression/{id}` renvoie — pas
une feuille regénérée à partir de données qui ont bougé depuis.

Les règles de saisie sont celles de l'interface actuelle (`rea/ui/prescrit.py`),
reprises une à une.
"""

from __future__ import annotations

from datetime import date, timedelta
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from starlette.datastructures import FormData

from .... import listes
from ....models import coherence
from ....models import prescription as dom
from ....models.dates import lendemain
from ....services import dispositifs as dispositifs_service
from ....services import medicaments as medicaments_service
from ....services import pancarte as pancarte_service
from ....services import premieres_prises as premieres_service
from ....services import prescriptions as prescriptions_service
from ....services import vitesses as vitesses_service
from ... import formulaires as f
from ... import session
from ...controle import Verdict, controler
from ...gabarits import nombre, rendre
from ..dossier import vue as dossier_vue
from . import vue

routeur = APIRouter()

Lecteur = Depends(session.exiger("dossier_lire"))
Redacteur = Depends(session.exiger("dossier_ecrire"))
Formulaire = Depends(f.lire)


def _jour(valeur: str | None) -> str:
    """Le jour demandé — « 30/11/2026 » tel qu'on le tape, ou la forme ISO
    des liens — ou aujourd'hui si absent ou illisible."""
    return (f.jour(valeur) or date.today()).isoformat()


def _introuvable(request: Request, compte: dict, quoi: str = "Ce séjour"):
    return rendre(request, "erreur.html", {
        "titre": "Introuvable",
        "texte": f"{quoi} n'existe pas, ou a été supprimé.",
    }, statut=404, compte=compte)


def _url(sejour_id: str, jour: str, **extra) -> str:
    params = {"jour": jour, **{k: v for k, v in extra.items() if v}}
    return f"/sejour/{sejour_id}/prescrit?{urlencode(params)}"


def _retour(sejour_id: str, jour: str, ancre: str = "", **extra) -> RedirectResponse:
    return RedirectResponse(_url(sejour_id, jour, **extra) + (f"#{ancre}" if ancre else ""),
                            status_code=303)


def _page(request: Request, compte: dict, sejour_id: str, jour: str, *,
          voie: str | None = None, posologie_id: str | None = None,
          ajout: dict | None = None, erreur: str | None = None,
          verdict: Verdict | None = None, zone: str = "general", statut: int = 200):
    base = session.base(request)
    dossier = dossier_vue.entete(base, sejour_id, jour)
    if dossier is None:
        return _introuvable(request, compte)
    voie = voie if voie in listes.VOIES else listes.ORDRE_VOIES[0]
    posologie = None
    if posologie_id:
        ligne = prescriptions_service.ligne(base, posologie_id)
        if ligne and ligne["sejour_id"] == sejour_id:
            posologie = vue.posologie(base, ligne)
    j = date.fromisoformat(jour)
    return rendre(request, "prescrit/pancarte.html", {
        "dossier": dossier,
        "onglet": "prescrit",
        "p": vue.pancarte(base, dossier["sejour"], jour),
        "veille": (j - timedelta(days=1)).isoformat(),
        "lendemain": (j + timedelta(days=1)).isoformat(),
        "voies": vue.voies(),
        "formulaire": vue.formulaire_ajout(base, voie),
        "ajout": ajout or {"date_debut": j.strftime("%d/%m/%Y")},
        "verdict": verdict,
        "posologie": posologie,
        "heures": vue.heures(),
        "erreur": erreur,
        "zone": zone,
    }, statut=statut, compte=compte)


@routeur.get("/sejour/{sejour_id}/prescrit")
def prescrit(request: Request, sejour_id: str, jour: str | None = None,
             voie: str | None = None, posologie: str | None = None, compte: dict = Lecteur):
    return _page(request, compte, sejour_id, _jour(jour), voie=voie, posologie_id=posologie)


# -- la pancarte du lendemain et l'impression -------------------------------------------

@routeur.post("/sejour/{sejour_id}/pancarte/preparer", dependencies=[session.Protege])
def preparer(request: Request, sejour_id: str, jour: str = Form(...), compte: dict = Redacteur):
    jour = _jour(jour)
    if dossier_vue.entete(session.base(request), sejour_id) is None:
        return _introuvable(request, compte)
    prescriptions_service.preparer_pancarte_de_demain(
        session.base(request), sejour_id, aujourdhui=jour, utilisateur_id=compte["id"])
    return _retour(sejour_id, jour)


@routeur.post("/sejour/{sejour_id}/pancarte/valider", dependencies=[session.Protege])
def valider(request: Request, sejour_id: str, jour: str = Form(...), compte: dict = Redacteur):
    jour = _jour(jour)
    try:
        prescriptions_service.valider_pancarte_de_demain(
            session.base(request), sejour_id, aujourdhui=jour, utilisateur_id=compte["id"])
    except ValueError as exc:
        return _page(request, compte, sejour_id, jour, erreur=str(exc), statut=409)
    return _retour(sejour_id, jour)


@routeur.post("/sejour/{sejour_id}/pancarte/imprimer", dependencies=[session.Protege])
def imprimer(request: Request, sejour_id: str, jour: str = Form(...),
             pour: str = Form("jour"), compte: dict = Redacteur):
    """`pour` = « jour » (la pancarte affichée) ou « demain » (celle du
    lendemain, une fois validée)."""
    jour = _jour(jour)
    base = session.base(request)
    if dossier_vue.entete(base, sejour_id) is None:
        return _introuvable(request, compte)
    cible = str(lendemain(jour)) if pour == "demain" else jour
    if pour == "demain":
        journee = prescriptions_service.etat_journee(base, sejour_id, cible) or {}
        if not journee.get("validee_le"):
            return _page(request, compte, sejour_id, jour, statut=409, erreur=(
                "La pancarte du lendemain doit être préparée puis validée avant "
                "d'être imprimée."))
    snap = pancarte_service.imprimer(base, sejour_id, cible, utilisateur_id=compte["id"])
    return RedirectResponse(f"/impression/{snap['id']}", status_code=303)


@routeur.get("/impression/{snapshot_id}")
def impression(request: Request, snapshot_id: str, compte: dict = Lecteur):
    """La copie figée telle qu'elle est sortie, à imprimer depuis le
    navigateur (Ctrl + P : A3 paysage, marges nulles, sans mise à l'échelle)."""
    snap = pancarte_service.snapshot(session.base(request), snapshot_id)
    if snap is None:
        return _introuvable(request, compte, "Cette feuille")
    return HTMLResponse(snap["html"])


# -- prescrire ------------------------------------------------------------------------------

def _valeurs_affichees(formulaire: FormData) -> dict:
    """Ce qui a été tapé, pour rendre le formulaire tel quel s'il revient."""
    valeurs = {k: str(v) for k, v in formulaire.multi_items()}
    valeurs["additifs_coches"] = set(f.plusieurs(formulaire, "additif"))
    return valeurs


@routeur.post("/sejour/{sejour_id}/lignes", dependencies=[session.Protege])
def ajouter_ligne(request: Request, sejour_id: str, formulaire: FormData = Formulaire,
                  compte: dict = Redacteur):
    base = session.base(request)
    jour = _jour(f.texte(formulaire, "jour"))
    voie = f.texte(formulaire, "voie")
    dossier = dossier_vue.entete(base, sejour_id)
    if dossier is None:
        return _introuvable(request, compte)
    if voie not in listes.VOIES:
        return _page(request, compte, sejour_id, jour, erreur="Voie inconnue.", statut=400)
    sejour = dossier["sejour"]
    champs = set(listes.VOIES[voie]["champs"])
    valeurs = _valeurs_affichees(formulaire)

    def refuser(message: str, verdict: Verdict | None = None):
        return _page(request, compte, sejour_id, jour, voie=voie, ajout=valeurs,
                     erreur=message, verdict=verdict, zone="ajout", statut=400)

    try:
        date_debut = f.date_saisie(formulaire, "date_debut", "Début du traitement")
        dose = f.nombre(formulaire, "dose", "Dose") if "dose" in champs else None
        nb_ampoules = (f.nombre(formulaire, "nb_ampoules", "Nombre d'unités")
                       if "nb_ampoules" in champs else None)
        vitesse = f.nombre(formulaire, "vitesse", "Vitesse") if "vitesse" in champs else None
        volume_dilution = (f.nombre(formulaire, "volume_dilution", "Volume de dilution")
                           if "volume_dilution" in champs else None)
        volume_24h = (f.nombre(formulaire, "volume_24h", "Volume /24 h")
                      if "volume_24h" in champs else None)
        duree_prevue = (f.entier(formulaire, "duree_prevue", "Durée prévue")
                        if voie in ("IV", "PSE") else None)
        quantites = []
        if "additifs" in champs:
            connus = set(listes.codes(listes.ADDITIFS_PERFUSION))
            for code in f.plusieurs(formulaire, "additif"):
                if code in connus:
                    nom = listes.libelle(listes.ADDITIFS_PERFUSION, code)
                    quantites.append((nom, f.nombre(formulaire, f"qte_{code}", nom) or 1))
    except f.Illisible as exc:
        return refuser(str(exc))

    produit = f.texte(formulaire, "produit")
    if not produit:
        return refuser("Le produit est obligatoire.")
    if voie == "ENTREES" and not vitesse and not volume_24h:
        # Sans l'un des deux, la ligne n'apporte rien au bilan hydrique et
        # ressemble à une perfusion qui ne coule pas.
        return refuser("Indiquer une vitesse (cc/h) ou un volume sur 24 h — sans quoi "
                       "cette entrée ne compterait pas dans le bilan hydrique.")
    unite = None
    if "unite" in champs:
        # L'unité usuelle de la molécule si rien n'est choisi : une unité,
        # jamais une dose. Et une dose sans unité est refusée.
        connue = medicaments_service.par_libelle(base, produit)
        unite = f.texte(formulaire, "unite") or (connue.unite if connue else None)
        if dose is not None and not unite:
            return refuser("Choisir l'unité de la dose.")
    rythme = (f.texte(formulaire, "rythme") or None) if "rythme" in champs else None
    if rythme and rythme not in listes.codes(listes.RYTHMES):
        return refuser("Rythme inconnu.")

    verdict = controler(
        request,
        coherence.verifier_prescription(
            date_debut=date_debut, duree_prevue_jours=duree_prevue, dose=dose or None,
            vitesse=vitesse or None, volume_24h=volume_24h or None,
            date_admission=sejour["date_admission"]),
        forcer=f.coche(formulaire, "forcer"), cible="prescription_ligne",
        ligne_id=sejour_id, utilisateur_id=compte["id"])
    if not verdict.enregistrer:
        return refuser("Vérifier avant d'enregistrer :", verdict)

    # L'heure de prise laissée vide suit l'horaire habituel du produit et du
    # rythme : 8 h pour une prise unique, 20 h pour l'enoxaparine.
    horaires = dom.analyser_horaires(f.texte(formulaire, "heures")) if rythme else None
    if horaires is None and rythme:
        horaires = ",".join(str(h) for h in dom.horaires_par_defaut(produit, rythme)) or None
    sous_type = None
    if "sous_type" in champs:
        # Le catalogue sait si le produit est une perfusion ou une nutrition.
        sous_type = f.texte(formulaire, "sous_type") or listes.sous_type_du_produit(produit)
    prescriptions_service.ajouter_ligne(
        base, sejour_id=sejour_id, voie=voie, produit=produit,
        date_debut=date_debut.isoformat(), horaires_override=horaires,
        dose=dose or None, unite=unite, rythme=rythme,
        condition_texte=(f.texte(formulaire, "condition") or None) if "condition" in champs else None,
        dilution=(f.texte(formulaire, "dilution") or None) if "dilution" in champs else None,
        nb_ampoules=nb_ampoules or None, vitesse=vitesse or None,
        volume_dilution=volume_dilution or None, volume_24h=volume_24h or None,
        additifs=dom.texte_additifs(quantites) if quantites else None, sous_type=sous_type,
        duree_prevue_jours=duree_prevue or None,
        indication=(f.texte(formulaire, "indication") or None)
        if voie not in ("SOINS", "KINE") else None,
        utilisateur_id=compte["id"],
    )
    if voie != "ENTREES":
        # La molécule écrite à la main entre au catalogue du service par ce
        # seul geste, sans rien demander au médecin qui prescrit.
        medicaments_service.apprendre(base, produit, unite=unite, utilisateur_id=compte["id"])
    session.annoncer(request, f"Ajouté à la pancarte : {produit}.")
    return _retour(sejour_id, jour, ancre="ajout", voie=voie)


@routeur.post("/ligne/{ligne_id}/arreter", dependencies=[session.Protege])
def arreter(request: Request, ligne_id: str, jour: str = Form(...), compte: dict = Redacteur):
    """La ligne reste visible, barrée : jamais supprimée (SPEC §5.1)."""
    ligne = prescriptions_service.ligne(session.base(request), ligne_id)
    if ligne is None:
        return _introuvable(request, compte, "Cette ligne")
    jour = _jour(jour)
    prescriptions_service.arreter_ligne(session.base(request), ligne_id, date_arret=jour,
                                        utilisateur_id=compte["id"])
    session.annoncer(request, f"Arrêté le {date.fromisoformat(jour):%d/%m} : {ligne['produit']}.")
    return _retour(ligne["sejour_id"], jour)


@routeur.post("/ligne/{ligne_id}/posologie", dependencies=[session.Protege])
def changer_posologie(request: Request, ligne_id: str, formulaire: FormData = Formulaire,
                      compte: dict = Redacteur):
    """Une nouvelle dose, le même traitement : le compteur J continue, la
    pancarte des jours passés garde la dose qui y a été donnée (SPEC §5.1)."""
    base = session.base(request)
    ligne = prescriptions_service.ligne(base, ligne_id)
    if ligne is None:
        return _introuvable(request, compte, "Cette ligne")
    jour = _jour(f.texte(formulaire, "jour"))
    try:
        dose = f.nombre(formulaire, "dose", "Nouvelle dose")
    except f.Illisible as exc:
        return _page(request, compte, ligne["sejour_id"], jour, posologie_id=ligne_id,
                     erreur=str(exc), zone="posologie", statut=400)
    if dose is None:
        return _page(request, compte, ligne["sejour_id"], jour, posologie_id=ligne_id,
                     erreur="Indiquer la nouvelle dose.", zone="posologie", statut=400)
    unite = f.texte(formulaire, "unite") or ligne["unite"]
    rythme = f.texte(formulaire, "rythme") or ligne["rythme"]
    cree = prescriptions_service.changer_posologie(
        base, ligne_id, a_partir_du=jour, dose=dose, unite=unite, rythme=rythme,
        motif=f.texte(formulaire, "motif") or None, utilisateur_id=compte["id"])
    if cree is None:
        session.annoncer(request, "Posologie inchangée : rien n'a été enregistré.", "info")
    else:
        session.annoncer(request, f"Nouvelle posologie à partir du {date.fromisoformat(jour):%d/%m}.")
    return _retour(ligne["sejour_id"], jour)


@routeur.post("/sejour/{sejour_id}/vitesses", dependencies=[session.Protege])
def noter_vitesse(request: Request, sejour_id: str, formulaire: FormData = Formulaire,
                  compte: dict = Redacteur):
    """Une seringue part à 25 cc/h et descend à 15 à 16 h : ce qui est noté
    ici s'imprime dans les cases horaires, à l'heure du réglage."""
    base = session.base(request)
    jour = _jour(f.texte(formulaire, "jour"))
    dossier = dossier_vue.entete(base, sejour_id)
    if dossier is None:
        return _introuvable(request, compte)
    cible, cible_id = f.texte(formulaire, "cible"), f.texte(formulaire, "cible_id")
    try:
        heure = int(f.texte(formulaire, "heure"))
        vitesse = f.nombre(formulaire, "vitesse", "Vitesse")
    except ValueError as exc:
        session.annoncer(request, str(exc) if isinstance(exc, f.Illisible) else "Heure illisible.",
                         "alerte")
        return _retour(sejour_id, jour)
    if vitesse is None or heure not in dom.heures_de_la_journee():
        session.annoncer(request, "Indiquer l'heure et la vitesse en cc/h.", "alerte")
        return _retour(sejour_id, jour)
    # La cible doit couler dans CE dossier : on ne règle pas la pompe d'un autre.
    lignes = prescriptions_service.pancarte_du_jour(base, sejour_id, jour)["lignes"]
    autorises = {(e["cible"], e["id"])
                 for e in vue.elements_qui_coulent(base, dossier["sejour"], lignes, jour)}
    if (cible, cible_id) not in autorises:
        session.annoncer(request, "Rien à régler sous ce nom dans ce dossier.", "alerte")
        return _retour(sejour_id, jour)
    horodatage = dom.horodatage_dans_journee(jour, heure)
    if cible == vitesses_service.DISPOSITIF:
        dispositifs_service.regler_vitesse(base, cible_id, date_heure=horodatage,
                                           vitesse=vitesse, utilisateur_id=compte["id"])
    else:
        vitesses_service.regler(base, cible=cible, cible_id=cible_id, date_heure=horodatage,
                                vitesse=vitesse, utilisateur_id=compte["id"])
    session.annoncer(request, f"Vitesse notée : {nombre(vitesse)} cc/h à {heure} h.")
    return _retour(sejour_id, jour)


@routeur.post("/sejour/{sejour_id}/bilans", dependencies=[session.Protege])
def bilans(request: Request, sejour_id: str, formulaire: FormData = Formulaire,
           compte: dict = Redacteur):
    """Les bilans à prélever ce jour-là : ils s'impriment sur la pancarte,
    sous les voies, groupés par heure."""
    base = session.base(request)
    jour = _jour(f.texte(formulaire, "jour"))
    if dossier_vue.entete(base, sejour_id) is None:
        return _introuvable(request, compte)
    connus = set(listes.codes(listes.EXAMENS_A_DEMANDER))
    choisis = [c for c in f.plusieurs(formulaire, "examen") if c in connus]
    try:
        heure = f.heure_saisie(formulaire, "heure", "Heure de prélèvement") or "08:00"
    except f.Illisible as exc:
        session.annoncer(request, str(exc), "alerte")
        return _retour(sejour_id, jour)
    if not choisis:
        session.annoncer(request, "Cocher au moins un examen.", "alerte")
        return _retour(sejour_id, jour)
    # « Toutes les N h » : de l'heure choisie jusqu'à la fin de la journée
    # de la feuille. Les heures gardent leurs minutes (« 23:30 » → 5:30).
    try:
        intervalle = int(formulaire.get("toutes_les") or 0)
    except ValueError:
        intervalle = 0
    if intervalle not in vue.INTERVALLES_REPETITION:
        intervalle = 0
    h, _, minutes = heure.partition(":")
    heures = [f"{x:02d}:{minutes or '00'}" for x in dom.heures_repetees(int(h) % 24, intervalle)]
    ajoutees = prescriptions_service.ajouter_bilans_demandes(
        base, sejour_id, jour, choisis, heures, utilisateur_id=compte["id"])
    session.annoncer(request, f"Bilans du {date.fromisoformat(jour):%d/%m} : {ajoutees} demande(s) "
                              f"ajoutée(s) à {', '.join(heures)}."
                     + ("" if ajoutees else " Elles existaient déjà."))
    return _retour(sejour_id, jour)


@routeur.post("/sejour/{sejour_id}/bilans/{demande_id}/retirer", dependencies=[session.Protege])
def retirer_bilan(request: Request, sejour_id: str, demande_id: str,
                  formulaire: FormData = Formulaire, compte: dict = Redacteur):
    jour = _jour(f.texte(formulaire, "jour"))
    if prescriptions_service.retirer_bilan_demande(session.base(request), sejour_id, demande_id,
                                                   utilisateur_id=compte["id"]):
        session.annoncer(request, "Demande retirée.")
    return _retour(sejour_id, jour)


@routeur.post("/sejour/{sejour_id}/premiere-prise", dependencies=[session.Protege])
def premiere_prise(request: Request, sejour_id: str, formulaire: FormData = Formulaire,
                   compte: dict = Redacteur):
    """Une prise tombée avant l'arrivée : le médecin dit ce qu'il en fait
    (option D) — rien n'est choisi d'avance."""
    base = session.base(request)
    jour = _jour(f.texte(formulaire, "jour"))
    entete = dossier_vue.entete(base, sejour_id)
    if entete is None:
        return _introuvable(request, compte)
    choix = formulaire.get("choix") or ""
    heure = formulaire.get(f"heure_{choix}")
    try:
        heure = int(heure) if heure not in (None, "") else None
    except ValueError:
        heure = None
    try:
        premieres_service.decider(base, entete["sejour"], formulaire.get("ligne_id") or "", jour,
                                  choix, heure, formulaire.get("precision") or "",
                                  utilisateur_id=compte["id"])
    except ValueError as exc:
        session.annoncer(request, str(exc), "alerte")
    else:
        session.annoncer(request, "Décision enregistrée : elle s'imprime sur la feuille et "
                                  "s'affiche sur le poste infirmier.")
    return _retour(sejour_id, jour)


# -- petites aides HTMX ----------------------------------------------------------------------

@routeur.get("/sejour/{sejour_id}/prescrit/apercu-jour", response_class=HTMLResponse)
def apercu_jour(request: Request, sejour_id: str, jour: str | None = None,
                date_debut: str | None = None, compte: dict = Lecteur):
    """Quel « J » produira la date de début tapée, avant d'enregistrer."""
    debut = f.jour(date_debut)
    texte = vue.apercu_jour(debut.isoformat(), _jour(jour)) if debut else ""
    return rendre(request, "prescrit/_texte.html", {"texte": texte}, compte=compte)


@routeur.get("/prescrit/unite-usuelle", response_class=HTMLResponse)
def unite_usuelle(request: Request, produit: str = "", compte: dict = Lecteur):
    connue = medicaments_service.par_libelle(session.base(request), produit.strip())
    texte = f"Unité usuelle : {connue.unite}" if connue and connue.unite else ""
    return rendre(request, "prescrit/_texte.html", {"texte": texte}, compte=compte)
