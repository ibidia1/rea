"""Aucune route ne plante sur une entrée invalide — elle refuse, proprement.

Technique de test : partition d'équivalence des entrées invalides et
devinette d'erreurs (ISO/IEC/IEEE 29119-4, §5.2.1 et §5.4.1). Chaque route du
logiciel — lue dans les routeurs eux-mêmes, pour qu'une route ajoutée demain
soit testée sans qu'on y pense — reçoit des identifiants inconnus, des dates
impossibles, des heures hors du cadran, des nombres négatifs ou démesurés,
du texte là où l'on attend un nombre. Elle peut refuser (4xx), renvoyer
ailleurs (303) ou ignorer ; elle ne doit jamais répondre 500 : sur le poste
du service, une erreur 500 est une page blanche au milieu d'une saisie.
"""

from __future__ import annotations

import inspect
import re
import sys
from pathlib import Path

import pytest

from test_web import _entrer, _jeton

RACINE = Path(__file__).resolve().parent.parent

#: Les valeurs invalides essayées dans chaque champ, chaque paramètre.
INVALIDES = ("", "abc", "-1", "99999999999", "2026-13-45", "12:99", "<script>", "x" * 300)


def _routes():
    from rea.web import app

    for module in app.MODULES:
        for route in module.routeur.routes:
            if hasattr(route, "methods"):
                yield route


def _chemin(route, valeur_id: str) -> str:
    chemin = route.path
    for nom in route.param_convertors:
        chemin = chemin.replace("{" + nom + "}", valeur_id)
    return chemin


_LU = re.compile(r'(?:form|q|formulaire|query_params)(?:\.get(?:list)?\(|\[)"([a-z_0-9]+)"')


def _champs(route) -> list[str]:
    """Les paramètres déclarés, plus les champs que le module lit à la main
    dans le formulaire (`form.get("dose")`) — un sur-ensemble, c'est voulu."""
    noms = {p.alias for p in route.dependant.query_params}
    noms |= {p.alias for p in route.dependant.body_params}
    dossier = Path(inspect.getfile(route.endpoint)).parent
    for fichier in dossier.glob("*.py"):
        noms |= set(_LU.findall(fichier.read_text(encoding="utf-8")))
    return sorted(noms - {"csrf"})


@pytest.fixture()
def client(base):
    """Un client qui reçoit la réponse 500 au lieu de l'exception : on veut
    compter toutes les pannes d'un passage, pas s'arrêter à la première."""
    from fastapi.testclient import TestClient

    from rea.web.app import creer_app

    app = creer_app(lambda: base, cle="cle-de-test")
    with TestClient(app, follow_redirects=False, raise_server_exceptions=False) as c:
        yield c


@pytest.fixture()
def service(base, tmp_path, monkeypatch):
    """La base de démonstration, et des copies des dossiers regles/ et
    protocoles/ : les formulaires de l'administration y écrivent des
    fichiers, jamais dans ceux du dépôt."""
    from rea import aides, protocoles

    for nom, dossier in (("regles", aides.DOSSIER), ("protocoles", protocoles.config.DOSSIER_PROTOCOLES)):
        copie = tmp_path / nom
        copie.mkdir()
        for fichier in dossier.glob("*.json"):
            (copie / fichier.name).write_bytes(fichier.read_bytes())
    monkeypatch.setattr(aides, "DOSSIER", tmp_path / "regles")
    # Un chemin relatif saisi dans un formulaire ne doit jamais atterrir dans
    # le dépôt : on travaille depuis un dossier jetable.
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(protocoles.config, "DOSSIER_PROTOCOLES", tmp_path / "protocoles")
    aides.recharger()
    protocoles._tous.cache_clear()
    sys.path.insert(0, str(RACINE / "outils"))
    import base_demonstration

    yield base_demonstration.construire(base)
    aides.recharger()
    protocoles._tous.cache_clear()


class _Pannes(list):
    """Toutes les pannes d'un passage, pas seulement la première."""

    def noter(self, reponse, quoi: str) -> None:
        if reponse.status_code >= 500:
            self.append(f"{quoi} → {reponse.status_code}")

    def verifier(self) -> None:
        assert not self, f"{len(self)} réponse(s) 500 :\n" + "\n".join(self[:60])


@pytest.mark.parametrize("nom", ["Démo — Senior", "Démo — Infirmière de jour",
                                 "Démo — Administrateur"])
def test_aucune_page_ne_plante_sur_des_parametres_invalides(client, service, nom):
    import base_demonstration

    _entrer(client, nom, base_demonstration.CODE_DEMONSTRATION)
    sid = service["polytrauma"]
    pannes = _Pannes()
    for route in _routes():
        if "GET" not in route.methods or route.path in ("/verrou",):
            continue
        for valeur_id in (sid, "inconnu", "0"):
            chemin = _chemin(route, valeur_id)
            pannes.noter(client.get(chemin), chemin)
            champs = _champs(route)
            for valeur in INVALIDES if champs else ():
                pannes.noter(client.get(chemin, params=dict.fromkeys(champs, valeur)),
                          f"GET {chemin} tous les paramètres = {valeur[:20]!r}")
            if not route.param_convertors:
                break
    pannes.verifier()


@pytest.mark.parametrize("nom", ["Démo — Senior", "Démo — Infirmière de jour",
                                 "Démo — Administrateur"])
def test_aucun_formulaire_ne_plante_sur_des_valeurs_invalides(client, service, nom):
    import base_demonstration

    _entrer(client, nom, base_demonstration.CODE_DEMONSTRATION)
    jeton = _jeton(client, "/lits")
    sid = service["polytrauma"]
    pannes = _Pannes()
    for route in _routes():
        if "POST" not in route.methods or route.path in ("/deconnexion", "/verrou",
                                                         "/essai/terminer"):
            continue
        champs = _champs(route)
        for valeur_id in (sid, "inconnu"):
            chemin = _chemin(route, valeur_id)
            pannes.noter(client.post(chemin, data={"csrf": jeton}), f"POST {chemin} (vide)")
            for valeur in INVALIDES:
                donnees = {champ: valeur for champ in champs} | {"csrf": jeton}
                pannes.noter(client.post(chemin, data=donnees),
                          f"POST {chemin} tous les champs = {valeur[:20]!r}")
            if not route.param_convertors:
                break
    pannes.verifier()
