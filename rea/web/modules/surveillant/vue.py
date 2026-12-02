"""L'écran du surveillant (SPEC §5.9), repris de `rea/ui/surveillant.py`.

Il répond à des questions qui ne doivent demander aucune recherche :

1. **Ce qui ne peut pas attendre** : les non-donnés qui demandent une action
   (commander, poser une voie, prendre un avis), les relevés hors norme pas
   encore traités, les prises en retard du poste, et les malades que
   personne n'a pris sur ce poste ;
2. **qui s'occupe de qui**, avec le numéro pour appeler ;
3. **ce qui a changé** dans les prescriptions ;
4. **ce qu'il faut commander**, patient par patient.
"""

from __future__ import annotations

from datetime import date, datetime

from ....database import Base
from ....models import vacations as dom_vacations
from ....services import administrations as adm_service
from ....services import affectations as affectations_service
from ....services import alertes as alertes_service
from ....services import sejours as sejours_service
from ....services import supervision as supervision_service
from ....services import utilisateurs as utilisateurs_service
from ..poste import vue as poste_vue

VUES = (("urgent", "Ce qui ne peut pas attendre"), ("equipe", "Qui s'occupe de qui"),
        ("nouveautes", "Nouveautés du prescrit"), ("medicaments", "Médicaments à demander"))


def urgent(base: Base, maintenant: datetime) -> dict:
    poste = {**poste_vue.postes(maintenant)[0], "precedent": False}
    ouverts = supervision_service.sejours_ouverts(base)
    pris = {a["sejour_id"] for a in affectations_service.du_jour(base, poste["jour"], poste["vacation"])}
    retards = []
    for s in ouverts:
        sejour = sejours_service.sejour_avec_patient(base, s["id"])
        t = poste_vue.taches(base, sejour, poste, maintenant)
        en_retard = [e for e in t["prises"] + t["prelevements"] if e["etat"] == poste_vue.RETARD]
        if en_retard:
            retards.append({"sejour_id": s["id"], "lit": s["lit_admission"], "nom": s["nom_affichage"],
                            "elements": en_retard})
    non_donnes = adm_service.a_traiter(base, poste["jour"])
    par_action: dict[str, list] = {}
    for l in non_donnes:
        par_action.setdefault(l["action"], []).append(l)
    return {
        "poste": poste,
        "sans_infirmier": [s for s in ouverts if s["id"] not in pris],
        "retards": retards,
        "non_donnes": [(adm_service.ACTIONS[a], a, lignes) for a, lignes in par_action.items()],
        "alertes": alertes_service.regrouper(alertes_service.ouvertes(base)),
    }


def equipe(base: Base, jour: str) -> dict:
    toutes = affectations_service.du_jour(base, jour)
    colonnes = []
    for code in dom_vacations.codes():
        lignes = [a for a in toutes if a["vacation"] == code]
        par_soignant: dict[str, dict] = {}
        for a in lignes:
            s = par_soignant.setdefault(a["utilisateur_id"], {
                "nom": a["soignant"], "telephone": a.get("telephone"), "lits": []})
            s["lits"].append(a)
        colonnes.append({"code": code, "titre": f"{dom_vacations.libelle(code)} · "
                                                f"{dom_vacations.horaire(code)}",
                         "soignants": list(par_soignant.values())})
    return {
        "colonnes": colonnes,
        "soignants": [u for u in utilisateurs_service.actifs(base)
                      if u["role"] in ("infirmier", "surveillant")],
        "sejours": supervision_service.sejours_ouverts(base),
        "vacations": [(c, f"{dom_vacations.libelle(c)} ({dom_vacations.horaire(c)})")
                      for c in dom_vacations.codes()],
    }


def nouveautes(base: Base, jours: int) -> list[dict]:
    return supervision_service.nouveautes(base, depuis_jours=jours)


def medicaments(base: Base, jour: str) -> list[dict]:
    return supervision_service.medicaments_par_patient(base, jour)


def jour_par_defaut(maintenant: datetime) -> date:
    return dom_vacations.jour_de_vacation(maintenant)[1]
