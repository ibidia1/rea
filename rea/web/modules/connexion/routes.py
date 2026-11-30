"""Ouvrir et fermer une session (SPEC §1.2 et §2.5).

Les règles sont celles de l'interface actuelle (`rea/ui/utilisateur.py`),
reprises une à une :

* le code est demandé quand le compte en a un ;
* trop d'essais ratés bloquent le compte quelques minutes ;
* joignable depuis le réseau (`config.AUTH_EXIGEE`), un compte sans code
  n'entre pas ;
* le message d'échec ne dit pas *ce qui* est faux ;
* le compte qui porte encore le code de départ (public) doit en choisir un
  autre avant d'ouvrir quoi que ce soit ;
* une base neuve propose de créer le premier administrateur.
"""

from __future__ import annotations

from fastapi import APIRouter, Form, Request
from fastapi.responses import RedirectResponse

from .... import config
from ....services import utilisateurs as utilisateurs_service
from ... import session
from ...gabarits import rendre

routeur = APIRouter()


def _page(request: Request, *, erreur: str | None = None, nom_choisi: str = "",
          statut: int = 200):
    base = session.base(request)
    utilisateurs = utilisateurs_service.actifs(base)
    if not utilisateurs:
        return rendre(request, "connexion/premier_compte.html", {
            "erreur": erreur,
            "nom_initial": config.COMPTE_INITIAL_NOM,
            "code_initial": config.CODE_INITIAL,
        }, statut=statut, compte={})
    filtre_admin = request.query_params.get("admin") == "1"
    if filtre_admin:
        administrateurs = utilisateurs_service.administrateurs(base)
        if administrateurs:
            utilisateurs = administrateurs
        else:
            filtre_admin = False
    return rendre(request, "connexion/connexion.html", {
        "erreur": erreur,
        "noms": [u["nom"] for u in utilisateurs],
        "nom_choisi": nom_choisi,
        "filtre_admin": filtre_admin,
        "provisoires": [u["nom"] for u in utilisateurs_service.comptes_a_code_provisoire(base)],
        "nb_sans_code": len(utilisateurs_service.comptes_sans_code(base))
        if config.AUTH_EXIGEE else 0,
        "code_initial": config.CODE_INITIAL,
    }, statut=statut, compte={})


@routeur.get("/connexion")
def connexion(request: Request):
    if session.compte_de_la_session(request) is not None:
        return RedirectResponse("/", status_code=303)
    return _page(request)


@routeur.post("/connexion", dependencies=[session.Protege])
def entrer(request: Request, nom: str = Form(""), code: str = Form("")):
    base = session.base(request)
    if not nom:
        return _page(request, erreur="Choisir un nom.", statut=400)
    compte = next((u for u in utilisateurs_service.actifs(base) if u["nom"] == nom), None)
    if compte is None:
        return _page(request, erreur="Nom ou code d'accès incorrect.", statut=400)

    reste = utilisateurs_service.blocage_restant(nom)
    if reste:
        return _page(request, nom_choisi=nom, statut=429, erreur=(
            f"Trop d'essais ratés sur ce compte. Réessayer dans {reste} minute(s)."))

    if config.AUTH_EXIGEE and not compte["pin"]:
        return _page(request, nom_choisi=nom, statut=403, erreur=(
            "Ce compte n'a pas de code d'accès et l'application est joignable "
            "depuis le réseau : l'entrée est refusée. Un administrateur doit "
            "lui poser un code."))

    if compte["pin"] and not utilisateurs_service.code_correct(code, compte["pin"]):
        utilisateurs_service.noter_echec(nom)
        # Ne pas dire *ce qui* est faux : « code incorrect » confirmerait au
        # passage que ce compte a bien un code.
        return _page(request, nom_choisi=nom, statut=400,
                     erreur="Nom ou code d'accès incorrect.")

    utilisateurs_service.oublier_echecs(nom)
    session.ouvrir_session(request, compte)
    return RedirectResponse("/", status_code=303)


@routeur.post("/connexion/premier-compte", dependencies=[session.Protege])
def premier_compte(request: Request, mode: str = Form("initial"), nom: str = Form(""),
                   code: str = Form("")):
    """La toute première ouverture : sans ce cas, une base neuve n'aurait
    personne pour créer les comptes."""
    base = session.base(request)
    if utilisateurs_service.actifs(base):
        # Le formulaire d'une base vide, renvoyé une fois des comptes créés.
        return RedirectResponse("/connexion", status_code=303)
    try:
        if mode == "initial":
            identifiant = utilisateurs_service.creer_compte_initial(base)
        else:
            if config.AUTH_EXIGEE:
                refus = utilisateurs_service.code_acceptable(code)
                if refus:
                    return _page(request, erreur=refus, statut=400)
            identifiant = utilisateurs_service.creer(base, nom, "admin", code=code or None)
    except ValueError as erreur:
        return _page(request, erreur=str(erreur), statut=400)
    session.ouvrir_session(request, utilisateurs_service.par_id(base, identifiant))
    return RedirectResponse("/", status_code=303)


@routeur.get("/connexion/code")
def code_provisoire(request: Request):
    compte = session.compte_de_la_session(request)
    if compte is None:
        return RedirectResponse("/connexion", status_code=303)
    if not compte.get("code_provisoire"):
        return RedirectResponse("/", status_code=303)
    return _page_code(request, compte)


def _page_code(request: Request, compte: dict, erreur: str | None = None, statut: int = 200):
    return rendre(request, "connexion/code_provisoire.html", {
        "nom": compte["nom"], "code_initial": config.CODE_INITIAL, "erreur": erreur,
    }, statut=statut, compte={})


@routeur.post("/connexion/code", dependencies=[session.Protege])
def remplacer_code(request: Request, code: str = Form(""), confirmation: str = Form("")):
    """Pas contournable, pas remise à plus tard : rien d'autre ne s'ouvre tant
    que le code de départ, écrit dans le logiciel, protège ce compte."""
    compte = session.compte_de_la_session(request)
    if compte is None:
        return RedirectResponse("/connexion", status_code=303)
    refus = utilisateurs_service.code_acceptable(code)
    if refus:
        return _page_code(request, compte, refus, 400)
    if code == config.CODE_INITIAL:
        return _page_code(request, compte, "C'est le code de départ : en choisir un autre.", 400)
    if code != confirmation:
        return _page_code(request, compte, "Les deux codes saisis sont différents.", 400)
    utilisateurs_service.definir_code(session.base(request), compte["id"], code,
                                      utilisateur_id=compte["id"])
    return RedirectResponse("/", status_code=303)


@routeur.post("/deconnexion", dependencies=[session.Protege])
def deconnexion(request: Request):
    session.fermer_session(request)
    return RedirectResponse("/connexion", status_code=303)
