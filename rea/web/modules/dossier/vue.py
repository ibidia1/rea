"""L'en-tête du dossier d'un patient : ce qu'on doit voir avant de lire quoi
que ce soit d'autre, sur chacun de ses onglets.

Repris de `rea/ui/fiche.py` (bandeau d'état), sans Streamlit : une liste de
pastilles (texte, sens), que le gabarit met en forme. Le sens est toujours
dans le texte ; la couleur ne fait que le souligner.
"""

from __future__ import annotations

from ....database import Base
from ....models import dispositifs as dom_dispositifs
from ....models.dates import jour_hospitalisation
from ....services import dispositifs as dispositifs_service
from ....services import sejours as sejours_service

#: Les onglets du dossier déjà portés dans la nouvelle interface, dans
#: l'ordre de l'écran. Les autres restent dans l'interface actuelle.
ONGLETS = (("visite", "Visite"), ("identite", "Identité"), ("prescrit", "Prescrit"),
           ("surveillance", "Surveillance"), ("actes", "Explorations et actes"), ("bilans", "Bilans"), ("evolution", "Évolution"),
           ("sortie", "Sortie"))


def pastilles(base: Base, sejour: dict, a_la_date: str | None = None) -> list[tuple[str, str]]:
    resultat: list[tuple[str, str]] = []
    for a in sejours_service.allergies_du_patient(base, sejour["patient_id"]):
        resultat.append((f"Allergie : {a['libelle']}", "alerte"))
    resultat.append(
        (f"J{jour_hospitalisation(sejour['date_admission'])} d'hospitalisation", "info"))
    if sejour.get("traumatique") and sejours_service.est_polytraumatise(base, sejour["id"]):
        resultat.append(("Polytraumatisé", "fort"))
    etats = dispositifs_service.etats(base, sejour["id"], a_la_date)
    en_place = [e for e in etats if e.en_place]
    numeros = dom_dispositifs.numeros_distincts(en_place)
    for e in en_place:
        style = "fort" if e.type in ("intubation", "sedation", "eer") else "neutre"
        numero = numeros.get(e.id)
        resultat.append((e.texte if numero is None else f"{e.texte} {numero}", style))
    arret = dom_dispositifs.arret_sedation(etats)
    if arret is not None:
        resultat.append((arret.texte.split(" (")[0], "info"))
    if dom_dispositifs.intubation_a_retirer(etats) is not None:
        resultat.append(("⚠ " + dom_dispositifs.RAPPEL_INTUBATION, "attention"))
    return resultat


def entete(base: Base, sejour_id: str, a_la_date: str | None = None) -> dict | None:
    """Le séjour avec son patient et ses pastilles, ou None s'il n'existe pas."""
    sejour = sejours_service.sejour_avec_patient(base, sejour_id)
    if sejour is None:
        return None
    return {"sejour": sejour, "pastilles": pastilles(base, sejour, a_la_date),
            "onglets": ONGLETS}
