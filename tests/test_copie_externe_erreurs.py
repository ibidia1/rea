"""La copie des sauvegardes hors du PC serveur, et le journal des erreurs.

Les sauvegardes automatiques sont sur le disque du PC serveur : elles ne
protègent pas d'un disque en panne. Une copie par jour part dans un dossier
hors du poste, et l'écran dit quand elle manque. Les erreurs du serveur,
elles, ne laissaient de trace que dans une fenêtre qu'on ferme.
"""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from test_web import _compte, _entrer, _jeton, client  # noqa: F401


@pytest.fixture()
def dehors(tmp_path, monkeypatch):
    cible = tmp_path / "cle-usb"
    monkeypatch.setenv("REA_COPIE_SAUVEGARDES", str(cible))
    return cible


def test_une_copie_par_jour_au_plus_et_quatorze_gardees(base, dehors):
    from rea.services import copie_externe

    copie_externe.brancher(base)
    copie_externe.brancher(base)  # deux branchements = un seul rappel
    assert base.apres_sauvegarde.count(copie_externe.apres_sauvegarde) == 1
    premiere = base.sauvegarder(motif="manuelle")
    assert (dehors / premiere.name).exists()
    seconde = base.sauvegarder(motif="manuelle")
    assert not (dehors / seconde.name).exists(), "moins de 20 h après : pas de seconde copie"
    t0 = datetime.now()
    for jour in range(16):
        fichier = dehors.parent / f"rea-2026{jour + 10:02d}01-000000-manuelle.db"
        fichier.write_bytes(b"x")
        copie_externe.copier(fichier, maintenant=t0 + timedelta(days=jour + 1))
    assert len(list(dehors.glob("rea-*.db*"))) == copie_externe.COPIES_GARDEES


def test_les_gels_et_exports_ne_partent_pas(base, dehors):
    from rea.services import copie_externe

    copie_externe.brancher(base)
    export = base.sauvegarder(motif="export")
    assert not dehors.exists() or not (dehors / export.name).exists()


def test_une_cle_absente_ne_fait_pas_echouer_la_sauvegarde(base, tmp_path, monkeypatch):
    from rea.services import copie_externe

    bloque = tmp_path / "fichier"
    bloque.write_text("pas un dossier")
    monkeypatch.setenv("REA_COPIE_SAUVEGARDES", str(bloque / "dessous"))
    copie_externe.brancher(base)
    assert base.sauvegarder(motif="manuelle").exists()
    etat = copie_externe.etat()
    assert etat["erreur"] and etat["en_retard"]


def test_l_ecran_dit_quand_aucune_copie_n_est_prevue_puis_copie(client, base, tmp_path, monkeypatch):
    from rea.services import copie_externe

    monkeypatch.delenv("REA_COPIE_SAUVEGARDES", raising=False)
    _compte(base, role="admin")
    _entrer(client)
    page = client.get("/administration/sauvegardes").text
    assert "Aucune copie hors du poste" in page
    cible = tmp_path / "disque-externe"
    r = client.post("/administration/sauvegardes/dossier-externe",
                    data={"dossier": str(cible), "csrf": _jeton(client, "/administration/sauvegardes")})
    assert r.status_code == 303 and copie_externe.dossier() == cible
    r = client.post("/administration/sauvegardes/copier",
                    data={"csrf": _jeton(client, "/administration/sauvegardes")})
    assert r.status_code == 303
    assert list(cible.glob("rea-*.db"))
    page = client.get("/administration/sauvegardes").text
    assert "Dernière copie le" in page and "plus de sept jours" not in page


def test_une_copie_vieille_de_huit_jours_se_signale(base, dehors):
    from rea.services import copie_externe

    fichier = base.sauvegarder(motif="manuelle")
    copie_externe.copier(fichier, forcer=True, maintenant=datetime.now() - timedelta(days=8))
    assert copie_externe.etat()["en_retard"]


def test_une_erreur_du_serveur_est_notee_et_lisible_par_l_administrateur(base, monkeypatch):
    from fastapi.testclient import TestClient

    from rea.services import erreurs
    from rea.web.app import creer_app
    from rea.web.modules.lits import vue as lits_vue

    _compte(base, role="admin")
    app = creer_app(lambda: base, cle="cle-de-test")

    def casse(_base):
        raise RuntimeError("panne simulée")

    monkeypatch.setattr(lits_vue, "tableau", casse)
    with TestClient(app, follow_redirects=False, raise_server_exceptions=False) as c:
        _entrer(c)
        page = c.get("/lits")
        assert page.status_code == 500
        assert "Erreur du logiciel" in page.text and "/lits" in page.text
        notee = erreurs.dernieres(1)[0]
        assert notee["type"] == "RuntimeError" and notee["chemin"] == "/lits"
        assert notee["compte"] == "Dr Test" and "panne simulée" in notee["pile"]
        journal = c.get("/administration/journal").text
        assert "RuntimeError" in journal and "panne simulée" in journal


def test_le_journal_des_erreurs_tourne(base, monkeypatch):
    from rea.services import erreurs

    monkeypatch.setattr(erreurs, "TAILLE_MAX", 2000)
    for i in range(40):
        erreurs.consigner(ValueError(f"erreur {i}"), chemin="/x", methode="GET", compte=None)
    fichiers = list(erreurs.fichier().parent.glob("erreurs.log*"))
    assert 1 < len(fichiers) <= erreurs.GENERATIONS + 1
    assert erreurs.dernieres(1)[0]["message"] == "erreur 39"


def test_un_dossier_relatif_est_refuse(client, base, monkeypatch):
    """« abc » se résoudrait dans le dossier du programme, que chaque mise à
    jour remplace : seul un chemin complet est accepté."""
    from rea.services import copie_externe

    monkeypatch.delenv("REA_COPIE_SAUVEGARDES", raising=False)
    _compte(base, role="admin")
    _entrer(client)
    r = client.post("/administration/sauvegardes/dossier-externe",
                    data={"dossier": "abc", "csrf": _jeton(client, "/administration/sauvegardes")})
    assert r.status_code == 303 and copie_externe.dossier() is None
    with pytest.raises(ValueError):
        copie_externe.definir_dossier("..\\copies")
