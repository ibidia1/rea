"""HTTPS sur le Wi-Fi du service, dès qu'un certificat est posé.

En HTTP, les codes d'accès circulent en clair sur le réseau du service.
Déposer `certificat.pem` et `cle.pem` dans `https/` à côté des données
suffit ; sans eux, rien ne change.
"""

from __future__ import annotations


def _poser(base_dir):
    dossier = base_dir / "https"
    dossier.mkdir()
    (dossier / "certificat.pem").write_text("certificat")
    (dossier / "cle.pem").write_text("cle")
    return dossier


def test_sans_certificat_le_logiciel_reste_en_http(base, monkeypatch):
    from rea.web import https

    monkeypatch.delenv("REA_CERTIFICAT", raising=False)
    assert https.fichiers() is None and not https.actif()


def test_un_certificat_pose_passe_en_https_et_le_cookie_ne_part_plus_en_clair(base, monkeypatch):
    from rea import config
    from rea.web import __main__ as lanceur
    from rea.web import https
    from rea.web.app import creer_app

    monkeypatch.delenv("REA_CERTIFICAT", raising=False)
    dossier = _poser(config.RACINE)
    assert https.fichiers() == (dossier / "certificat.pem", dossier / "cle.pem")

    app = creer_app(lambda: base, cle="cle-de-test")
    session_mw = next(m for m in app.user_middleware if m.cls.__name__ == "SessionMiddleware")
    assert session_mw.kwargs["https_only"] is True

    lance = {}
    monkeypatch.setattr(lanceur.uvicorn, "run", lambda *a, **k: lance.update(k))
    lanceur.main()
    assert lance["ssl_certfile"].endswith("certificat.pem")
    assert lance["ssl_keyfile"].endswith("cle.pem")


def test_un_seul_des_deux_fichiers_ne_suffit_pas(base, monkeypatch):
    from rea import config
    from rea.web import https

    monkeypatch.delenv("REA_CERTIFICAT", raising=False)
    dossier = _poser(config.RACINE)
    (dossier / "cle.pem").unlink()
    assert https.fichiers() is None


def test_les_chemins_peuvent_venir_de_l_environnement(base, tmp_path, monkeypatch):
    from rea.web import https

    certificat, cle = tmp_path / "c.pem", tmp_path / "k.pem"
    certificat.write_text("c")
    cle.write_text("k")
    monkeypatch.setenv("REA_CERTIFICAT", str(certificat))
    monkeypatch.setenv("REA_CLE_CERTIFICAT", str(cle))
    assert https.fichiers() == (certificat, cle)
