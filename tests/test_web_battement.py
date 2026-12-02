"""Les écrans qui se rafraîchissent seuls : 204 quand rien n'a bougé."""

from __future__ import annotations

import re

from test_web import _compte, _entrer, _jeton, _patient, client  # noqa: F401


def _revision(page: str) -> str:
    return re.search(r'"X-Rea-Revision": "([^"]+)"', page).group(1)


def test_rien_de_neuf_puis_un_changement(client, base):
    _compte(base)
    _entrer(client)
    page = client.get("/lits").text
    assert 'id="vivant" data-rafraichi' in page and 'hx-trigger="battement from:body"' in page
    entetes = {"HX-Request": "true", "X-Rea-Battement": "1", "X-Rea-Revision": _revision(page)}
    assert client.get("/lits", headers=entetes).status_code == 204
    _patient(base)
    r = client.get("/lits", headers=entetes)
    assert r.status_code == 200 and "Patient Web" in r.text


def test_le_battement_ne_mange_pas_les_messages(client, base):
    _compte(base)
    _entrer(client)
    client.post("/mon-code", data={"actuel": "code-1234", "nouveau": "nouveau-123",
                                   "confirmation": "nouveau-123", "csrf": _jeton(client, "/mon-code")})
    r = client.get("/lits", headers={"HX-Request": "true", "X-Rea-Battement": "1",
                                     "X-Rea-Revision": "ancienne"})
    assert "Code enregistré" not in r.text
    assert "Code enregistré" in client.get("/lits").text


def test_un_formulaire_n_est_pas_rafraichi(client, base):
    _compte(base, nom="Inf", role="infirmier")
    _entrer(client, nom="Inf")
    sid = _patient(base)
    assert "data-rafraichi" in client.get(f"/poste/sejour/{sid}").text
    assert "data-rafraichi" not in client.get(f"/poste/sejour/{sid}?vue=surveiller").text
