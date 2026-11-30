"""Le tableau des lits : les chiffres du service, une carte par lit, et les
pancartes du lendemain qui restent à préparer.

Repris de `rea/ui/lits.py`, sans Streamlit : des données, que le gabarit
met en forme.
"""

from __future__ import annotations

from datetime import date

from .... import config, listes
from ....database import Base
from ....models.dates import lendemain
from ....services import dispositifs as dispositifs_service
from ....services import lits as lits_service
from ....services import prescriptions as prescriptions_service
from ....services import sejours as sejours_service

#: Sur une carte étroite, seuls les dispositifs qui changent la conduite.
DISPOSITIFS_DE_CARTE = ("intubation", "sedation", "eer", "kt_central")


def motif_court(base: Base, sejour_id: str, traumatique: bool | None) -> str:
    if traumatique:
        if sejours_service.est_polytraumatise(base, sejour_id):
            return "Polytraumatisé"
        regions = sejours_service.regions_traumatiques(base, sejour_id)
        if regions:
            return listes.libelle(listes.REGIONS_TRAUMATIQUES, regions[0])
        return "Traumatique"
    motifs = sejours_service.motifs_du_sejour(base, sejour_id)
    principal = next((m for m in motifs if m["principal"]), None)
    return listes.libelle_motif(principal["code"]) if principal else "Motif non précisé"


def tableau(base: Base, aujourdhui: str | None = None) -> dict:
    aujourdhui = aujourdhui or date.today().isoformat()
    demain = str(lendemain(aujourdhui))
    etat = lits_service.etat_des_lits(base)
    occupes = [l for l in etat if l["occupe"]]
    etats = {l["sejour_id"]: dispositifs_service.etats(base, l["sejour_id"]) for l in occupes}

    def compter(type_: str) -> int:
        return sum(1 for e in etats.values() if any(d.en_place and d.type == type_ for d in e))

    mouvements = lits_service.mouvements_du_jour(base, aujourdhui)
    cartes, a_preparer = [], []
    for lit in etat:
        carte = {"lit": lit["lit"], "chambre": lit["chambre"], "occupe": lit["occupe"]}
        if lit["occupe"]:
            sid = lit["sejour_id"]
            pastilles = [(f"J{lit['jour_hospitalisation']}", "info")]
            if sejours_service.allergies_du_patient(base, lit["patient_id"]):
                pastilles.append(("Allergie", "alerte"))
            for e in etats[sid]:
                if e.en_place and e.type in DISPOSITIFS_DE_CARTE:
                    style = "fort" if e.type != "kt_central" else "neutre"
                    pastilles.append((e.texte.split(" (")[0], style))
            carte.update(sejour_id=sid, nom=lit["nom_affichage"],
                         motif=motif_court(base, sid, lit["traumatique"]),
                         pastilles=pastilles[:4])
            if not prescriptions_service.pancarte_preparee(base, sid, demain):
                a_preparer.append({"lit": lit["lit"], "nom": lit["nom_affichage"],
                                   "sejour_id": sid})
        cartes.append(carte)

    nb = len(occupes)
    return {
        "aujourdhui": aujourdhui,
        "demain": demain,
        "metriques": [
            ("Occupés", f"{nb}/{config.NB_LITS}"),
            ("Libres", config.NB_LITS - nb),
            ("Occupation", f"{round(100 * nb / config.NB_LITS)} %"),
            ("Intubés", compter("intubation")),
            ("Sédatés", compter("sedation")),
            ("Admissions du jour", mouvements["admissions"]),
            ("Sorties du jour", mouvements["sorties"]),
        ],
        "cartes": cartes,
        "a_preparer": a_preparer,
    }
