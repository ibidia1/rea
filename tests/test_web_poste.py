"""La nouvelle interface : le poste infirmier (phase 2) et le verrou."""

from __future__ import annotations

from datetime import datetime, time, timedelta

import pytest

from test_web import AUJOURDHUI, _compte, _entrer, _jeton, client  # noqa: F401

MATIN = datetime.combine(AUJOURDHUI, time(9, 30))


@pytest.fixture()
def heure(monkeypatch):
    """L'heure du poste, figée : 9 h 30, vacation du matin."""
    from rea.web.modules.poste import routes

    reglage = {"maintenant": MATIN}
    monkeypatch.setattr(routes, "_maintenant", lambda: reglage["maintenant"])
    return reglage


@pytest.fixture()
def malade(base):
    """Lit 3 : Céfotaxime ×3/j (8 h, 16 h, 24 h) et une NFS à 10 h."""
    from rea.services import prescriptions, sejours

    pid = sejours.creer_patient(base, matricule="P-3", nom_affichage="Patient Poste",
                                date_naissance="1960-01-01", sexe="M")
    sid = sejours.creer_sejour(base, patient_id=pid, lit_admission=3,
                               date_admission=(AUJOURDHUI - timedelta(days=3)).isoformat())
    lid = prescriptions.ajouter_ligne(
        base, sejour_id=sid, voie="IV", produit="Céfotaxime",
        date_debut=(AUJOURDHUI - timedelta(days=2)).isoformat(),
        dose=1, unite="g", rythme="x3/j", duree_prevue_jours=7)
    sejours.ajouter_antecedent(base, patient_id=pid, categorie="allergie", libelle="Pénicilline")
    prescriptions.definir_bilans_demandes(base, sid, AUJOURDHUI.isoformat(), [("nfs", "10:00")])
    return {"sejour_id": sid, "ligne_id": lid}


def _infirmier(client, base, nom="Inf Nadia"):
    uid = _compte(base, nom=nom, role="infirmier")
    _entrer(client, nom=nom)
    return uid


def _prendre(client, sid):
    return client.post("/poste/malades", data={
        "sejour_id": sid, "action": "prendre", "csrf": _jeton(client, "/poste")})


def _noter(client, sid, **champs):
    return client.post(f"/poste/sejour/{sid}/noter",
                       data={**champs, "csrf": _jeton(client, f"/poste/sejour/{sid}")},
                       headers=champs.pop("_entetes", None) or {})


def test_l_infirmier_arrive_sur_son_poste(client, base, heure, malade):
    _infirmier(client, base)
    assert client.get("/").headers["location"] == "/poste"
    page = client.get("/poste").text
    assert "Mon poste" in page and "Matin du" in page
    assert "Choisir ses malades" in page and "Lit 3" in page


def test_un_medecin_n_a_pas_de_poste(client, base, heure):
    _compte(base, nom="Dr Senior", role="senior")
    _entrer(client, nom="Dr Senior")
    assert client.get("/poste").status_code == 403
    assert client.get("/").headers["location"] == "/lits"


def test_prendre_un_malade_puis_a_faire_avec_les_retards_en_tete(client, base, heure, malade):
    from rea.services import affectations

    uid = _infirmier(client, base)
    assert _prendre(client, malade["sejour_id"]).status_code == 303
    assert affectations.du_soignant(base, uid, AUJOURDHUI.isoformat(), "matin")
    page = client.get("/poste").text
    jour = f"{AUJOURDHUI:%d/%m}"
    # 8 h est passé de plus d'une heure : en retard, et en tête ; la NFS de
    # 10 h vient après.
    assert f"En retard — prévu 08:00 · {jour}" in page
    assert page.index("Céfotaxime") < page.index("NFS")
    assert "Allergie : Pénicilline" in page
    assert "1 en retard" in page


def test_donne_est_idempotent_et_annuler_est_un_geste_a_part(client, base, heure, malade):
    from rea.services import administrations

    _infirmier(client, base)
    sid, lid = malade["sejour_id"], malade["ligne_id"]
    champs = {"genre": "prise", "cle": lid, "heure": "8", "action": "fait"}
    assert _noter(client, sid, **champs).status_code == 303
    assert _noter(client, sid, **champs).status_code == 303  # second appui
    notees = administrations.du_jour(base, sid, AUJOURDHUI.isoformat())
    assert notees[(lid, 8)]["statut"] == "donne"
    _noter(client, sid, **{**champs, "action": "annuler"})
    assert (lid, 8) not in administrations.du_jour(base, sid, AUJOURDHUI.isoformat())


def test_non_donne_exige_un_motif_qui_remonte(client, base, heure, malade):
    from rea.services import administrations

    _infirmier(client, base)
    sid, lid = malade["sejour_id"], malade["ligne_id"]
    champs = {"genre": "prise", "cle": lid, "heure": "8", "action": "non_fait"}
    _noter(client, sid, **champs)
    assert (lid, 8) not in administrations.du_jour(base, sid, AUJOURDHUI.isoformat())
    assert "Choisir un motif" in client.get(f"/poste/sejour/{sid}").text
    _noter(client, sid, **champs, motif_code="rupture_stock", motif="pharmacie fermée")
    note = administrations.du_jour(base, sid, AUJOURDHUI.isoformat())[(lid, 8)]
    assert note["statut"] == "non_donne" and note["motif_code"] == "rupture_stock"
    page = client.get(f"/poste/sejour/{sid}").text
    assert "remonte au surveillant et au médecin : à commander" in page
    assert "Non donné — Médicament non disponible (rupture) (pharmacie fermée)" in page


def test_rien_n_est_ecrit_hors_du_poste(client, base, heure, malade):
    from rea.services import administrations

    _infirmier(client, base)
    sid, lid = malade["sejour_id"], malade["ligne_id"]
    # 16 h n'est pas sur le poste du matin ; une heure inventée non plus.
    for h in ("16", "3", "abc"):
        _noter(client, sid, genre="prise", cle=lid, heure=h, action="fait")
    _noter(client, sid, genre="prise", cle="autre-ligne", heure="8", action="fait")
    assert administrations.du_jour(base, sid, AUJOURDHUI.isoformat()) == {}


def test_htmx_rend_la_seule_ligne_mise_a_jour(client, base, heure, malade):
    _infirmier(client, base)
    sid, lid = malade["sejour_id"], malade["ligne_id"]
    r = client.post(f"/poste/sejour/{sid}/noter", data={
        "genre": "prise", "cle": lid, "heure": "8", "action": "fait", "avec_patient": "1",
        "csrf": _jeton(client, f"/poste/sejour/{sid}")}, headers={"HX-Request": "true"})
    assert r.status_code == 200
    assert r.text.lstrip().startswith("<li") and "Donné ·" in r.text and "Inf Nadia" in r.text
    assert "Lit 3 · Patient Poste" in r.text


def test_prelever(client, base, heure, malade):
    from rea.services import prelevements

    _infirmier(client, base)
    sid = malade["sejour_id"]
    page = client.get(f"/poste/sejour/{sid}?vue=prelever").text
    assert "NFS" in page and f"10:00 · {AUJOURDHUI:%d/%m}" in page
    _noter(client, sid, genre="prelevement", cle="nfs", heure="10", action="fait")
    assert prelevements.du_jour(base, sid, AUJOURDHUI.isoformat())[("nfs", 10)]["statut"] == "fait"
    _noter(client, sid, genre="prelevement", cle="nfs", heure="10", action="non_fait",
           motif_code="patient_absent")
    assert prelevements.du_jour(base, sid, AUJOURDHUI.isoformat())[("nfs", 10)]["statut"] == "non_fait"


def test_rattraper_la_vacation_precedente_mais_pas_une_autre(client, base, heure, malade):
    from rea.services import administrations

    heure["maintenant"] = datetime.combine(AUJOURDHUI, time(13, 30))
    _infirmier(client, base)
    sid, lid = malade["sejour_id"], malade["ligne_id"]
    jour = AUJOURDHUI.isoformat()
    page = client.get(f"/poste/sejour/{sid}?vacation=matin&jour={jour}").text
    assert "Vacation précédente — rattrapage" in page
    _noter(client, sid, genre="prise", cle=lid, heure="8", action="fait",
           vacation="matin", jour=jour)
    assert administrations.du_jour(base, sid, jour)[(lid, 8)]["statut"] == "donne"
    # Une vacation plus ancienne revient au poste en cours, où 8 h n'est pas.
    ancien = (AUJOURDHUI - timedelta(days=3)).isoformat()
    _noter(client, sid, genre="prise", cle=lid, heure="8", action="fait",
           vacation="matin", jour=ancien)
    assert administrations.du_jour(base, sid, ancien) == {}


def test_la_page_du_lit(client, base, heure, malade):
    _infirmier(client, base)
    assert client.get("/lit/3").headers["location"] == f"/poste/sejour/{malade['sejour_id']}"
    assert "Libre" in client.get("/lit/5").text
    assert client.get("/lit/99").status_code == 404
    client.post("/deconnexion", data={"csrf": _jeton(client, "/poste")})
    _compte(base, nom="Dr Senior", role="senior")
    _entrer(client, nom="Dr Senior")
    assert client.get("/lit/3").headers["location"] == f"/sejour/{malade['sejour_id']}/prescrit"


# -- le verrou ------------------------------------------------------------------------------

@pytest.fixture()
def horloge(monkeypatch):
    from rea.web import session

    reglage = {"t": 1_000_000.0}
    monkeypatch.setattr(session, "_maintenant", lambda: reglage["t"])
    return reglage


def test_verrou_apres_dix_minutes_sans_geste(client, base, horloge):
    _compte(base)
    _entrer(client)
    assert client.get("/lits").status_code == 200
    horloge["t"] += 9 * 60
    assert client.get("/lits").status_code == 200
    horloge["t"] += 11 * 60
    r = client.get("/lits?jour=x")
    assert r.status_code == 303 and r.headers["location"] == "/verrou"
    page = client.get("/verrou")
    assert "Écran verrouillé" in page.text and "Dr Test" in page.text
    assert "Tableau des lits" not in page.text
    # Toujours verrouillé, même juste après.
    assert client.get("/lits").headers["location"] == "/verrou"
    assert client.post("/verrou", data={"code": "faux", "csrf": _jeton(client, "/verrou")}).status_code == 400
    r = client.post("/verrou", data={"code": "code-1234", "csrf": _jeton(client, "/verrou")})
    assert r.headers["location"] == "/lits?jour=x"
    assert client.get("/lits").status_code == 200


def test_une_saisie_envoyee_pendant_le_verrou_n_est_pas_perdue_en_silence(client, base, horloge):
    _compte(base)
    _entrer(client)
    jeton = _jeton(client, "/lits")
    horloge["t"] += 11 * 60
    r = client.post("/mon-code", data={"csrf": jeton, "nouveau": "x"},
                    headers={"referer": "http://testserver/mon-code"})
    assert r.headers["location"] == "/verrou"
    client.post("/verrou", data={"code": "code-1234", "csrf": jeton})
    assert "la dernière saisie n&#39;a pas été enregistrée" in client.get("/mon-code").text


def test_le_rafraichissement_automatique_n_est_pas_un_geste(client, base, horloge):
    _compte(base)
    _entrer(client)
    for _ in range(3):
        horloge["t"] += 5 * 60
        client.get("/lits", headers={"X-Rea-Battement": "1"})
    assert client.get("/lits").headers["location"] == "/verrou"


def test_verrouiller_tout_de_suite_et_compte_sans_code(client, base, horloge):
    from rea.services import utilisateurs

    _compte(base)
    _entrer(client)
    client.get("/verrou")
    assert client.get("/lits").headers["location"] == "/verrou"
    client.post("/deconnexion", data={"csrf": _jeton(client, "/verrou")})
    utilisateurs.creer(base, "Sans Code", "senior")
    _entrer(client, nom="Sans Code", code="")
    horloge["t"] += 60 * 60
    assert client.get("/lits").status_code == 200
    assert 'data-verrou' not in client.get("/lits").text


# -- les saisies différées (Wi-Fi coupé) --------------------------------------------------

def _differe(client, sid, saisi_le, **champs):
    return client.post(f"/poste/sejour/{sid}/noter", data={
        **champs, "csrf": _jeton(client, f"/poste/sejour/{sid}")},
        headers={"X-Rea-Differe": "1", "X-Rea-Saisi-Le": saisi_le})


def test_une_saisie_differee_garde_l_heure_du_geste_et_ne_compte_qu_une_fois(client, base, heure, malade):
    from rea.services import administrations

    _infirmier(client, base)
    sid, lid = malade["sejour_id"], malade["ligne_id"]
    # L'heure réelle du geste (vingt minutes avant l'envoi), pas l'heure figée du poste.
    geste = (datetime.now() - timedelta(minutes=20)).isoformat(timespec="minutes")
    for _ in range(2):  # renvoyée deux fois : une seule administration
        r = _differe(client, sid, geste, genre="prise", cle=lid, heure="8", action="fait")
        assert r.status_code == 200 and r.text == "Enregistré."
    note = administrations.du_jour(base, sid, AUJOURDHUI.isoformat())[(lid, 8)]
    assert note["date_heure_reelle"] == geste


def test_une_saisie_differee_n_ecrase_rien(client, base, heure, malade):
    from rea.services import administrations

    _infirmier(client, base)
    sid, lid = malade["sejour_id"], malade["ligne_id"]
    administrations.noter(base, sejour_id=sid, ligne_id=lid, date_jour=AUJOURDHUI.isoformat(),
                          heure_prevue=8, statut="non_donne", motif_code="rupture_stock")
    r = _differe(client, sid, MATIN.isoformat(timespec="minutes"),
                 genre="prise", cle=lid, heure="8", action="fait")
    assert r.status_code == 409 and "déjà noté « Non donné »" in r.text
    assert administrations.du_jour(base, sid, AUJOURDHUI.isoformat())[(lid, 8)]["statut"] == "non_donne"
    # « Annuler » ne s'envoie jamais en différé.
    r = _differe(client, sid, MATIN.isoformat(timespec="minutes"),
                 genre="prise", cle=lid, heure="8", action="annuler")
    assert r.status_code == 422


def test_une_heure_de_geste_absurde_est_remplacee_par_maintenant():
    from datetime import datetime as dt

    from rea.services import administrations

    maintenant = dt.now().isoformat(timespec="minutes")[:13]
    assert administrations.heure_de_saisie("2001-01-01T08:00").startswith(maintenant)
    assert administrations.heure_de_saisie("pas une date").startswith(maintenant)
    assert administrations.heure_de_saisie(None).startswith(maintenant)
