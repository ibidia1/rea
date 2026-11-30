"""La pancarte d'un jour, prête à afficher : les voies dans l'ordre de la
visite, chaque ligne découpée en compteur / produit / dose, la sédation
reprise dans le bloc P.S.E., les bilans du jour, le total des entrées, et
l'état de la pancarte du lendemain.

Repris de `rea/ui/prescrit.py`, sans Streamlit. Aucune règle ici : le
découpage des lignes, les compteurs J, le bilan des entrées viennent des
services et du domaine, comme pour la feuille imprimée.
"""

from __future__ import annotations

import re

from .... import listes
from ....database import Base
from ....models import prescription as dom
from ....models.dates import lendemain
from ....services import dispositifs as dispositifs_service
from ....services import medicaments as medicaments_service
from ....services import pancarte as pancarte_service
from ....services import prescriptions as prescriptions_service
from ....services import vitesses as vitesses_service
from ...gabarits import nombre


def virgule(texte: str) -> str:
    """« 0,5 mg/cc » et non « 0.5 mg/cc » : la virgule décimale, à l'écran
    comme partout ailleurs. Seul un point entre deux chiffres est touché."""
    return re.sub(r"(?<=\d)\.(?=\d)", ",", texte or "")


def texte_vitesses(par_heure: dict[int, float]) -> str:
    """« 8 h : 25 · 16 h : 15 » — dans l'ordre de la journée du service."""
    return " · ".join(f"{h} h : {nombre(par_heure[h])}"
                      for h in dom.heures_de_la_journee() if h in par_heure)


def sedation(base: Base, sejour_id: str, jour: str) -> dict | None:
    """La sédation, posée comme dispositif et non prescrite en ligne, se lit
    pourtant dans le bloc P.S.E. : c'est une seringue comme une autre pour
    l'infirmier qui règle la pompe."""
    etats = dispositifs_service.etats(base, sejour_id, jour)
    en_cours = next((e for e in etats if e.type == "sedation" and e.en_place), None)
    if en_cours is None:
        return None
    details = en_cours.details or {}
    par_heure = vitesses_service.par_heure(base, vitesses_service.DISPOSITIF, en_cours.id,
                                           details.get("vitesse"), jour)
    return {"produit": details.get("molecules") or "Sédation",
            "vitesses": texte_vitesses(par_heure), "compteur": en_cours.texte}


def _ligne(base: Base, ligne: dict, jour: str) -> dict:
    # La DCI et la marque pour la reconnaître (« Imipénème (Tienam) ») : à
    # l'écran seulement, la base garde la seule DCI.
    etiquette, produit, dose = dom.parties_ligne(
        {**ligne, "produit": medicaments_service.nom_affiche(base, ligne.get("produit") or "")},
        jour,
    )
    par_heure = (vitesses_service.par_heure(base, vitesses_service.LIGNE, ligne["id"],
                                            ligne["vitesse"], jour)
                 if ligne.get("vitesse") is not None else {})
    return {
        "id": ligne["id"],
        "compteur": "" if etiquette.introduction else etiquette.texte,
        "introduction": etiquette.introduction,
        "dernier_jour": etiquette.dernier_jour,
        "produit": produit,
        "dose": virgule(dose),
        "active": ligne["statut"] == "active",
        # Une vitesse réglée plusieurs fois dans la journée se lit heure par
        # heure, sous la ligne ; une seule est déjà dans la dose.
        "vitesses": texte_vitesses(par_heure) if len(par_heure) > 1 else "",
    }


def pancarte(base: Base, sejour: dict, jour: str) -> dict:
    sid = sejour["id"]
    donnees = prescriptions_service.pancarte_du_jour(base, sid, jour)
    seda = sedation(base, sid, jour)
    voies = []
    for code in listes.ORDRE_VOIES:
        lignes = donnees["lignes_par_voie"].get(code, [])
        if not lignes and not (code == "PSE" and seda):
            continue
        voies.append({
            "code": code,
            "titre": listes.VOIES[code]["titre"],
            "sedation": seda if code == "PSE" else None,
            "lignes": [_ligne(base, l, jour) for l in lignes],
        })

    # Les bilans du jour, groupés par heure de prélèvement : l'ordre où
    # l'infirmier les tire.
    par_heure: dict[str, list[str]] = {}
    for b in donnees["bilans_demandes"]:
        libelle = listes.libelle(listes.EXAMENS_A_DEMANDER, b["examen_code"], b["examen_code"])
        par_heure.setdefault(b.get("heure_prelevement") or "—", []).append(libelle)
    bilans = [(h, ", ".join(sorted(par_heure[h]))) for h in sorted(par_heure)]

    demain = str(lendemain(jour))
    journee_demain = prescriptions_service.etat_journee(base, sid, demain) or {}
    entrees = donnees["bilan_entrees"]
    return {
        "jour": jour,
        "voies": voies,
        "bilans": bilans,
        "entrees_ml": entrees.total_ml,
        "entrees_incompletes": list(entrees.sans_debit),
        "demain": {
            "date": demain,
            "preparee": bool(journee_demain.get("preparee_le")),
            "validee": bool(journee_demain.get("validee_le")),
            "validee_le": journee_demain.get("validee_le"),
        },
        "impressions": [s for s in pancarte_service.snapshots_du_sejour(base, sid)
                        if s["date_jour"] in (jour, demain)],
    }
