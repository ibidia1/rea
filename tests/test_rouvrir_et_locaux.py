"""Annuler une sortie faite par erreur ; règles et protocoles écrits sur
place rangés à côté des données (FEUILLE_DE_ROUTE.md §10, n° 2 et 5)."""

from __future__ import annotations

import json

import pytest

from test_web import _compte, _entrer, _jeton, _patient, client  # noqa: F401


def _clore(base, sid):
    from rea.services import sejours

    sejours.cloturer_sejour(base, sid, date_heure_sortie="2026-12-01T10:00", mode_sortie="domicile",
                            utilisateur_id=None)


def test_un_senior_annule_une_sortie_et_le_journal_la_garde(client, base):
    _compte(base, role="senior")
    sid = _patient(base, lit=4)
    _clore(base, sid)
    _entrer(client)
    page = f"/sejour/{sid}/sortie"
    assert "Annuler cette sortie" in client.get(page).text
    r = client.post(f"/sejour/{sid}/rouvrir", data={"motif": "mauvais patient clôturé",
                                                    "confirmer": "1", "csrf": _jeton(client, page)})
    assert r.status_code == 303
    sejour = base.une_ligne("SELECT * FROM sejour WHERE id = ?", (sid,))
    assert sejour["date_sortie"] is None and sejour["mode_sortie"] is None
    assert sejour["motif_reouverture"] == "mauvais patient clôturé"
    trace = base.une_ligne("SELECT action FROM journal WHERE ligne_id = ? ORDER BY rowid DESC", (sid,))
    assert trace["action"] == "reouverture"


def test_annuler_une_sortie_demande_un_motif_et_un_lit_libre(base):
    from rea.services import sejours

    sid = _patient(base, lit=5)
    _clore(base, sid)
    with pytest.raises(ValueError, match="motif"):
        sejours.rouvrir_sejour(base, sid, motif=" ")
    autre = sejours.creer_patient(base, matricule="W-5b", nom_affichage="Autre", sexe="F",
                                  date_naissance="1970-01-01")
    sejours.creer_sejour(base, patient_id=autre, lit_admission=5, date_admission="2026-12-02")
    with pytest.raises(ValueError, match="repris"):
        sejours.rouvrir_sejour(base, sid, motif="erreur")
    with pytest.raises(ValueError, match="pas clôturé"):
        sejours.rouvrir_sejour(base, sejours.creer_sejour(
            base, patient_id=autre, lit_admission=6, date_admission="2026-12-02"), motif="x")


def test_un_interne_ne_peut_pas_annuler_une_sortie(client, base):
    _compte(base, nom="Interne", role="interne")
    sid = _patient(base, lit=7)
    _clore(base, sid)
    _entrer(client, "Interne")
    page = f"/sejour/{sid}/sortie"
    assert "Annuler cette sortie" not in client.get(page).text
    r = client.post(f"/sejour/{sid}/rouvrir", data={"motif": "x", "confirmer": "1",
                                                    "csrf": _jeton(client, page)})
    assert r.status_code == 403
    assert base.une_ligne("SELECT date_sortie FROM sejour WHERE id = ?", (sid,))["date_sortie"]


@pytest.fixture()
def livre(tmp_path, monkeypatch, base):
    """Un dossier de protocoles « livré » et des données à part."""
    from rea import protocoles

    dossier = tmp_path / "programme" / "protocoles"
    dossier.mkdir(parents=True)
    for code, titre in (("a", "Livré A"), ("b", "Livré B")):
        (dossier / f"{code}.json").write_text(json.dumps(
            {"code": code, "titre": titre, "version": "1"}), encoding="utf-8")
    monkeypatch.setattr(protocoles.config, "DOSSIER_PROTOCOLES", dossier)
    protocoles._tous.cache_clear()
    yield dossier
    protocoles._tous.cache_clear()


def test_un_protocole_modifie_sur_place_remplace_le_livre_sans_toucher_au_programme(livre):
    from rea import protocoles

    protocoles.enregistrer("a", {"code": "a", "titre": "Modifié sur place", "version": "1"})
    assert protocoles.lire_fichier("a")["titre"] == "Modifié sur place"
    assert json.loads((livre / "a.json").read_text())["titre"] == "Livré A"
    assert [p.titre for p in protocoles.tous_les_protocoles()] == ["Modifié sur place", "Livré B"]


def test_un_protocole_livre_supprime_sur_place_ne_revient_pas(livre):
    from rea import protocoles

    protocoles.supprimer("b")
    assert protocoles.codes() == ("a",)
    assert (livre / "b.json").exists(), "le programme n'est pas touché"
    protocoles.enregistrer("b", {"code": "b", "titre": "Réécrit", "version": "1"})
    assert "b" in protocoles.codes(), "le réécrire lève la marque"


def test_les_modifications_d_avant_la_mise_a_jour_sont_reprises(livre):
    from rea import locaux, protocoles

    avant = locaux.racine() / "avant-mise-a-jour" / "protocoles"
    avant.mkdir(parents=True)
    (avant / "a.json").write_text(json.dumps({"code": "a", "titre": "Signé sur place", "version": "3"}))
    (avant / "b.json").write_bytes((livre / "b.json").read_bytes())  # identique : rien à reprendre
    (avant / "c.json").write_text(json.dumps({"code": "c", "titre": "Écrit sur place", "version": "1"}))
    protocoles._tous.cache_clear()
    assert protocoles.lire_fichier("a")["titre"] == "Signé sur place"
    assert protocoles.lire_fichier("c")["titre"] == "Écrit sur place"
    assert not (locaux.dossier("protocoles") / "b.json").exists()
    # Une seule fois : un protocole repris puis supprimé ne revient pas.
    protocoles.supprimer("c")
    assert "c" not in protocoles.codes()


def test_la_copie_hors_du_poste_emporte_les_fichiers_locaux(base, livre, tmp_path, monkeypatch):
    from rea import protocoles
    from rea.services import copie_externe

    monkeypatch.setenv("REA_COPIE_SAUVEGARDES", str(tmp_path / "cle"))
    protocoles.enregistrer("a", {"code": "a", "titre": "Local", "version": "1"})
    copie_externe.copier(base.sauvegarder(motif="manuelle"), forcer=True)
    assert (tmp_path / "cle" / "locaux" / "protocoles" / "a.json").exists()
