"""L'administration : comptes et codes, sauvegardes, journal, fiches
imprimées, référentiels, molécules, essai d'un rôle, protocoles et règles.

Ouverte à qui gère les comptes **ou** signe les protocoles — comme dans
l'interface Streamlit ; chaque section porte en plus son propre droit
(`vue.SECTIONS`), vérifié ici et pas seulement caché dans le menu.
"""

from __future__ import annotations

import re
import shutil
from datetime import datetime

from fastapi import APIRouter, Depends, File, Request, UploadFile
from fastapi.responses import FileResponse, RedirectResponse
from starlette.datastructures import FormData

from .... import aides, config, protocoles, referentiels
from ....database import inspecter_fichier_base
from ....models import droits as dom_droits
from ....models import regles as regles_dom
from ....services import copie_externe
from ....services import erreurs as erreurs_service
from ....services import medicaments as medicaments_service
from ....services import pancarte as pancarte_service
from ....services import utilisateurs as utilisateurs_service
from ... import formulaires as f
from ... import session
from ...gabarits import rendre
from . import vue

routeur = APIRouter()


def _administrateur(compte: session.Connecte) -> dict:
    if not (session.peut(compte, "comptes") or session.peut(compte, "protocoles")):
        raise session.Interdit("comptes")
    return compte


Admin = Depends(_administrateur)
Comptes = Depends(session.exiger("comptes"))
Signataire = Depends(session.exiger("protocoles"))


def _page(request: Request, compte: dict, section: str, gabarit: str, contexte: dict,
          statut: int = 200):
    return rendre(request, f"administration/{gabarit}", {
        "section": section,
        "sections": vue.sections(lambda d: session.peut(compte, d)),
        "chemin_base": str(session.base(request).chemin),
        "dossier_sauvegardes": str(config.DOSSIER_SAUVEGARDES),
        "intervalle": config.INTERVALLE_SAUVEGARDE_MINUTES,
        **contexte,
    }, statut=statut, compte=compte)


def _retour(url: str, request: Request | None = None, texte: str | None = None,
            sens: str = "ok") -> RedirectResponse:
    if request is not None and texte:
        session.annoncer(request, texte, sens)
    return RedirectResponse(url, status_code=303)


@routeur.get("/administration")
def accueil(compte: dict = Admin):
    premiere = vue.sections(lambda d: session.peut(compte, d))[0][0]
    return RedirectResponse(f"/administration/{premiere}", status_code=303)


# -- comptes -----------------------------------------------------------------------

def _page_comptes(request: Request, compte: dict, *, erreur: str | None = None,
                  valeurs: dict | None = None, statut: int = 200):
    base = session.base(request)
    comptes = []
    for c in utilisateurs_service.tous(base):
        code, sens = vue.etat_du_code(c)
        comptes.append({**c, "etat_code": code, "sens_code": sens})
    return _page(request, compte, "comptes", "comptes.html", {
        "comptes": comptes,
        "nb_sans_code": sum(1 for c in comptes if c["actif"] and not c["pin"]),
        "demandes": [{**d, "le": vue.quand(d["demande_le"]),
                      "role_libelle": dom_droits.libelle(d["role"])}
                     for d in utilisateurs_service.demandes_de_code(base)],
        "a_confirmer": request.query_params.get("confirmer"),
        "roles": vue.roles(), "code_initial": config.CODE_INITIAL,
        "erreur": erreur,
        "v": valeurs or {"nom": "", "role": "interne", "telephone": "", "provisoire": True},
    }, statut)


@routeur.get("/administration/comptes")
def comptes(request: Request, compte: dict = Comptes):
    return _page_comptes(request, compte)


def _code_refuse(code: str) -> str | None:
    """Un code posé par l'administrateur suit les mêmes règles que celui
    qu'on choisit soi-même : trop court, il tombe en quelques minutes."""
    return utilisateurs_service.code_acceptable(code) if code else None


@routeur.post("/administration/comptes", dependencies=[session.Protege])
def creer_compte(request: Request, compte: dict = Comptes, form: FormData = Depends(f.lire)):
    valeurs = {"nom": (form.get("nom") or "").strip(), "role": form.get("role") or "",
               "telephone": form.get("telephone") or "", "provisoire": f.coche(form, "provisoire")}
    code = form.get("code") or ""
    refus = _code_refuse(code)
    if refus:
        return _page_comptes(request, compte, erreur=refus, valeurs=valeurs, statut=400)
    try:
        utilisateurs_service.creer(
            session.base(request), valeurs["nom"], valeurs["role"], code=code or None,
            code_provisoire=valeurs["provisoire"], telephone=valeurs["telephone"] or None,
            utilisateur_id=compte["id"])
    except ValueError as erreur:
        return _page_comptes(request, compte, erreur=str(erreur), valeurs=valeurs, statut=400)
    return _retour("/administration/comptes", request, f"Compte « {valeurs['nom']} » créé.")


def _cible(request: Request, cible_id: str) -> dict:
    cible = utilisateurs_service.par_id(session.base(request), cible_id)
    if cible is None:
        raise session.Interdit("comptes")
    return cible


def _geste(request: Request, faire, succes: str):
    try:
        faire()
    except ValueError as erreur:
        return _retour("/administration/comptes", request, str(erreur), "alerte")
    return _retour("/administration/comptes", request, succes)


@routeur.post("/administration/comptes/{cible_id}/role", dependencies=[session.Protege])
def changer_role(request: Request, cible_id: str, compte: dict = Comptes,
                 form: FormData = Depends(f.lire)):
    cible = _cible(request, cible_id)
    role = form.get("role") or ""
    return _geste(request, lambda: utilisateurs_service.modifier_role(
        session.base(request), cible["id"], role, utilisateur_id=compte["id"]),
        f"« {cible['nom']} » est maintenant {dom_droits.libelle(role)}.")


@routeur.post("/administration/comptes/{cible_id}/code", dependencies=[session.Protege])
def changer_code(request: Request, cible_id: str, compte: dict = Comptes,
                 form: FormData = Depends(f.lire)):
    cible = _cible(request, cible_id)
    base = session.base(request)
    if form.get("action") == "retirer":
        utilisateurs_service.definir_code(base, cible["id"], None, utilisateur_id=compte["id"])
        return _retour("/administration/comptes", request,
                       f"Code de « {cible['nom']} » retiré : ce compte n'est plus protégé.",
                       "attention")
    code = form.get("code") or ""
    refus = _code_refuse(code) or ("Taper le nouveau code." if not code else None)
    if refus:
        return _retour("/administration/comptes", request, refus, "alerte")
    utilisateurs_service.definir_code(base, cible["id"], code,
                                      provisoire=f.coche(form, "provisoire"),
                                      utilisateur_id=compte["id"])
    return _retour("/administration/comptes", request, f"Code de « {cible['nom']} » enregistré.")


@routeur.post("/administration/comptes/{cible_id}/telephone", dependencies=[session.Protege])
def changer_telephone(request: Request, cible_id: str, compte: dict = Comptes,
                      form: FormData = Depends(f.lire)):
    cible = _cible(request, cible_id)
    utilisateurs_service.definir_telephone(session.base(request), cible["id"],
                                           form.get("telephone") or "",
                                           utilisateur_id=compte["id"])
    return _retour("/administration/comptes", request, f"Numéro de « {cible['nom']} » enregistré.")


@routeur.post("/administration/comptes/{cible_id}/{geste}", dependencies=[session.Protege])
def activer(request: Request, cible_id: str, geste: str, compte: dict = Comptes):
    cible = _cible(request, cible_id)
    base = session.base(request)
    if geste == "desactiver":
        return _geste(request, lambda: utilisateurs_service.desactiver(
            base, cible["id"], utilisateur_id=compte["id"]),
            f"« {cible['nom']} » ne peut plus entrer ; ce qu'il a écrit garde son nom.")
    if geste == "reactiver":
        return _geste(request, lambda: utilisateurs_service.reactiver(
            base, cible["id"], utilisateur_id=compte["id"]), f"« {cible['nom']} » réactivé.")
    raise session.Interdit("comptes")


@routeur.post("/administration/demandes/{demande_id}/{geste}", dependencies=[session.Protege])
def repondre_demande(request: Request, demande_id: str, geste: str, compte: dict = Comptes):
    base = session.base(request)
    if not any(d["id"] == demande_id for d in utilisateurs_service.demandes_de_code(base)):
        return _retour("/administration/comptes", request,
                       "Cette demande a déjà été traitée.", "info")
    if geste == "ignorer":
        utilisateurs_service.refuser_la_demande(base, demande_id, utilisateur_id=compte["id"])
        return _retour("/administration/comptes", request, "Demande ignorée.", "info")
    if geste != "remettre":
        raise session.Interdit("comptes")
    try:
        nom = utilisateurs_service.reinitialiser_le_code(base, demande_id,
                                                         utilisateur_id=compte["id"])
    except ValueError as erreur:
        return _retour("/administration/comptes", request, str(erreur), "alerte")
    return _retour("/administration/comptes", request,
                   f"Code de « {nom} » remis à {config.CODE_INITIAL}. Le lui dire de vive voix.")


# -- sauvegardes ----------------------------------------------------------------------

_DEPOT = re.compile(r"^importe-\d{8}-\d{6}\.db$")


def _page_sauvegardes(request: Request, compte: dict, *, depot: dict | None = None,
                      statut: int = 200):
    base = session.base(request)
    disponibles = [{**s, "quand": vue.quand(s["date"]), "taille_lisible": vue.taille(s["taille"])}
                   for s in base.sauvegardes_disponibles()]
    return _page(request, compte, "sauvegardes", "sauvegardes.html", {
        "disponibles": disponibles, "depot": depot, "copie": copie_externe.etat(),
        "retention": {
            "toutes": config.RETENTION_TOUTES_HEURES, "horaire": config.RETENTION_HORAIRE_HEURES,
            "quotidienne": config.RETENTION_QUOTIDIENNE_JOURS,
            "mensuelle": config.RETENTION_MENSUELLE_MOIS},
    }, statut)


@routeur.get("/administration/sauvegardes")
def sauvegardes(request: Request, compte: dict = Admin):
    return _page_sauvegardes(request, compte)


@routeur.post("/administration/sauvegardes/exporter", dependencies=[session.Protege])
def exporter(request: Request, compte: dict = Admin):
    # Jamais le fichier vivant : en mode WAL, les dernières écritures sont
    # encore dans un fichier annexe, et la copie brute serait en retard.
    chemin = session.base(request).sauvegarder(motif="export")
    return FileResponse(chemin, filename=chemin.name, media_type="application/x-sqlite3")


@routeur.post("/administration/sauvegardes/dossier-externe", dependencies=[session.Protege])
def dossier_externe(request: Request, compte: dict = Admin, form: FormData = Depends(f.lire)):
    """Le dossier hors du poste où part la copie du jour (clé USB, disque
    externe, dossier partagé d'un autre PC). Vide : plus de copie."""
    chemin = (form.get("dossier") or "").strip()
    if len(chemin) > 260:
        return _retour("/administration/sauvegardes", request, "Chemin trop long.", "alerte")
    try:
        copie_externe.definir_dossier(chemin)
    except ValueError as exc:
        return _retour("/administration/sauvegardes", request, str(exc), "alerte")
    texte = (f"Copie quotidienne vers « {chemin} »." if chemin
             else "Plus de copie hors du poste : les sauvegardes restent sur ce disque seulement.")
    return _retour("/administration/sauvegardes", request, texte, "ok" if chemin else "alerte")


@routeur.post("/administration/sauvegardes/copier", dependencies=[session.Protege])
def copier_dehors(request: Request, compte: dict = Admin):
    try:
        copie = copie_externe.copier_maintenant(session.base(request))
    except ValueError as exc:
        return _retour("/administration/sauvegardes", request, str(exc), "alerte")
    except OSError as exc:
        return _retour("/administration/sauvegardes", request,
                       f"Copie impossible ({exc.strerror or exc}) : la clé ou le disque est-il "
                       "branché ?", "alerte")
    return _retour("/administration/sauvegardes", request, f"Copie écrite : {copie}")


@routeur.post("/administration/sauvegardes/maintenant", dependencies=[session.Protege])
def sauvegarder(request: Request, compte: dict = Admin):
    chemin = session.base(request).sauvegarder(motif="manuelle")
    return _retour("/administration/sauvegardes", request, f"Sauvegarde écrite : {chemin.name}")


@routeur.post("/administration/sauvegardes/importer", dependencies=[session.Protege])
def importer(request: Request, compte: dict = Admin, fichier: UploadFile = File(...)):
    """On regarde le fichier avant de l'installer, et on dit combien de
    patients il contient : c'est ce chiffre qui arrête qui s'est trompé de
    fichier. Le nom du dépôt est fabriqué ici — jamais celui envoyé par le
    navigateur, qui pourrait viser un autre dossier."""
    config.DOSSIER_SAUVEGARDES.mkdir(parents=True, exist_ok=True)
    depot = config.DOSSIER_SAUVEGARDES / f"importe-{datetime.now():%Y%m%d-%H%M%S}.db"
    with depot.open("wb") as cible:
        shutil.copyfileobj(fichier.file, cible)
    etat = inspecter_fichier_base(depot)
    if not etat["lisible"]:
        depot.unlink(missing_ok=True)
        return _retour("/administration/sauvegardes", request,
                       f"Fichier refusé : {etat['erreur']}", "alerte")
    actuelle = inspecter_fichier_base(session.base(request).chemin)
    return _page_sauvegardes(request, compte, depot={
        "nom": depot.name, "patients": etat["patients"], "sejours": etat["sejours"],
        "date": vue.quand(etat["date"]), "actuels": actuelle["patients"],
        "fichier": fichier.filename or depot.name})


@routeur.post("/administration/sauvegardes/installer", dependencies=[session.Protege])
def installer(request: Request, compte: dict = Admin, form: FormData = Depends(f.lire)):
    nom = form.get("depot") or ""
    depot = config.DOSSIER_SAUVEGARDES / nom
    if not _DEPOT.match(nom) or not depot.exists():
        return _retour("/administration/sauvegardes", request,
                       "Fichier introuvable — le déposer à nouveau.", "alerte")
    if not f.coche(form, "confirme"):
        return _retour("/administration/sauvegardes", request,
                       "Cocher la confirmation : la base actuelle sera remplacée.", "alerte")
    filet = session.base(request).restaurer(depot)
    return _retour("/administration/sauvegardes", request,
                   f"Base installée. L'état précédent reste disponible dans {filet.name}.")


@routeur.post("/administration/sauvegardes/restaurer", dependencies=[session.Protege])
def restaurer(request: Request, compte: dict = Admin, form: FormData = Depends(f.lire)):
    base = session.base(request)
    choisie = next((s for s in base.sauvegardes_disponibles() if s["nom"] == form.get("nom")), None)
    if choisie is None:
        return _retour("/administration/sauvegardes", request, "Choisir une sauvegarde.", "alerte")
    if not f.coche(form, "confirme"):
        return _retour("/administration/sauvegardes", request,
                       "Cocher la confirmation : la base actuelle sera remplacée.", "alerte")
    filet = base.restaurer(choisie["chemin"])
    return _retour("/administration/sauvegardes", request,
                   f"Base restaurée depuis la sauvegarde du {vue.quand(choisie['date'])}. "
                   f"L'état précédent reste disponible dans {filet.name}.")


# -- journal, fiches, référentiels -----------------------------------------------------

@routeur.get("/administration/journal")
def journal(request: Request, compte: dict = Admin):
    base = session.base(request)
    tables = base.tables_journalisees()
    table = request.query_params.get("table")
    table = table if table in tables else None
    try:
        limite = min(2000, max(20, int(request.query_params.get("limite") or 200)))
    except ValueError:
        limite = 200
    return _page(request, compte, "journal", "journal.html", {
        "tables": tables, "table": table, "limite": limite,
        "lignes": vue.journal(base.journal(limite=limite, table=table)),
        "erreurs": erreurs_service.dernieres(30),
    })


@routeur.get("/administration/fiches")
def fiches(request: Request, compte: dict = Admin):
    base = session.base(request)
    dates = pancarte_service.dates_avec_impression(base)
    jour = request.query_params.get("jour")
    jour = jour if jour in dates else (dates[0] if dates else None)
    return _page(request, compte, "fiches", "fiches.html", {
        "dates": dates, "jour": jour,
        "fiches": pancarte_service.snapshots_par_date(base, jour) if jour else [],
    })


@routeur.get("/administration/referentiels")
def referentiels_(request: Request, compte: dict = Admin):
    inventaire = referentiels.inventaire()
    return _page(request, compte, "referentiels", "referentiels.html", {
        "inventaire": inventaire, "dossier": str(referentiels.DOSSIER),
        "versions": sorted({l["version"] for l in inventaire}),
    })


# -- étiquettes des lits ---------------------------------------------------------------

@routeur.get("/administration/etiquettes")
def etiquettes(request: Request, compte: dict = Admin):
    """La planche à imprimer : une étiquette par lit, à coller au pied du lit.

    L'adresse imprimée est celle par laquelle **les téléphones** joignent le
    serveur. Ouverte depuis le serveur lui-même (« localhost »), la page
    imprimerait des étiquettes qu'aucun téléphone ne saurait suivre : on le
    dit, et on demande l'adresse du réseau."""
    demandee = request.query_params.get("adresse")
    adresse = vue.adresse_valide(demandee) or vue.adresse_valide(str(request.base_url))
    locale = (request.url.hostname or "") in ("localhost", "127.0.0.1", "::1") and not demandee
    return _page(request, compte, "etiquettes", "etiquettes.html", {
        "adresse": adresse, "locale": locale, "refusee": bool(demandee) and not vue.adresse_valide(demandee),
        "etiquettes": [] if locale else vue.etiquettes(adresse, config.NB_LITS),
    })


# -- molécules -------------------------------------------------------------------------

@routeur.get("/administration/molecules")
def molecules(request: Request, compte: dict = Admin):
    base = session.base(request)
    q = (request.query_params.get("q") or "").strip()
    return _page(request, compte, "molecules", "molecules.html", {
        "q": q, "trouvees": medicaments_service.chercher(base, q, limite=15) if q else [],
        "locales": medicaments_service.locales(base),
    })


@routeur.post("/administration/molecules/{molecule_id}", dependencies=[session.Protege])
def corriger_molecule(request: Request, molecule_id: str, compte: dict = Admin,
                      form: FormData = Depends(f.lire)):
    base = session.base(request)
    molecule = next((m for m in medicaments_service.locales(base) if m["id"] == molecule_id), None)
    if molecule is None:
        return _retour("/administration/molecules", request, "Molécule introuvable.", "alerte")
    if form.get("action") == "retirer":
        medicaments_service.oublier(base, molecule_id, utilisateur_id=compte["id"])
        return _retour("/administration/molecules", request,
                       f"« {molecule['libelle']} » retirée du catalogue ; les prescriptions "
                       "qui la portent restent intactes.")
    try:
        medicaments_service.renommer(base, molecule_id, form.get("libelle") or "",
                                     unite=form.get("unite") or "", utilisateur_id=compte["id"])
    except ValueError as erreur:
        return _retour("/administration/molecules", request, str(erreur), "alerte")
    return _retour("/administration/molecules", request, "Molécule corrigée.")


# -- essayer un rôle ---------------------------------------------------------------------

@routeur.get("/administration/essai")
def essai(request: Request, compte: dict = Comptes):
    return _page(request, compte, "essai", "essai.html", {
        "roles": vue.roles(), "essayables": [r for r in vue.roles() if r["code"] != "admin"],
    })


@routeur.post("/administration/essai", dependencies=[session.Protege])
def commencer_essai(request: Request, compte: dict = Comptes, form: FormData = Depends(f.lire)):
    role = form.get("role")
    if role not in dom_droits.roles():
        return _retour("/administration/essai", request, "Choisir un rôle.", "alerte")
    session.commencer_essai(request, role)
    return _retour("/", request, f"Vous voyez l'application comme : {dom_droits.libelle(role)}.",
                   "info")


@routeur.post("/essai/terminer", dependencies=[session.Protege])
def terminer_essai(request: Request):
    """Sans droit exigé : pendant l'essai, le rôle essayé n'a peut-être pas
    celui de revenir à l'administration."""
    session.commencer_essai(request, None)
    if session.compte_de_la_session(request) is None:
        return RedirectResponse("/connexion", status_code=303)
    return _retour("/administration/essai", request, "Retour à votre rôle.", "info")


# -- protocoles ---------------------------------------------------------------------------

def _page_protocoles(request: Request, compte: dict, *, saisi: dict | None = None,
                     existant: str | None = None, erreur: str | None = None, statut: int = 200):
    choix = request.query_params.get("code")
    if saisi is None:
        if choix in protocoles.codes():
            existant, saisi = choix, vue.protocole_en_formulaire(choix)
        else:
            saisi = vue.protocole_vide()
    return _page(request, compte, "protocoles", "protocoles.html", {
        "installes": vue.protocoles_installes(), "codes": protocoles.codes(),
        "existant": existant, "p": saisi, "o": vue.options_protocole(), "erreur": erreur,
    }, statut)


@routeur.get("/administration/protocoles")
def protocoles_(request: Request, compte: dict = Signataire):
    return _page_protocoles(request, compte)


@routeur.post("/administration/protocoles", dependencies=[session.Protege])
def enregistrer_protocole(request: Request, compte: dict = Signataire,
                          form: FormData = Depends(f.lire)):
    saisi = vue.lire_protocole(form)
    existant = form.get("existant") or None
    if existant is not None and existant not in protocoles.codes():
        existant = None
    code = existant or vue.slug(saisi["code"])

    def refuser(texte):
        return _page_protocoles(request, compte, saisi=saisi, existant=existant, erreur=texte,
                                statut=400)

    if not code:
        return refuser("Le code est obligatoire.")
    if not saisi["titre"]:
        return refuser("Le titre est obligatoire.")
    if not existant and code in protocoles.codes():
        return refuser("Ce code existe déjà — en choisir un autre.")
    ancien = protocoles.lire_fichier(existant) if existant else {}
    protocoles.enregistrer(code, vue.contenu_protocole(saisi, ancien))
    texte = f"Protocole « {code} » enregistré."
    if saisi["valide"] and not saisi["signe_par"]:
        texte += " Sans « Signé par », il reste un brouillon."
    return _retour(f"/administration/protocoles?code={code}", request, texte)


@routeur.post("/administration/protocoles/{code}/supprimer", dependencies=[session.Protege])
def supprimer_protocole(request: Request, code: str, compte: dict = Signataire):
    if code in protocoles.codes():
        protocoles.supprimer(code)
        session.annoncer(request, f"Protocole « {code} » supprimé.")
    return RedirectResponse("/administration/protocoles", status_code=303)


# -- règles d'aide ---------------------------------------------------------------------------

def _page_regles(request: Request, compte: dict, fichier: str | None, *,
                 saisie: dict | None = None, cible: str | None = None,
                 erreur: str | None = None, essai: bool | None = None, statut: int = 200):
    fichiers = list(aides.noms_fichiers())
    if fichier not in fichiers:
        fichier = fichiers[0] if fichiers else None
    regles = aides.lire_fichier(fichier).get("regles", []) if fichier else []
    if saisie is None:
        choisie = next((r for r in regles if r["code"] == request.query_params.get("regle")), None)
        cible = choisie["code"] if choisie else None
        saisie = vue.regle_en_formulaire(choisie) if choisie else vue.regle_vide()
    return _page(request, compte, "regles", "regles.html", {
        "jeux": vue.jeux_de_regles(), "fichiers": fichiers, "fichier": fichier,
        "regles": regles, "cible": cible, "r": saisie, "erreur": erreur, "essai": essai,
        "faits": regles_dom.FAITS_CONNUS, "operateurs": vue.OPERATEURS,
        "sans_valeur": vue.SANS_VALEUR, "dossier": str(aides.dossier_local()),
        "posologie": regles_dom.contient_une_posologie(saisie["message"])
        if saisie["message"] else None,
    }, statut)


@routeur.get("/administration/regles")
def regles(request: Request, compte: dict = Signataire):
    return _page_regles(request, compte, request.query_params.get("fichier"))


@routeur.post("/administration/regles/nouveau-fichier", dependencies=[session.Protege])
def nouveau_fichier(request: Request, compte: dict = Signataire, form: FormData = Depends(f.lire)):
    nom = vue.slug(form.get("nom") or "")
    if not nom:
        return _retour("/administration/regles", request, "Le nom du fichier est obligatoire.",
                       "alerte")
    if nom in aides.noms_fichiers():
        return _retour(f"/administration/regles?fichier={nom}", request,
                       "Un fichier de ce nom existe déjà.", "alerte")
    aides.creer_fichier(nom, (form.get("titre") or "").strip() or nom)
    return _retour(f"/administration/regles?fichier={nom}", request, f"Fichier « {nom} » créé.")


@routeur.post("/administration/regles/{fichier}", dependencies=[session.Protege])
def enregistrer_regle(request: Request, fichier: str, compte: dict = Signataire,
                      form: FormData = Depends(f.lire)):
    if fichier not in aides.noms_fichiers():
        return _retour("/administration/regles", request, "Fichier de règles introuvable.",
                       "alerte")
    saisie = vue.lire_regle(form)
    contenu = aides.lire_fichier(fichier)
    existantes = contenu.get("regles", [])
    cible = form.get("cible") or None
    if cible is not None and not any(r["code"] == cible for r in existantes):
        cible = None

    def page(**kw):
        return _page_regles(request, compte, fichier, saisie=saisie, cible=cible, **kw)

    if form.get("action") == "tester":
        return page(essai=vue.tester(saisie))
    code = cible or vue.slug(saisie["code"])
    conditions = vue.conditions_de(saisie)
    erreur = ("Le code est obligatoire." if not code
              else "Le libellé est obligatoire." if not saisie["libelle"]
              else "Le message est obligatoire." if not saisie["message"]
              else "Le message ressemble à une posologie : le reformuler." if
              regles_dom.contient_une_posologie(saisie["message"])
              else "Au moins une condition complète est nécessaire." if not conditions
              else "Ce code existe déjà dans ce fichier — en choisir un autre."
              if not cible and any(r["code"] == code for r in existantes) else None)
    if erreur:
        return page(erreur=erreur, statut=400)
    nouvelle = {"code": code, "libelle": saisie["libelle"], "message": saisie["message"],
                "gravite": saisie["gravite"], "source": saisie["source"],
                "combinaison": saisie["combinaison"], "conditions": conditions}
    contenu["regles"] = [r for r in existantes if r["code"] != code] + [nouvelle]
    aides.enregistrer_fichier(fichier, contenu)
    return _retour(f"/administration/regles?fichier={fichier}", request,
                   f"Règle « {code} » enregistrée.")


@routeur.post("/administration/regles/{fichier}/{code}/supprimer", dependencies=[session.Protege])
def supprimer_regle(request: Request, fichier: str, code: str, compte: dict = Signataire):
    if fichier in aides.noms_fichiers():
        contenu = aides.lire_fichier(fichier)
        restantes = [r for r in contenu.get("regles", []) if r["code"] != code]
        if len(restantes) != len(contenu.get("regles", [])):
            contenu["regles"] = restantes
            aides.enregistrer_fichier(fichier, contenu)
            session.annoncer(request, f"Règle « {code} » supprimée.")
    return RedirectResponse(f"/administration/regles?fichier={fichier}", status_code=303)
