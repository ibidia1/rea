"""Les prises tombées avant l'arrivée, décidées ligne par ligne (option D,
validée par le service le 2 décembre 2026)."""

from __future__ import annotations

import re
from datetime import date, datetime, time

import pytest

from test_web import _compte, _entrer, _jeton, client  # noqa: F401

JOUR = date.today().isoformat()


@pytest.fixture()
def admis(base):
    """Admis aujourd'hui à 18 h 20 : Oméprazole ×1/j (8 h), Augmentin ×3/j
    (8, 16, 24 h), Paracétamol ×4/j (8, 14, 20, 2 h), Noradrénaline en PSE."""
    from rea.services import prescriptions, sejours

    pid = sejours.creer_patient(base, matricule="D-1", nom_affichage="Patient Arrivé",
                                date_naissance="1960-01-01", sexe="M")
    sid = sejours.creer_sejour(base, patient_id=pid, lit_admission=6, date_admission=JOUR,
                               heure_admission="18:20")
    ids = {}
    for produit, voie, rythme, dose, unite in (
            ("Oméprazole", "IV", "x1/j", 40, "mg"), ("Augmentin", "IV", "x3/j", 1, "g"),
            ("Paracétamol", "IV", "x4/j", 1, "g")):
        ids[produit] = prescriptions.ajouter_ligne(base, sejour_id=sid, voie=voie, produit=produit,
                                                   date_debut=JOUR, dose=dose, unite=unite,
                                                   rythme=rythme)
    ids["Noradrénaline"] = prescriptions.ajouter_ligne(
        base, sejour_id=sid, voie="PSE", produit="Noradrénaline", date_debut=JOUR, vitesse=5)
    return {"sid": sid, **ids}


def _sejour(base, sid):
    from rea.services import sejours

    return sejours.sejour_avec_patient(base, sid)


def test_les_lignes_concernees_et_leur_prochaine_prise(base, admis):
    from rea.services import premieres_prises

    concernees = {c["ligne"]["produit"]: c for c in
                  premieres_prises.lignes_concernees(base, _sejour(base, admis["sid"]), JOUR)}
    assert set(concernees) == {"Oméprazole", "Augmentin", "Paracétamol"}  # pas la seringue
    assert concernees["Oméprazole"]["tombees"] == (8,) and concernees["Oméprazole"]["prochaine"] is None
    assert concernees["Augmentin"]["tombees"] == (8, 16) and concernees["Augmentin"]["prochaine"] == 0
    assert concernees["Paracétamol"]["prochaine"] == 20
    assert all(c["texte"] == "1re prise à décider" for c in concernees.values())
    # Le lendemain, plus rien à décider.
    from datetime import timedelta
    demain = (date.today() + timedelta(days=1)).isoformat()
    assert premieres_prises.lignes_concernees(base, _sejour(base, admis["sid"]), demain) == []


def test_les_regles_de_la_decision(base, admis):
    from rea.services import premieres_prises as pp

    sejour = _sejour(base, admis["sid"])
    aug = admis["Augmentin"]
    with pytest.raises(ValueError, match="avant l'arrivée"):
        pp.decider(base, sejour, aug, JOUR, pp.DONNER, 16)
    with pytest.raises(ValueError, match="déjà une heure de prise"):
        pp.decider(base, sejour, aug, JOUR, pp.DONNER, 0)
    with pytest.raises(ValueError, match="avant l'arrivée, ou à l'arrivée"):
        pp.decider(base, sejour, aug, JOUR, pp.DEJA_RECUE, 20)
    with pytest.raises(ValueError, match="pas de prise tombée"):
        pp.decider(base, sejour, admis["Noradrénaline"], JOUR, pp.PROCHAIN)
    pp.decider(base, sejour, aug, JOUR, pp.DONNER, 18)
    assert pp.prises_ajoutees(base, admis["sid"], JOUR) == {aug: 18}
    # Une décision se remplace (une seule par ligne et par jour).
    pp.decider(base, sejour, aug, JOUR, pp.DEJA_RECUE, 16, "faite aux urgences")
    assert pp.prises_ajoutees(base, admis["sid"], JOUR) == {}
    assert pp.texte(pp.decisions(base, admis["sid"], JOUR)[aug]) == \
        "reçue à 16 h avant l'arrivée (faite aux urgences)"
    assert len(pp.a_decider(base, sejour, JOUR)) == 2


def test_la_feuille_porte_la_decision_et_la_premiere_dose(base, admis):
    from rea.services import pancarte
    from rea.services import premieres_prises as pp

    html = pancarte.generer_html(base, admis["sid"], JOUR)
    assert html.count("1re prise à décider") == 3
    pp.decider(base, _sejour(base, admis["sid"]), admis["Augmentin"], JOUR, pp.DONNER, 18)
    html = pancarte.generer_html(base, admis["sid"], JOUR)
    assert html.count("1re prise à décider") == 2 and "1re dose à 18 h" in html


def test_le_medecin_decide_sur_le_prescrit_l_infirmier_le_lit(client, base, admis, monkeypatch):
    from rea.services import premieres_prises as pp
    from rea.web.modules.poste import routes as poste_routes

    _compte(base)
    _entrer(client)
    url = f"/sejour/{admis['sid']}/prescrit?jour={JOUR}"
    page = client.get(url).text
    assert "Prises tombées avant l'arrivée (18:20) · 3 à décider" in page
    r = client.post(f"/sejour/{admis['sid']}/premiere-prise", data={
        "jour": JOUR, "ligne_id": admis["Augmentin"], "choix": "donner_a", "heure_donner_a": "18",
        "heure_deja_recue": "18", "csrf": _jeton(client, url)})
    assert r.status_code == 303
    assert pp.prises_ajoutees(base, admis["sid"], JOUR) == {admis["Augmentin"]: 18}
    assert "· 2 à décider" in client.get(url).text
    client.post("/deconnexion", data={"csrf": _jeton(client, url)})

    monkeypatch.setattr(poste_routes, "_maintenant", lambda: datetime.combine(date.today(), time(18, 30)))
    _compte(base, nom="Inf", role="infirmier")
    _entrer(client, nom="Inf")
    page = client.get(f"/poste/sejour/{admis['sid']}").text
    assert "1re dose — Augmentin" in page and f"18:00 · {date.today():%d/%m}" in page
    assert re.search(r"Oméprazole.*1re prise à décider par le médecin", page, re.S)
