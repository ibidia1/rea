"""Qui est connecté, ce qu'il a le droit de faire, et le jeton qui protège
chaque formulaire.

Le compte est **relu en base à chaque requête** — l'interface Streamlit le
gardait en mémoire de session : un compte désactivé, ou dont le rôle
changeait, gardait ses droits jusqu'à la déconnexion. Ici il les perd à la
requête suivante.
"""

from __future__ import annotations

import hmac
import secrets
import time
from datetime import datetime
from typing import Annotated

from fastapi import Depends, Request

from ..database import Base
from ..models import droits as dom_droits
from ..services import utilisateurs as utilisateurs_service

CLE_UTILISATEUR = "uid"
CLE_JETON = "csrf"
CLE_MESSAGES = "messages"
CLE_ESSAI = "role_essai"
CLE_ACTIVITE = "vu"
CLE_VERROU = "verrou"
CLE_SUITE = "suite"

#: Sans geste pendant dix minutes, l'écran se verrouille et redemande le
#: code (Dossier NéoParcours §13.3). Un téléphone posé sur un chariot, un PC
#: laissé ouvert au poste de soins : le dossier ne reste pas offert au
#: suivant. La session, elle, dure toujours la garde (douze heures).
VERROU_SECONDES = 10 * 60


class NonConnecte(Exception):
    """Aucune session : on renvoie vers l'écran de connexion."""


class CodeProvisoire(Exception):
    """Le compte porte encore le code de départ, public : il doit en choisir
    un autre avant d'ouvrir quoi que ce soit."""


class Interdit(Exception):
    """Connecté, mais ce rôle n'a pas ce droit."""

    def __init__(self, droit: str):
        super().__init__(droit)
        self.droit = droit


class Verrouille(Exception):
    """Trop longtemps sans geste : le code est redemandé, la session reste."""


class RienDeNeuf(Exception):
    """Rafraîchissement automatique d'un écran qui n'a pas changé : 204."""


class JetonInvalide(Exception):
    """Formulaire sans jeton, ou avec celui d'une autre session."""


def base(request: Request) -> Base:
    return request.app.state.obtenir_base()


BaseDep = Annotated[Base, Depends(base)]


# -- le compte ------------------------------------------------------------------

def compte_de_la_session(request: Request) -> dict | None:
    """Le compte connecté, relu en base ; None s'il n'existe plus ou a été
    désactivé (et la session est alors vidée)."""
    uid = request.session.get(CLE_UTILISATEUR)
    if not uid:
        return None
    compte = utilisateurs_service.par_id(base(request), uid)
    if compte is None or not compte.get("actif"):
        request.session.clear()
        return None
    return compte


def ouvrir_session(request: Request, compte: dict) -> None:
    """Une session neuve à chaque connexion : rien de la session d'avant —
    ni son jeton, ni un identifiant planté par un tiers — ne survit."""
    request.session.clear()
    request.session[CLE_UTILISATEUR] = compte["id"]
    request.session[CLE_JETON] = secrets.token_urlsafe(32)
    request.session[CLE_ACTIVITE] = int(_maintenant())


def fermer_session(request: Request) -> None:
    request.session.clear()


def connecte(request: Request) -> dict:
    compte = compte_de_la_session(request)
    if compte is None:
        raise NonConnecte()
    if compte.get("code_provisoire"):
        raise CodeProvisoire()
    surveiller_inactivite(request, compte)
    if (request.headers.get("x-rea-battement")
            and request.headers.get("x-rea-revision") == revision(request)):
        # Après le verrou : un écran verrouillé reçoit la redirection, pas 204.
        raise RienDeNeuf()
    return avec_essai(request, compte)


def revision(request: Request) -> str:
    """Ce qui fait changer un écran : toute écriture en base, et le passage
    du temps (une prise devient « en retard » sans que rien ne soit écrit) —
    d'où le quart d'heure dans la révision."""
    maintenant = datetime.now()
    return f"{base(request).revision()}-{maintenant:%Y%m%d%H}{maintenant.minute // 15}"


def _maintenant() -> float:
    return time.time()


def surveiller_inactivite(request: Request, compte: dict) -> None:
    """Verrouille la session restée sans geste plus de `VERROU_SECONDES`.

    Un compte sans code n'a rien à redemander : il n'est pas verrouillé (son
    nom se choisit déjà dans une liste). Les rafraîchissements automatiques
    d'un écran (`X-Rea-Battement`) ne comptent pas comme un geste — sinon un
    écran qui se met à jour tout seul ne se verrouillerait jamais."""
    maintenant = _maintenant()
    if not compte.get("pin"):
        request.session[CLE_ACTIVITE] = int(maintenant)
        return
    dernier = request.session.get(CLE_ACTIVITE)
    if request.session.get(CLE_VERROU) or (
            dernier is not None and maintenant - dernier > VERROU_SECONDES):
        request.session[CLE_VERROU] = True
        raise Verrouille()
    if not request.headers.get("x-rea-battement"):
        request.session[CLE_ACTIVITE] = int(maintenant)


def deverrouiller(request: Request) -> str:
    """Lève le verrou ; rend la page où revenir."""
    request.session.pop(CLE_VERROU, None)
    request.session[CLE_ACTIVITE] = int(_maintenant())
    suite = request.session.pop(CLE_SUITE, None) or "/"
    return suite if suite.startswith("/") and not suite.startswith("//") else "/"


def avec_essai(request: Request, compte: dict) -> dict:
    """Un administrateur peut voir l'application **comme** un autre rôle.

    L'essai ne fait que **retirer** des droits — seul un administrateur
    l'ouvre, et il les a tous — et ne change **jamais** l'identité qui signe :
    une observation signée du nom d'un infirmier qui ne l'a pas écrite serait
    un faux dans un dossier médical. `id` reste celui de l'administrateur."""
    essai = request.session.get(CLE_ESSAI)
    if not essai:
        return compte
    if not dom_droits.peut(compte.get("role"), "comptes") or essai not in dom_droits.roles():
        request.session.pop(CLE_ESSAI, None)
        return compte
    return {**compte, "role": essai, "role_reel": compte["role"]}


def commencer_essai(request: Request, role: str | None) -> None:
    if role:
        request.session[CLE_ESSAI] = role
    else:
        request.session.pop(CLE_ESSAI, None)


Connecte = Annotated[dict, Depends(connecte)]


def peut(compte: dict | None, droit: str) -> bool:
    return bool(compte) and dom_droits.peut(compte.get("role"), droit)


def exiger(droit: str):
    """Dépendance de route : le compte connecté doit avoir ce droit. Le menu
    ne fait que cacher ; c'est ici que la porte se ferme."""

    def verifier(compte: Connecte) -> dict:
        if not peut(compte, droit):
            raise Interdit(droit)
        return compte

    return verifier


# -- les messages d'une page à la suivante -----------------------------------------

def annoncer(request: Request, texte: str, sens: str = "ok") -> None:
    """Un message à afficher sur la page suivante — celle où l'on revient
    après avoir enregistré. `sens` : ok, info, attention, alerte."""
    messages = list(request.session.get(CLE_MESSAGES, []))
    messages.append([sens, texte])
    request.session[CLE_MESSAGES] = messages[-8:]


def messages(request: Request) -> list[list[str]]:
    return request.session.pop(CLE_MESSAGES, [])


# -- le jeton anti-falsification --------------------------------------------------

def jeton(request: Request) -> str:
    """Le jeton de la session, créé au premier besoin (l'écran de connexion
    en a besoin avant qu'aucun compte ne soit connecté)."""
    valeur = request.session.get(CLE_JETON)
    if not valeur:
        valeur = secrets.token_urlsafe(32)
        request.session[CLE_JETON] = valeur
    return valeur


async def verifier_jeton(request: Request) -> None:
    """Toute requête qui écrit doit rapporter le jeton de sa session : dans
    le formulaire (`csrf`) ou, pour HTMX, dans l'en-tête `X-CSRF-Token`. Une
    page d'un autre site ne peut pas le connaître."""
    attendu = request.session.get(CLE_JETON)
    recu = request.headers.get("x-csrf-token")
    if recu is None:
        formulaire = await request.form()
        recu = formulaire.get("csrf")
    if not attendu or not recu or not hmac.compare_digest(str(recu), str(attendu)):
        raise JetonInvalide()


Protege = Depends(verifier_jeton)
