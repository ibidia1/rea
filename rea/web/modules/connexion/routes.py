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
from fastapi.responses import RedirectResponse, Response

from .... import config
from ....services import utilisateurs as utilisateurs_service
from ... import session
from ...gabarits import rendre

routeur = APIRouter()


def _page(request: Request, *, erreur: str | None = None, nom_choisi: str = "",
          statut: int = 200, ouvrir: str | None = None):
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
        "tous_les_noms": [u["nom"] for u in utilisateurs_service.actifs(base)],
        "sans_administrateur": utilisateurs_service.sans_administrateur(base),
        "rien_n_est_protege": utilisateurs_service.rien_n_est_protege(base),
        "nom_initial": config.COMPTE_INITIAL_NOM,
        "ouvrir": ouvrir,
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


@routeur.post("/connexion/code-oublie", dependencies=[session.Protege])
def code_oublie(request: Request, nom: str = Form("")):
    """« J'ai oublié mon code » — une **demande**, pas une remise à zéro : ce
    serait une porte ouverte à qui saurait un nom. L'administrateur la voit
    dans Administration → Comptes et y répond en connaissance de cause."""
    base = session.base(request)
    compte = next((u for u in utilisateurs_service.actifs(base) if u["nom"] == nom), None)
    if compte is None:
        return _page(request, erreur="Choisir son nom dans la liste.", statut=400,
                     ouvrir="oubli")
    utilisateurs_service.demander_un_code(base, compte["id"])
    session.annoncer(request, f"Demande déposée pour « {nom} ». Prévenir un administrateur : "
                     "il la traitera depuis Administration → Comptes, et vous donnera un "
                     "code provisoire.", "info")
    return RedirectResponse("/connexion", status_code=303)


@routeur.post("/connexion/designer-administrateur", dependencies=[session.Protege])
def designer_administrateur(request: Request, mode: str = Form("existant"), nom: str = Form(""),
                            code: str = Form(""), nouveau: str = Form("")):
    """La base a des comptes mais aucun administrateur : personne ne pourrait
    en créer un. Cette porte ne s'ouvre que dans ce cas, et il faut le code
    du compte que l'on promeut — promouvoir ne donne rien de plus que ce
    qu'on avait."""
    base = session.base(request)
    if not utilisateurs_service.sans_administrateur(base):
        return RedirectResponse("/connexion", status_code=303)
    try:
        if mode == "initial":
            identifiant = utilisateurs_service.creer_compte_initial(base)
        else:
            compte = next((u for u in utilisateurs_service.actifs(base) if u["nom"] == nom), None)
            if compte is None:
                return _page(request, erreur="Choisir un compte.", statut=400, ouvrir="admin")
            reste = utilisateurs_service.blocage_restant(nom)
            if reste:
                return _page(request, statut=429, ouvrir="admin", erreur=(
                    f"Trop d'essais ratés sur ce compte. Réessayer dans {reste} minute(s)."))
            try:
                utilisateurs_service.designer_administrateur(base, compte["id"], code=code,
                                                             nouveau_code=nouveau or None)
            except ValueError:
                if compte["pin"]:
                    utilisateurs_service.noter_echec(nom)
                raise
            identifiant = compte["id"]
    except ValueError as erreur:
        return _page(request, erreur=str(erreur), statut=400, ouvrir="admin")
    session.ouvrir_session(request, utilisateurs_service.par_id(base, identifiant))
    return RedirectResponse("/", status_code=303)


@routeur.get("/mon-code")
def mon_code(request: Request, compte: session.Connecte):
    return _page_mon_code(request, compte)


def _page_mon_code(request: Request, compte: dict, erreur: str | None = None, statut: int = 200):
    reel = utilisateurs_service.par_id(session.base(request), compte["id"])
    return rendre(request, "connexion/mon_code.html", {
        "a_un_code": bool(reel and reel["pin"]), "erreur": erreur}, statut=statut, compte=compte)


@routeur.post("/mon-code", dependencies=[session.Protege])
def changer_mon_code(request: Request, compte: session.Connecte, actuel: str = Form(""),
                     nouveau: str = Form(""), confirmation: str = Form("")):
    """Chacun pose et change son propre code : un code que son propriétaire
    choisit n'est connu que de lui — c'est la différence entre un rôle qui
    organise l'écran et une identité qui signe."""
    base = session.base(request)
    reel = utilisateurs_service.par_id(base, compte["id"])
    if reel["pin"]:
        reste = utilisateurs_service.blocage_restant(reel["nom"])
        if reste:
            return _page_mon_code(request, compte, f"Trop d'essais ratés. Réessayer dans "
                                  f"{reste} minute(s).", 429)
        if not utilisateurs_service.code_correct(actuel, reel["pin"]):
            utilisateurs_service.noter_echec(reel["nom"])
            return _page_mon_code(request, compte, "Code actuel incorrect.", 400)
    refus = utilisateurs_service.code_acceptable(nouveau)
    if refus:
        return _page_mon_code(request, compte, refus, 400)
    if nouveau == config.CODE_INITIAL:
        return _page_mon_code(request, compte, "C'est le code de départ : en choisir un autre.", 400)
    if nouveau != confirmation:
        return _page_mon_code(request, compte, "Les deux codes saisis sont différents.", 400)
    utilisateurs_service.oublier_echecs(reel["nom"])
    utilisateurs_service.definir_code(base, reel["id"], nouveau, utilisateur_id=reel["id"])
    session.annoncer(request, "Code enregistré.")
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


@routeur.get("/verrou")
def verrou(request: Request):
    compte = session.compte_de_la_session(request)
    if compte is None:
        return RedirectResponse("/connexion", status_code=303)
    if not compte.get("pin"):
        # Rien à redemander : un compte sans code ne se verrouille pas.
        return RedirectResponse("/", status_code=303)
    # Ouvrir cette page verrouille : c'est le bouton « Verrouiller » de
    # l'en-tête, et la destination du script quand l'écran reste sans geste.
    if not request.session.get(session.CLE_VERROU):
        request.session[session.CLE_VERROU] = True
        referent = request.headers.get("referer") or ""
        hote = f"{request.url.scheme}://{request.url.netloc}"
        if referent.startswith(hote + "/") and session.CLE_SUITE not in request.session:
            request.session[session.CLE_SUITE] = referent[len(hote):]
    return _page_verrou(request, compte)


def _page_verrou(request: Request, compte: dict, erreur: str | None = None, statut: int = 200):
    # `compte={}` : l'écran verrouillé ne montre ni menu ni dossier, seulement
    # à qui appartient la session.
    return rendre(request, "connexion/verrou.html", {
        "nom": compte["nom"], "erreur": erreur,
        "minutes": session.VERROU_SECONDES // 60}, statut=statut, compte={})


@routeur.post("/verrou", dependencies=[session.Protege])
def deverrouiller(request: Request, code: str = Form("")):
    compte = session.compte_de_la_session(request)
    if compte is None:
        return RedirectResponse("/connexion", status_code=303)
    reste = utilisateurs_service.blocage_restant(compte["nom"])
    if reste:
        return _page_verrou(request, compte, f"Trop d'essais ratés. Réessayer dans {reste} "
                            "minute(s), ou changer d'utilisateur.", 429)
    if not utilisateurs_service.code_correct(code, compte["pin"]):
        utilisateurs_service.noter_echec(compte["nom"])
        return _page_verrou(request, compte, "Code d'accès incorrect.", 400)
    utilisateurs_service.oublier_echecs(compte["nom"])
    return RedirectResponse(session.deverrouiller(request), status_code=303)


@routeur.post("/activite", dependencies=[session.Protege])
def activite(compte: session.Connecte):
    """Un geste à l'écran (frappe, toucher) sans requête : la page le signale
    au plus une fois par minute, pour qu'un long formulaire en cours de
    saisie ne se verrouille pas sous les doigts de celui qui le remplit."""
    return Response(status_code=204)


@routeur.post("/deconnexion", dependencies=[session.Protege])
def deconnexion(request: Request):
    session.fermer_session(request)
    return RedirectResponse("/connexion", status_code=303)
