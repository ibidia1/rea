"""L'onglet Identité : trois blocs lus de loin (identité, motif,
allergies et antécédents), puis l'éditeur d'antécédents.

Repris de `rea/ui/identite.py`, sans Streamlit.
"""

from __future__ import annotations

from .... import listes
from ....database import Base
from ....models import calculs
from ....models.dates import age_ans, format_date_fr
from ....services import lits as lits_service
from ....services import sejours as sejours_service
from ...gabarits import nombre


def _ligne_poids(sejour: dict) -> tuple[str, str]:
    """Le poids réel (qui entre dans la clairance) et l'idéal (la référence).
    Rend (texte, sens) : sans poids, la clairance est incalculable — à dire."""
    if not sejour.get("poids_kg"):
        return "Poids non renseigné — clairance incalculable", "attention"
    texte = f"Poids {nombre(sejour['poids_kg'])} kg"
    if sejour.get("taille_cm"):
        texte += f" · {nombre(sejour['taille_cm'])} cm"
    ideal = calculs.poids_ideal_devine(taille_cm=sejour.get("taille_cm"), sexe=sejour.get("sexe"))
    if ideal.disponible:
        texte += f" · poids idéal {nombre(ideal.valeur)} kg"
    return texte, ""


def texte_antecedent(a: dict) -> str:
    texte = a["libelle"]
    if a.get("quantification_valeur") is not None:
        texte += f" — {nombre(a['quantification_valeur'])} {a.get('quantification_unite') or ''}"
    if a.get("precision"):
        texte += f" — {a['precision']}"
    return texte.strip()


def identite(base: Base, sejour: dict) -> dict:
    age = age_ans(sejour.get("date_naissance"))
    poids, sens_poids = _ligne_poids(sejour)
    blocs_identite = [
        f"{age if age is not None else '?'} ans · {listes.libelle(listes.SEXES, sejour.get('sexe'))}"
        + (f" · groupe {sejour['groupe_sanguin']}"
           if sejour.get("groupe_sanguin") not in (None, "non_renseigne") else ""),
        f"Lit {sejour['lit_admission']} · admis le {format_date_fr(sejour['date_admission'][:10])}"
        + (f" à {sejour['heure_admission']}" if sejour.get("heure_admission") else ""),
        "Provenance : " + listes.libelle(listes.PROVENANCES, sejour.get("provenance_type"),
                                         "non renseignée")
        + (f" ({sejour['provenance_detail']})" if sejour.get("provenance_detail") else ""),
    ]

    motifs = sejours_service.motifs_du_sejour(base, sejour["id"])
    if sejour.get("traumatique"):
        regions = sejours_service.regions_traumatiques_detail(base, sejour["id"])
        lignes_motif = [listes.libelle(listes.REGIONS_TRAUMATIQUES, r["region"])
                        + (f" : {r['precision']}" if r["precision"] else "") for r in regions]
        lignes_motif = lignes_motif or ["Régions non précisées"]
        if sejours_service.est_polytraumatise(base, sejour["id"]):
            lignes_motif.insert(0, "Polytraumatisé (calculé)")
        if sejour.get("mecanisme"):
            lignes_motif.append("Mécanisme : " + listes.libelle(listes.MECANISMES, sejour["mecanisme"])
                                + (f" ({sejour['mecanisme_detail']})"
                                   if sejour.get("mecanisme_detail") else ""))
        if motifs:
            lignes_motif.append("Associé : " + ", ".join(listes.libelle_motif(m["code"]) for m in motifs))
        titre_motif = "Motif traumatique"
    else:
        principal = next((m for m in motifs if m["principal"]), None)
        lignes_motif = ([listes.libelle_motif(principal["code"])] if principal else []) + [
            listes.libelle_motif(m["code"]) for m in motifs if not m["principal"]]
        lignes_motif = lignes_motif or ["Non renseigné"]
        titre_motif = "Motif d'admission"

    antecedents = sejours_service.antecedents_du_patient(base, sejour["patient_id"])
    return {
        "lignes_identite": blocs_identite,
        "poids": poids, "sens_poids": sens_poids,
        "titre_motif": titre_motif, "lignes_motif": lignes_motif,
        "allergies": [a for a in antecedents if a["categorie"] == "allergie"],
        "antecedents": [a for a in antecedents if a["categorie"] != "allergie"],
        "tous_antecedents": [
            {**a, "texte": texte_antecedent(a),
             "categorie_libelle": listes.libelle(listes.CATEGORIES_ANTECEDENT, a["categorie"], "")}
            for a in antecedents],
        "etat_antecedents": sejours_service.etat_antecedents(base, sejour["patient_id"]),
        "lits_libres": lits_service.lits_libres(base),
        "courts": {
            cat: [(c, l) for c, l, categorie in listes.ANTECEDENTS_COURTS if categorie == cat]
            for cat in ("personnel", "chirurgical", "allergie", "familial")
        },
        "categories": [("personnel", "Personnel"), ("chirurgical", "Chirurgical"),
                       ("allergie", "Allergie"), ("familial", "Familial")],
    }
