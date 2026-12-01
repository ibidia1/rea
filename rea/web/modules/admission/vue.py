"""Le formulaire d'admission — pour admettre, et pour corriger une
admission plus tard : les mêmes champs, les mêmes règles.

Repris de `rea/ui/admission.py` et `rea/ui/identite.py` (« Modifier
l'admission »), sans Streamlit. `options()` dit quoi proposer, `lire()` lit
ce qui a été envoyé et refuse ce qui ne se lit pas.
"""

from __future__ import annotations

from datetime import date, datetime

from .... import listes, protocoles, referentiels
from ....database import Base
from ....services import sejours as sejours_service
from ... import formulaires as f


def _paires(liste) -> list[tuple[str, str]]:
    return [(c, listes.libelle(liste, c)) for c in listes.codes(liste)]


def options() -> dict:
    return {
        "sexes": _paires(listes.SEXES),
        "groupes": _paires(referentiels.charger("groupes_sanguins")),
        "provenances": _paires(listes.PROVENANCES),
        "types_admission": _paires(referentiels.charger("types_admission")),
        "maladies": _paires(referentiels.charger("maladies_chroniques_igs2")),
        "regions": _paires(listes.REGIONS_TRAUMATIQUES),
        "mecanismes": _paires(listes.MECANISMES),
        # Catégorie puis motif : la liste à plat compte près de quarante
        # entrées, regroupées comme dans le référentiel (SPEC §4.4).
        "motifs": [(categorie, [(c, l) for c, l, _p in entrees])
                   for categorie, entrees in listes.MOTIFS_NON_TRAUMATIQUES.items()],
    }


def valeurs_du_sejour(base: Base, sejour: dict) -> dict:
    """Le formulaire de correction, rempli avec ce qui est enregistré."""
    motifs = sejours_service.motifs_du_sejour(base, sejour["id"])
    regions = sejours_service.regions_traumatiques_detail(base, sejour["id"])

    def texte(valeur):
        if valeur is None:
            return ""
        return str(valeur).replace(".", ",") if isinstance(valeur, float) else str(valeur)

    naissance = sejour.get("date_naissance")
    return {
        "matricule": sejour.get("matricule") or "",
        "nom": sejour.get("nom_affichage") or "",
        "date_naissance": date.fromisoformat(naissance[:10]).strftime("%d/%m/%Y") if naissance else "",
        "sexe": sejour.get("sexe") or "non_renseigne",
        "groupe": sejour.get("groupe_sanguin") or "non_renseigne",
        "poids": texte(sejour.get("poids_kg")),
        "taille": texte(sejour.get("taille_cm")),
        "creatinine": texte(sejour.get("creatinine_base")),
        "glasgow": texte(sejour.get("glasgow_initial")),
        "date_admission": date.fromisoformat(sejour["date_admission"][:10]).strftime("%d/%m/%Y"),
        "heure_admission": sejour.get("heure_admission") or "",
        "provenance": sejour.get("provenance_type") or "",
        "provenance_detail": sejour.get("provenance_detail") or "",
        "type_admission": sejour.get("type_admission") or "non_renseigne",
        "maladie_chronique": sejour.get("maladie_chronique_igs2") or "non_renseigne",
        "traumatique": "1" if sejour.get("traumatique") else "0",
        "regions": {r["region"] for r in regions},
        **{f"precision_{r['region']}": r["precision"] or "" for r in regions},
        "mecanisme": sejour.get("mecanisme") or "",
        "mecanisme_detail": sejour.get("mecanisme_detail") or "",
        "motif_principal": next((m["code"] for m in motifs if m["principal"]), ""),
        "motifs_associes": {m["code"] for m in motifs if not m["principal"]},
    }


def valeurs_neuves() -> dict:
    return {
        "sexe": "non_renseigne", "groupe": "non_renseigne",
        "date_admission": date.today().strftime("%d/%m/%Y"),
        "heure_admission": datetime.now().strftime("%H:%M"),
        "traumatique": "0", "regions": set(), "motifs_associes": set(),
        "type_admission": "non_renseigne", "maladie_chronique": "non_renseigne",
    }


def valeurs_envoyees(formulaire) -> dict:
    """Ce qui a été tapé, pour rendre le formulaire tel quel s'il revient."""
    valeurs = {k: str(v) for k, v in formulaire.multi_items()}
    valeurs["regions"] = set(f.plusieurs(formulaire, "region"))
    valeurs["motifs_associes"] = set(f.plusieurs(formulaire, "motif_associe"))
    valeurs["protocoles"] = set(f.plusieurs(formulaire, "protocole"))
    return valeurs


def lire(formulaire, *, creation: bool) -> dict:
    """Les valeurs typées de l'admission. `f.Illisible` si l'une ne se lit pas."""
    non_identifie = creation and f.coche(formulaire, "non_identifie")
    traumatique = f.texte(formulaire, "traumatique") == "1"
    glasgow = f.entier(formulaire, "glasgow", "Glasgow à l'arrivée")
    if glasgow is not None and not 3 <= glasgow <= 15:
        raise f.Illisible("Glasgow à l'arrivée : entre 3 et 15.")
    codes_regions = set(listes.codes(listes.REGIONS_TRAUMATIQUES))
    regions = [r for r in f.plusieurs(formulaire, "region") if r in codes_regions] if traumatique else []
    tous_motifs = {c for c, _l, _g in listes.motifs_a_plat()}
    principal = f.texte(formulaire, "motif_principal")
    principal = principal if (principal in tous_motifs and not traumatique) else None
    mecanisme = f.texte(formulaire, "mecanisme") if traumatique else None
    return {
        "non_identifie": non_identifie,
        "matricule": f.texte(formulaire, "matricule"),
        "nom": f.texte(formulaire, "nom"),
        "date_naissance": None if non_identifie else f.date_saisie(
            formulaire, "date_naissance", "Date de naissance", obligatoire=False),
        "sexe": f.texte(formulaire, "sexe") or "non_renseigne",
        "groupe": f.texte(formulaire, "groupe") or None,
        "poids": f.nombre(formulaire, "poids", "Poids"),
        "taille": f.nombre(formulaire, "taille", "Taille"),
        "creatinine": f.nombre(formulaire, "creatinine", "Créatinine antérieure"),
        "glasgow": glasgow,
        "date_admission": f.date_saisie(formulaire, "date_admission", "Date d'admission"),
        "heure_admission": f.heure_saisie(formulaire, "heure_admission", "Heure d'admission"),
        "provenance": f.texte(formulaire, "provenance") or None,
        "provenance_detail": f.texte(formulaire, "provenance_detail") or None,
        "readmission": creation and f.coche(formulaire, "readmission"),
        "motif_readmission": f.texte(formulaire, "motif_readmission") or None,
        "type_admission": f.texte(formulaire, "type_admission") or None,
        "maladie_chronique": f.texte(formulaire, "maladie_chronique") or None,
        "traumatique": traumatique,
        "regions": regions,
        "precisions": {r: f.texte(formulaire, f"precision_{r}") for r in regions
                       if f.texte(formulaire, f"precision_{r}")},
        "mecanisme": mecanisme or None,
        "mecanisme_detail": (f.texte(formulaire, "mecanisme_detail") or None) if traumatique else None,
        "motif_principal": principal,
        "motifs_associes": [m for m in f.plusieurs(formulaire, "motif_associe")
                            if m in tous_motifs and m != principal],
    }


def protocoles_proposes(*, traumatique: bool, regions: list[str], motif_principal: str | None,
                        motifs_associes: list[str]) -> list:
    """Les protocoles validés et signés dont le déclencheur correspond au
    motif choisi (SPEC §4.5, règle de sécurité 1) — jamais un brouillon."""
    trouves: dict[str, object] = {}
    if traumatique:
        for region in regions:
            for p in protocoles.protocoles_pour_region_traumatique(region):
                trouves[p.code] = p
    for motif in ([motif_principal] if motif_principal else []) + list(motifs_associes):
        for p in protocoles.protocoles_pour_motif(motif):
            trouves[p.code] = p
    return list(trouves.values())
