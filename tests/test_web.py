"""La nouvelle interface web (FastAPI + HTMX), vue par le navigateur :
connexion, droits, jeton anti-falsification, tableau des lits, pancarte et
impression. Voir ARCHITECTURE.md.
"""

from __future__ import annotations

import re
from datetime import date, timedelta

import pytest

AUJOURDHUI = date.today()


@pytest.fixture()
def client(base):
    from fastapi.testclient import TestClient

    from rea.web.app import creer_app

    app = creer_app(lambda: base, cle="cle-de-test")
    with TestClient(app, follow_redirects=False) as c:
        yield c


def _jeton(client, url="/connexion") -> str:
    page = client.get(url)
    trouve = re.search(r'name="csrf" value="([^"]+)"', page.text)
    assert trouve, page.text[:500]
    return trouve.group(1)


def _compte(base, nom="Dr Test", role="senior", code="code-1234"):
    from rea.services import utilisateurs

    return utilisateurs.creer(base, nom, role, code=code)


def _entrer(client, nom="Dr Test", code="code-1234"):
    r = client.post("/connexion", data={"nom": nom, "code": code, "csrf": _jeton(client)})
    assert r.status_code == 303, r.text[:400]
    return r


def _patient(base, lit=3, nom="Patient Web"):
    from rea.services import prescriptions, sejours

    pid = sejours.creer_patient(base, matricule=f"W-{lit}", nom_affichage=nom,
                                date_naissance="1960-01-01", sexe="M")
    sid = sejours.creer_sejour(base, patient_id=pid, lit_admission=lit,
                               date_admission=(AUJOURDHUI - timedelta(days=3)).isoformat())
    prescriptions.ajouter_ligne(
        base, sejour_id=sid, voie="IV", produit="Imipénème",
        date_debut=(AUJOURDHUI - timedelta(days=2)).isoformat(),
        dose=1, unite="g", rythme="x3", duree_prevue_jours=7)
    sejours.ajouter_antecedent(base, patient_id=pid, categorie="allergie",
                               libelle="Pénicilline")
    return sid


# -- connexion ---------------------------------------------------------------------

def test_sans_session_on_arrive_a_la_connexion(client):
    r = client.get("/")
    assert r.status_code == 303 and r.headers["location"] == "/connexion"
    assert client.get("/lits").headers["location"] == "/connexion"


def test_premiere_ouverture_puis_code_de_depart_a_remplacer(client, base):
    page = client.get("/connexion")
    assert "Première ouverture" in page.text
    r = client.post("/connexion/premier-compte",
                    data={"mode": "initial", "csrf": _jeton(client)})
    assert r.status_code == 303
    # Le code de départ est public : rien ne s'ouvre avant d'en changer.
    assert client.get("/lits").headers["location"] == "/connexion/code"
    jeton = _jeton(client, "/connexion/code")
    r = client.post("/connexion/code", data={"code": "nouveau-code-1", "confirmation": "autre",
                                             "csrf": jeton})
    assert r.status_code == 400 and "différents" in r.text
    r = client.post("/connexion/code", data={"code": "nouveau-code-1",
                                             "confirmation": "nouveau-code-1", "csrf": jeton})
    assert r.status_code == 303
    assert client.get("/lits").status_code == 200


def test_mauvais_code_sans_dire_ce_qui_est_faux(client, base):
    _compte(base)
    r = client.post("/connexion", data={"nom": "Dr Test", "code": "faux",
                                        "csrf": _jeton(client)})
    assert r.status_code == 400
    assert "Nom ou code d&#39;accès incorrect." in r.text
    _entrer(client)
    assert client.get("/lits").status_code == 200


def test_trop_d_essais_bloquent_le_compte(client, base):
    from rea.services import utilisateurs

    _compte(base, nom="Dr Bloque")
    for _ in range(10):
        utilisateurs.noter_echec("Dr Bloque")
    r = client.post("/connexion", data={"nom": "Dr Bloque", "code": "code-1234",
                                        "csrf": _jeton(client)})
    assert r.status_code == 429 and "Trop d&#39;essais" in r.text
    utilisateurs.oublier_echecs("Dr Bloque")


def test_un_formulaire_sans_jeton_est_refuse(client, base):
    _compte(base)
    r = client.post("/connexion", data={"nom": "Dr Test", "code": "code-1234"})
    assert r.status_code == 400 and "Formulaire expiré" in r.text
    r = client.post("/connexion", data={"nom": "Dr Test", "code": "code-1234",
                                        "csrf": "pas-le-bon"})
    assert r.status_code == 400


def test_un_compte_desactive_perd_l_acces_a_la_requete_suivante(client, base):
    from rea.services import utilisateurs

    _compte(base, nom="Admin", role="admin")
    cible = _compte(base)
    _entrer(client)
    assert client.get("/lits").status_code == 200
    utilisateurs.desactiver(base, cible)
    assert client.get("/lits").headers["location"] == "/connexion"


def test_se_deconnecter(client, base):
    _compte(base)
    _entrer(client)
    r = client.post("/deconnexion", data={"csrf": _jeton(client, "/lits")})
    assert r.status_code == 303
    assert client.get("/lits").headers["location"] == "/connexion"


def test_en_tetes_de_securite(client):
    r = client.get("/connexion")
    assert "frame-ancestors 'none'" in r.headers["content-security-policy"]
    assert "script-src 'self'" in r.headers["content-security-policy"]
    assert r.headers["cache-control"] == "no-store"
    assert r.headers["x-content-type-options"] == "nosniff"


# -- tableau des lits et pancarte ----------------------------------------------------

def test_tableau_des_lits(client, base):
    _compte(base)
    sid = _patient(base)
    _entrer(client)
    page = client.get("/lits")
    assert page.status_code == 200
    assert "Patient Web" in page.text
    assert f"/sejour/{sid}/prescrit" in page.text
    assert "Allergie" in page.text
    demain = (AUJOURDHUI + timedelta(days=1)).strftime("%d/%m")
    assert f"Pancartes du {demain} · 1 à préparer" in page.text


def test_la_pancarte_affiche_compteur_produit_dose(client, base):
    _compte(base)
    sid = _patient(base)
    _entrer(client)
    page = client.get(f"/sejour/{sid}/prescrit")
    assert page.status_code == 200
    assert "Imipénème" in page.text
    assert "J3/7" in page.text
    assert '<span class="ligne-dose">1g x3' in page.text
    assert "Allergie : Pénicilline" in page.text
    assert "Intraveineux" in page.text or "INTRAVEINEUX" in page.text.upper()


def test_preparer_valider_imprimer_la_pancarte_du_lendemain(client, base):
    _compte(base)
    sid = _patient(base)
    _entrer(client)
    jour = AUJOURDHUI.isoformat()
    url = f"/sejour/{sid}/prescrit?jour={jour}"
    # Imprimer avant d'avoir validé : refusé, et dit pourquoi.
    r = client.post(f"/sejour/{sid}/pancarte/imprimer",
                    data={"jour": jour, "pour": "demain", "csrf": _jeton(client, url)})
    assert r.status_code == 409 and "validée" in r.text

    for etape in ("preparer", "valider"):
        r = client.post(f"/sejour/{sid}/pancarte/{etape}",
                        data={"jour": jour, "csrf": _jeton(client, url)})
        assert r.status_code == 303, r.text[:300]
    assert "Imprimer la pancarte du" in client.get(url).text

    r = client.post(f"/sejour/{sid}/pancarte/imprimer",
                    data={"jour": jour, "pour": "demain", "csrf": _jeton(client, url)})
    assert r.status_code == 303 and r.headers["location"].startswith("/impression/")
    feuille = client.get(r.headers["location"])
    assert feuille.status_code == 200
    assert "Patient Web" in feuille.text or "PATIENT WEB" in feuille.text.upper()
    assert "version 1" in client.get(url).text


def test_un_infirmier_lit_la_pancarte_mais_ne_la_prepare_pas(client, base):
    _compte(base, nom="IDE", role="infirmier")
    sid = _patient(base)
    _entrer(client, nom="IDE")
    url = f"/sejour/{sid}/prescrit"
    page = client.get(url)
    assert page.status_code == 200
    assert "Préparer la pancarte" not in page.text
    r = client.post(f"/sejour/{sid}/pancarte/preparer",
                    data={"jour": AUJOURDHUI.isoformat(), "csrf": _jeton(client, url)})
    assert r.status_code == 403


def test_sejour_inconnu(client, base):
    _compte(base)
    _entrer(client)
    assert client.get("/sejour/inexistant/prescrit").status_code == 404
    assert client.get("/impression/inexistant").status_code == 404


def test_un_jour_illisible_revient_a_aujourd_hui(client, base):
    _compte(base)
    sid = _patient(base)
    _entrer(client)
    page = client.get(f"/sejour/{sid}/prescrit?jour=n-importe-quoi")
    assert page.status_code == 200
    assert f'value="{AUJOURDHUI.strftime("%d/%m/%Y")}"' in page.text


def test_le_jour_se_tape_a_la_francaise(client, base):
    _compte(base)
    sid = _patient(base)
    _entrer(client)
    page = client.get(f"/sejour/{sid}/prescrit?jour=05/03/2026")
    assert 'value="05/03/2026"' in page.text


def test_virgule_decimale_dans_les_doses():
    from rea.web.modules.prescrit.vue import virgule

    assert virgule("0.5mg/cc 25 cc/h") == "0,5mg/cc 25 cc/h"
    assert virgule("Pansement. Rien") == "Pansement. Rien"


def test_les_polices_et_htmx_sont_servis_sans_internet(client):
    assert client.get("/static/rea.css").status_code == 200
    assert client.get("/static/htmx-2.0.4.min.js").status_code == 200
    assert client.get("/static/polices/IBMPlexSans-400.woff2").status_code == 200


def test_toutes_les_dependances_sont_epinglees_et_installees_a_cette_version():
    """La règle de requirements.txt, étendue aux paquets de la nouvelle
    interface : le service fait tourner exactement ce qui a été vérifié."""
    from importlib.metadata import version
    from pathlib import Path

    exigences = (Path(__file__).resolve().parent.parent / "requirements.txt").read_text(
        encoding="utf-8")
    lignes = [l.strip() for l in exigences.splitlines() if l.strip() and not l.startswith("#")]
    assert len(lignes) >= 6
    for ligne in lignes:
        nom, _, epingle = ligne.partition("==")
        assert epingle, f"{ligne} : version non épinglée"
        assert version(nom) == epingle, f"{nom} installé en {version(nom)}, livré en {epingle}"
