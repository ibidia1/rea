"""Montage de l'application : sessions, sécurité, modules.

Aucune logique ici : chaque écran vit dans son
module (`rea/web/modules/<domaine>/`), qui s'inscrit dans `MODULES`.
"""

from __future__ import annotations

import secrets
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Callable

from fastapi import FastAPI, Request
from fastapi.responses import RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware

from .. import config
from ..database import Base, obtenir_base
from ..services import copie_externe, erreurs
from . import https, session
from .gabarits import rendre
from .modules.actes import routes as actes
from .modules.aide import routes as aide
from .modules.administration import routes as administration
from .modules.admission import routes as admission
from .modules.bilans import routes as bilans
from .modules.connexion import routes as connexion
from .modules.evolution import routes as evolution
from .modules.identite import routes as identite
from .modules.lits import routes as lits
from .modules.poste import routes as poste
from .modules.prescrit import routes as prescrit
from .modules.recherche import routes as recherche
from .modules.sortie import routes as sortie
from .modules.surveillance import routes as surveillance
from .modules.surveillant import routes as surveillant
from .modules.visite import routes as visite

ICI = Path(__file__).resolve().parent

#: Les modules montés, dans l'ordre. Ajouter un écran = ajouter son module ici.
MODULES = (connexion, lits, admission, identite, visite, prescrit, actes, bilans, evolution,
           sortie, recherche, administration, poste, surveillance, surveillant, aide)

#: Une session dure une garde : douze heures, puis il faut se reconnecter.
DUREE_SESSION_S = 12 * 3600

# Pas de script venu d'ailleurs, pas d'intégration dans le cadre d'un autre
# site. Les styles en ligne restent permis : HTMX en pose pour ses
# indicateurs de chargement.
_POLITIQUE = (
    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data:; font-src 'self'; frame-ancestors 'none'; "
    "form-action 'self'; base-uri 'none'"
)


def cle_de_session() -> str:
    """La clé qui signe les cookies de session, tirée au hasard une fois et
    gardée dans le dossier du service, à côté de `donnees/` (sans y toucher) :
    redémarrer ne déconnecte personne."""
    fichier = config.RACINE / ".cle_session_web"
    if fichier.exists():
        return fichier.read_text(encoding="utf-8").strip()
    fichier.parent.mkdir(parents=True, exist_ok=True)
    cle = secrets.token_urlsafe(48)
    fichier.write_text(cle, encoding="utf-8")
    try:
        fichier.chmod(0o600)
    except OSError:
        pass
    return cle


def creer_app(fabrique_base: Callable[[], Base] = obtenir_base,
              cle: str | None = None) -> FastAPI:
    @asynccontextmanager
    async def _cycle(_app):
        # Le logiciel du service (pas une base de test) : chaque sauvegarde
        # peut déclencher la copie du jour hors du poste.
        if fabrique_base is obtenir_base:
            copie_externe.brancher(obtenir_base())
        yield

    app = FastAPI(title="Réanimation polyvalente", docs_url=None, redoc_url=None,
                  openapi_url=None, lifespan=_cycle)
    app.state.obtenir_base = fabrique_base

    app.add_middleware(
        SessionMiddleware,
        secret_key=cle or cle_de_session(),
        session_cookie="rea_session",
        max_age=DUREE_SESSION_S,
        same_site="strict",
        # En HTTPS (certificat posé), le cookie ne part plus jamais en clair.
        https_only=https.actif(),
    )

    @app.middleware("http")
    async def entetes_de_securite(request: Request, appel_suivant):
        reponse = await appel_suivant(request)
        reponse.headers.setdefault("Content-Security-Policy", _POLITIQUE)
        reponse.headers.setdefault("X-Content-Type-Options", "nosniff")
        reponse.headers.setdefault("Referrer-Policy", "same-origin")
        if request.url.path.startswith("/static/"):
            reponse.headers.setdefault("Cache-Control", "public, max-age=3600")
        else:
            # Un dossier de patient ne reste pas dans le cache du navigateur.
            reponse.headers.setdefault("Cache-Control", "no-store")
        return reponse

    # Les polices IBM Plex, servies sans Internet depuis static/fonts.
    app.mount("/static/polices", StaticFiles(directory=ICI.parent.parent / "static" / "fonts"),
              name="polices")
    app.mount("/static", StaticFiles(directory=ICI / "static"), name="static")

    for module in MODULES:
        app.include_router(module.routeur)

    @app.get("/", include_in_schema=False)
    def accueil(request: Request):
        compte = session.compte_de_la_session(request)
        if compte is None:
            return RedirectResponse("/connexion", status_code=303)
        compte = session.avec_essai(request, compte)
        # L'infirmier arrive sur son poste ; qui prescrit, sur les lits.
        if session.peut(compte, "administrations") and not session.peut(compte, "dossier_ecrire"):
            return RedirectResponse("/poste", status_code=303)
        # Le surveillant arrive sur son écran ; qui signe les protocoles
        # (senior, administrateur), sur les lits.
        if session.peut(compte, "supervision") and not session.peut(compte, "protocoles"):
            return RedirectResponse("/surveillant", status_code=303)
        if session.peut(compte, "dossier_lire"):
            return RedirectResponse("/lits", status_code=303)
        return rendre(request, "a_venir.html", {
            "titre": "Rien à afficher",
            "texte": "Ce rôle n'ouvre aucun écran. Demander à un administrateur "
                     "de vérifier son rôle.",
        }, compte=compte)

    @app.exception_handler(session.NonConnecte)
    def _non_connecte(request: Request, _exc):
        if request.headers.get("hx-request"):
            # Une requête HTMX ne suit pas une redirection pour toute la page :
            # on lui demande de recharger sur l'écran de connexion.
            reponse = RedirectResponse("/connexion", status_code=303)
            reponse.headers["HX-Redirect"] = "/connexion"
            return reponse
        return RedirectResponse("/connexion", status_code=303)

    @app.exception_handler(session.Verrouille)
    def _verrouille(request: Request, _exc):
        """L'écran se verrouille : on y revient après le code. Une saisie
        envoyée pendant le verrou n'est pas enregistrée — on le dit, plutôt
        que de laisser croire qu'elle l'a été."""
        if request.method == "GET" and not request.headers.get("hx-request"):
            suite = request.url.path + (f"?{request.url.query}" if request.url.query else "")
        else:
            referent = request.headers.get("referer") or ""
            hote = f"{request.url.scheme}://{request.url.netloc}"
            suite = referent[len(hote):] if referent.startswith(hote + "/") else "/"
            if request.method != "GET" and not request.headers.get("x-rea-battement"):
                session.annoncer(request, "L'écran s'était verrouillé : la dernière saisie "
                                 "n'a pas été enregistrée. La refaire.", "alerte")
        # La première page refusée est celle où l'on revient : les suivantes
        # (un rechargement, un autre onglet) ne la remplacent pas.
        request.session.setdefault(session.CLE_SUITE, suite)
        reponse = RedirectResponse("/verrou", status_code=303)
        if request.headers.get("hx-request"):
            reponse.headers["HX-Redirect"] = "/verrou"
        return reponse

    @app.exception_handler(session.RienDeNeuf)
    def _rien_de_neuf(_request: Request, _exc):
        return Response(status_code=204)

    @app.exception_handler(session.CodeProvisoire)
    def _code_provisoire(_request: Request, _exc):
        return RedirectResponse("/connexion/code", status_code=303)

    @app.exception_handler(session.Interdit)
    def _interdit(request: Request, exc: session.Interdit):
        return rendre(request, "erreur.html", {
            "titre": "Accès refusé",
            "texte": "Ce compte n'a pas le droit d'ouvrir cette page. Demander à "
                     "un administrateur de vérifier son rôle.",
        }, statut=403)

    @app.exception_handler(session.JetonInvalide)
    def _jeton(request: Request, _exc):
        return rendre(request, "erreur.html", {
            "titre": "Formulaire expiré",
            "texte": "Ce formulaire vient d'une page trop ancienne ou d'une autre "
                     "session. Revenir en arrière, recharger la page, puis "
                     "recommencer.",
        }, statut=400)

    @app.exception_handler(Exception)
    def _erreur(request: Request, exc: Exception):
        """Une erreur du logiciel : notée dans le journal des erreurs (lisible
        dans Administration → Journal), et dite en clair, avec son heure, pour
        qu'on la retrouve."""
        compte = None
        try:
            compte = session.compte_de_la_session(request)
        except Exception:  # noqa: BLE001 — la page d'erreur ne doit jamais casser
            pass
        ligne = erreurs.consigner(exc, chemin=request.url.path, methode=request.method,
                                  compte=(compte or {}).get("nom"))
        try:
            return rendre(request, "erreur.html", {
                "titre": "Erreur du logiciel",
                "texte": f"Ce qui était demandé n'a pas pu se faire. L'erreur est notée "
                         f"({ligne['le'][11:16]}, {request.url.path}) dans le journal des "
                         "erreurs de l'administrateur. Revenir en arrière et réessayer ; "
                         "si elle revient, prévenir l'administrateur.",
            }, statut=500, compte=compte)
        except Exception:  # noqa: BLE001
            return Response("Erreur du logiciel, notée dans le journal des erreurs.",
                            status_code=500, media_type="text/plain; charset=utf-8")

    return app
