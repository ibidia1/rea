"""La nouvelle interface : l'écran du surveillant."""

from __future__ import annotations

from datetime import datetime, time, timedelta

import pytest

from test_web import AUJOURDHUI, _compte, _entrer, _jeton, client  # noqa: F401

JOUR = AUJOURDHUI.isoformat()


@pytest.fixture()
def service(base, monkeypatch):
    """Deux malades à 9 h 30 : lit 3 (Céfotaxime à 8 h, pas donné, en
    retard) et lit 4 (Vancomycine non donnée pour rupture)."""
    from rea.services import administrations, prescriptions, sejours
    from rea.web.modules.surveillant import routes

    monkeypatch.setattr(routes, "_maintenant", lambda: datetime.combine(AUJOURDHUI, time(9, 30)))
    ids = {}
    for lit, produit in ((3, "Céfotaxime"), (4, "Vancomycine")):
        pid = sejours.creer_patient(base, matricule=f"M-{lit}", nom_affichage=f"Patient {lit}",
                                    date_naissance="1960-01-01", sexe="M")
        sid = sejours.creer_sejour(base, patient_id=pid, lit_admission=lit,
                                   date_admission=(AUJOURDHUI - timedelta(days=3)).isoformat())
        lid = prescriptions.ajouter_ligne(
            base, sejour_id=sid, voie="IV", produit=produit,
            date_debut=(AUJOURDHUI - timedelta(days=1)).isoformat(),
            dose=1, unite="g", rythme="x3/j", duree_prevue_jours=7)
        ids[lit] = (sid, lid)
    administrations.noter(base, sejour_id=ids[4][0], ligne_id=ids[4][1], date_jour=JOUR,
                          heure_prevue=8, statut="non_donne", motif_code="rupture_stock")
    return ids


def test_le_surveillant_arrive_sur_son_ecran(client, base, service):
    _compte(base, nom="Surv", role="surveillant")
    _entrer(client, nom="Surv")
    assert client.get("/").headers["location"] == "/surveillant"
    page = client.get("/surveillant").text
    assert "Malades sans infirmier sur ce poste · 2" in page
    assert "Céfotaxime" in page and "Lit 3 · Patient 3" in page  # en retard
    assert "À commander (1)" in page and "Vancomycine" in page and "matricule M-4" in page


def test_affecter_et_retirer(client, base, service):
    from rea.services import affectations, utilisateurs

    _compte(base, nom="Surv", role="surveillant")
    inf = utilisateurs.creer(base, "Inf Sami", "infirmier", telephone="55 123 456")
    _entrer(client, nom="Surv")
    sid = service[3][0]
    client.post("/surveillant/affecter", data={
        "soignant": inf, "sejour": sid, "vacation": "matin", "jour": JOUR,
        "csrf": _jeton(client, "/surveillant?vue=equipe")})
    [a] = affectations.du_jour(base, JOUR, "matin")
    page = client.get(f"/surveillant?vue=equipe&jour={JOUR}").text
    assert "Inf Sami" in page and 'href="tel:55123456"' in page
    assert "Malades sans infirmier sur ce poste · 1" in client.get("/surveillant").text
    # Un patient inventé n'est pas affecté.
    client.post("/surveillant/affecter", data={
        "soignant": inf, "sejour": "inconnu", "vacation": "matin", "jour": JOUR,
        "csrf": _jeton(client, "/surveillant?vue=equipe")})
    assert len(affectations.du_jour(base, JOUR)) == 1
    client.post(f"/surveillant/affectation/{a['id']}/retirer", data={
        "jour": JOUR, "csrf": _jeton(client, "/surveillant?vue=equipe")})
    assert affectations.du_jour(base, JOUR) == []


def test_nouveautes_et_medicaments(client, base, service):
    _compte(base, nom="Surv", role="surveillant")
    _entrer(client, nom="Surv")
    page = client.get("/surveillant?vue=nouveautes&jours=3").text
    assert "Ajout de Céfotaxime" in page and "matricule M-3" in page
    page = client.get(f"/surveillant?vue=medicaments&jour={JOUR}").text
    assert "Lit 3 — Patient 3 · matricule M-3" in page and "Céfotaxime" in page


def test_un_interne_n_a_pas_l_ecran_du_surveillant(client, base, service):
    _compte(base, nom="Int", role="interne")
    _entrer(client, nom="Int")
    assert client.get("/surveillant").status_code == 403
