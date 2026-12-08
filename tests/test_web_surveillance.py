"""La nouvelle interface : la surveillance horaire et ses alertes."""

from __future__ import annotations

from datetime import datetime, time, timedelta

import pytest

from test_web import AUJOURDHUI, _compte, _entrer, _jeton, client  # noqa: F401

JOUR = AUJOURDHUI.isoformat()


@pytest.fixture()
def heure(monkeypatch):
    from rea.web.modules.poste import routes

    monkeypatch.setattr(routes, "_maintenant", lambda: datetime.combine(AUJOURDHUI, time(9, 30)))


@pytest.fixture()
def sid(base):
    from rea.services import sejours

    pid = sejours.creer_patient(base, matricule="S-5", nom_affichage="Patient Surveillé",
                                date_naissance="1960-01-01", sexe="M")
    return sejours.creer_sejour(base, patient_id=pid, lit_admission=5, poids_kg=60,
                                date_admission=(AUJOURDHUI - timedelta(days=2)).isoformat())


def _infirmier(client, base):
    _compte(base, nom="Inf Amel", role="infirmier")
    _entrer(client, nom="Inf Amel")


def _relever(client, sid, heure, **valeurs):
    donnees = {f"v:{k}": v for k, v in valeurs.items()}
    return client.post(f"/poste/sejour/{sid}/releve", data={
        **donnees, "heure": str(heure), "csrf": _jeton(client, f"/poste/sejour/{sid}")})


def test_le_releve_montre_la_norme_et_la_valeur_precedente(client, base, heure, sid):
    from rea.services import constantes

    constantes.enregistrer(base, sid, JOUR, 8, {"fc": 118})
    _infirmier(client, base)
    page = client.get(f"/poste/sejour/{sid}?vue=surveiller").text
    assert f"Relevé de 09:00 · {AUJOURDHUI:%d/%m}" in page
    assert "Norme 50–120 /min" in page
    assert f"précédent <span class=\"\">118 </span> à 08:00 · {AUJOURDHUI:%d/%m}" in page


def test_un_releve_hors_norme_ouvre_une_alerte_dite_tout_de_suite(client, base, heure, sid):
    from rea.services import alertes, constantes

    _infirmier(client, base)
    r = _relever(client, sid, 9, pas="85", pad="40", fc="80", temperature="37,2")
    assert r.status_code == 303 and r.headers["location"].endswith("vue=surveiller&heure=9")
    assert constantes.du_jour(base, sid, JOUR)[9]["temperature"] == 37.2
    page = client.get(r.headers["location"]).text
    assert "Alerte : PA syst. 85 mmHg — sous 90 mmHg" in page
    assert "Alertes à traiter · 1 relevé(s)" in page
    assert ">PAM</abbr> (calculée)" in page and 'class="hors"' in page
    assert len(alertes.ouvertes(base)) == 2


def test_une_case_illisible_n_efface_rien(client, base, heure, sid):
    from rea.services import constantes

    constantes.enregistrer(base, sid, JOUR, 9, {"fc": 90})
    _infirmier(client, base)
    r = _relever(client, sid, 9, fc="9O", spo2="97")
    assert r.status_code == 400
    assert "FC : « 9O » n&#39;est pas un nombre." in r.text and 'value="9O"' in r.text
    assert constantes.du_jour(base, sid, JOUR)[9] == {"fc": 90}
    # Une heure hors du poste n'écrit rien non plus.
    _relever(client, sid, 15, fc="80")
    assert 15 not in constantes.du_jour(base, sid, JOUR)


def test_recueil_niveau_puis_sortie_rapportee_au_kilo(client, base, heure, sid):
    _infirmier(client, base)
    _relever(client, sid, 8, diurese="100")
    _relever(client, sid, 9, diurese="160")
    page = client.get(f"/poste/sejour/{sid}?vue=surveiller").text
    assert "Diurèse — sortie" in page and "total 60 mL" in page
    assert "mL/kg/h" in page and ">1<" in page


def test_l_infirmier_signale_le_medecin_ferme(client, base, heure, sid):
    from rea.services import alertes, constantes

    constantes.enregistrer(base, sid, JOUR, 9, {"spo2": 85})
    [a] = alertes.ouvertes(base)
    _infirmier(client, base)
    jeton = _jeton(client, f"/poste/sejour/{sid}")
    client.post(f"/alerte/{a['id']}/conduite", data={
        "conduite": "traitement_adapte", "csrf": jeton, "retour": f"/poste/sejour/{sid}"})
    assert alertes.ouvertes(base)[0]["statut"] == "ouverte"
    client.post(f"/alerte/{a['id']}/conduite", data={
        "conduite": "medecin_prevenu", "csrf": jeton, "retour": f"/poste/sejour/{sid}"})
    assert alertes.ouvertes(base)[0]["statut"] == "signalee"
    client.post("/deconnexion", data={"csrf": jeton})

    _compte(base, nom="Dr Garde", role="senior")
    _entrer(client, nom="Dr Garde")
    page = client.get(f"/sejour/{sid}/surveillance").text
    assert "Surveillance" in page and "Norme" in page and "≥ 92 %" in page
    assert "Médecin prévenu — Inf Amel" in page
    assert "1 relevé hors norme à traiter" in client.get("/lits").text
    client.post(f"/alerte/{a['id']}/conduite", data={
        "conduite": "traitement_adapte", "precision": "FiO2 augmentée",
        "csrf": _jeton(client, "/alertes"), "retour": "//ailleurs.example"})
    assert alertes.ouvertes(base) == []
    assert "hors norme à traiter" not in client.get("/lits").text
    assert "Traitement adapté (voir le prescrit) — FiO2 augmentée — Dr Garde" in \
        client.get(f"/sejour/{sid}/surveillance").text


def test_la_page_des_alertes(client, base, sid):
    from rea.services import constantes

    constantes.enregistrer(base, sid, JOUR, 10, {"dextro": 0.5})
    _compte(base, nom="Dr Garde", role="senior")
    _entrer(client, nom="Dr Garde")
    page = client.get("/alertes").text
    assert "Dextro 0,5 g/L — sous 0,7 g/L" in page and "Lit 5 · Patient Surveillé" in page
    assert "pas encore signées par un senior" in page


def test_une_conduite_pour_tout_le_releve(client, base, sid):
    from rea.services import alertes, constantes

    constantes.enregistrer(base, sid, JOUR, 20, {"temperature": 38.6, "fc": 126, "spo2": 91})
    constantes.enregistrer(base, sid, JOUR, 21, {"fc": 130})
    assert len(alertes.ouvertes(base)) == 4
    _compte(base, nom="Dr Garde", role="senior")
    _entrer(client, nom="Dr Garde")
    page = client.get("/alertes").text
    assert page.count('name="tout_le_releve"') == 2  # deux relevés, deux formulaires
    premiere = next(a for a in alertes.ouvertes(base) if a["heure"] == 20)
    client.post(f"/alerte/{premiere['id']}/conduite", data={
        "conduite": "attendu", "tout_le_releve": "1", "csrf": _jeton(client, "/alertes")})
    restantes = alertes.ouvertes(base)
    assert [(a["heure"], a["cle"]) for a in restantes] == [(21, "fc")]


def test_le_bandeau_des_alertes_reste_sur_les_pages_cliniques_seulement(client, base):
    """Un bandeau rouge sur la Recherche ou l'Administration apprend à ne plus
    le voir là où il compte."""
    from test_web import _compte, _entrer, _patient

    from rea.models import vacations
    from rea.services import constantes

    _compte(base, role="admin")
    sid = _patient(base)
    jour, heure = vacations.jour_de_vacation()[1].isoformat(), vacations.heures_du_jour()[0]
    constantes.enregistrer(base, sid, jour, heure, {"temperature": 39.6})
    _entrer(client)
    assert "hors norme à traiter" in client.get("/lits").text
    for page in ("/recherche", "/administration", "/mon-code"):
        assert "hors norme à traiter" not in client.get(page).text, page


def test_au_poste_les_alertes_tiennent_une_ligne_et_les_doses_restent_en_vue(client, base, heure, sid):
    """Neuf alertes affichant chacune son formulaire tenaient trois écrans de
    téléphone avant la première dose. Sur « À donner », une ligne qui mène à
    l'onglet Surveillance ; là, une ligne par relevé, dépliée d'un toucher."""
    _infirmier(client, base)
    _relever(client, sid, 9, pas="85", pad="40", fc="80", temperature="37,2")
    donner = client.get(f"/poste/sejour/{sid}?vue=donner").text
    assert "1 relevé hors norme à traiter — onglet Surveillance" in donner
    assert 'name="conduite"' not in donner
    assert "Surveillance · 1 alerte" in donner
    surveiller = client.get(f"/poste/sejour/{sid}?vue=surveiller").text
    resume = surveiller.split('id="alertes"')[1].split("<summary>")[1].split("</summary>")[0]
    assert "PA syst. 85 mmHg" in resume and "09:00" in resume
    assert 'name="conduite"' in surveiller


def _differe(client, sid, heure, vacation="matin", jour=JOUR, **valeurs):
    donnees = {"heure": str(heure), "vacation": vacation, "jour": jour,
               **{f"v:{k}": v for k, v in valeurs.items()}}
    jeton = _jeton(client, f"/poste/sejour/{sid}?vue=surveiller")
    return client.post(f"/poste/sejour/{sid}/releve", data=donnees,
                       headers={"X-CSRF-Token": jeton, "X-Rea-Differe": "1"})


def test_un_releve_garde_hors_connexion_part_au_retour_du_reseau(client, base, heure, sid):
    """Le Wi-Fi coupe pendant un relevé : il attend dans le téléphone et part
    au retour, à son heure et sur son jour, même si la relève est passée."""
    from rea.services import constantes

    _infirmier(client, base)
    r = _differe(client, sid, 9, fc="96", temperature="37,4")
    assert r.status_code == 200 and r.text == "Enregistré."
    assert constantes.du_jour(base, sid, JOUR)[9] == {"fc": 96.0, "temperature": 37.4}


def test_un_releve_differe_n_ecrase_jamais_ce_qu_un_collegue_a_note(client, base, heure, sid):
    from rea.services import constantes

    constantes.enregistrer(base, sid, JOUR, 9, {"fc": 88, "spo2": 97})
    _infirmier(client, base)
    r = _differe(client, sid, 9, fc="120", spo2="", temperature="38,1")
    assert r.status_code == 409 and "FC" in r.text and "le reste est enregistré" in r.text
    mesures = constantes.du_jour(base, sid, JOUR)[9]
    assert mesures["fc"] == 88.0, "la valeur du collègue reste"
    assert mesures["spo2"] == 97.0, "une case vide en différé n'efface rien"
    assert mesures["temperature"] == 38.1, "le reste est écrit"


def test_un_releve_differe_trop_ancien_ou_hors_poste_est_refuse(client, base, heure, sid):
    from datetime import timedelta

    _infirmier(client, base)
    ancien = (AUJOURDHUI - timedelta(days=5)).isoformat()
    assert _differe(client, sid, 9, jour=ancien, fc="90").status_code == 422
    assert _differe(client, sid, 22, vacation="matin", fc="90").status_code == 422
    assert _differe(client, sid, 9, fc="abc").status_code == 422


def test_le_formulaire_de_releve_sait_attendre_le_reseau(client, base, heure, sid):
    _infirmier(client, base)
    page = client.get(f"/poste/sejour/{sid}?vue=surveiller").text
    assert "data-releve" in page and 'data-hors-ligne="Relevé de 09:00' in page
