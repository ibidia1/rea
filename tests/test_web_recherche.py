"""La nouvelle interface : recherche et indicateurs."""

from __future__ import annotations

from datetime import timedelta

import pytest

from test_web import AUJOURDHUI, _compte, _entrer, _jeton, _patient, client  # noqa: F401


@pytest.fixture()
def cohorte(base):
    from rea.services import dispositifs, sejours

    ids = []
    for n in range(6):
        sid = _patient(base, lit=1 + n, nom=f"P{n}")
        dispositifs.poser(base, sejour_id=sid, type_="intubation",
                          date_pose=(AUJOURDHUI - timedelta(days=3)).isoformat())
        if n % 2:
            sejours.cloturer_sejour(base, sid, date_heure_sortie=f"{AUJOURDHUI.isoformat()}T10:00",
                                    mode_sortie="deces" if n == 1 else "domicile")
        ids.append(sid)
    return ids


@pytest.mark.parametrize("vue", ["descriptif", "indicateurs", "mois", "gravite", "croisements",
                                 "apyrexie", "antibiotiques", "qualite", "methode", "export"])
def test_chaque_vue_s_affiche(client, base, cohorte, vue):
    _compte(base)
    _entrer(client)
    page = client.get(f"/recherche?vue={vue}")
    assert page.status_code == 200, page.text[:500]
    assert "6 séjours" in page.text


def test_filtrer_la_cohorte(client, base, cohorte):
    _compte(base)
    _entrer(client)
    page = client.get("/recherche?vue=descriptif&statut=clos")
    assert "3 séjours" in page.text and "séjours clos" in page.text
    page = client.get("/recherche?vue=indicateurs&statut=decedes")
    assert "1 séjour" in page.text


def test_croiser(client, base, cohorte):
    _compte(base)
    _entrer(client)
    page = client.get("/recherche?vue=croisements&resultat=duree_sejour&famille=Dossier&facteur=age")
    assert page.status_code == 200
    page = client.get("/recherche?vue=croisements&resultat=deces&famille=Dossier&facteur=age&seuils=abc")
    assert "Seuils illisibles" in page.text or "Choisir un facteur" in page.text


def test_un_infirmier_n_a_pas_la_recherche(client, base):
    _compte(base, nom="IDE", role="infirmier")
    _entrer(client, nom="IDE")
    assert client.get("/recherche").status_code == 403


def test_exporter_et_geler(client, base, cohorte, tmp_path):
    _compte(base)
    _entrer(client)
    url = "/recherche?vue=export"
    r = client.post("/recherche/export", data={"filtres": "statut=clos", "motif": "essai",
                                               "action": "exporter", "csrf": _jeton(client, url)})
    assert r.status_code == 303
    assert "Export écrit" in client.get(r.headers["location"]).text
    r = client.post("/recherche/export", data={"filtres": "", "action": "geler", "csrf": _jeton(client, url)})
    assert "Base gelée" in client.get(r.headers["location"]).text
