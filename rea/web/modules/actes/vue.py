"""L'onglet Explorations et actes : dispositifs en place (avec leur compteur,
leur retrait, leur vitesse), historique, pose d'un dispositif, explorations
et leur cinétique.

Repris de `rea/ui/actes.py`, sans Streamlit.
"""

from __future__ import annotations

from .... import listes
from ....database import Base
from ....models import dispositifs as dom_dispositifs
from ....models.dates import format_date_fr
from ....services import dispositifs as dispositifs_service
from ....services import explorations as explorations_service
from ... import graphiques


def actes(base: Base, sejour: dict, *, type_pose: str | None, type_exploration: str | None,
          cinetique: str | None) -> dict:
    sid = sejour["id"]
    lignes = {l["id"]: l for l in dispositifs_service.du_sejour(base, sid)}
    etats = dispositifs_service.etats(base, sid)
    en_place = [e for e in etats if e.en_place]
    numeros = dom_dispositifs.numeros_distincts(en_place)
    cartes = []
    for e in en_place:
        config = listes.TYPES_DISPOSITIF.get(e.type, {})
        numero = numeros.get(e.id)
        cartes.append({
            "id": e.id,
            "type": e.libelle_type,
            "nom": e.texte if numero is None else f"{e.texte} {numero}",
            "pose": e.date_pose,
            "vitesse": "vitesse" in (config.get("champs") or ()),
            "vitesse_actuelle": (e.details or {}).get("vitesse"),
            "motifs": list(config.get("motifs_retrait") or []),
            "verbe": config.get("verbe_retrait", "Retirer"),
        })
    retires = [f"{e.texte} — posé le {format_date_fr(e.date_pose)}, retiré le "
               f"{format_date_fr(e.date_retrait)}" for e in etats if not e.en_place]

    intubation = dom_dispositifs.intubation_a_retirer(etats)
    canule = next((e for e in etats if e.en_place and e.type == "tracheotomie"), None)

    type_pose = type_pose if type_pose in listes.TYPES_DISPOSITIF else listes.ORDRE_DISPOSITIFS[0]
    config = listes.TYPES_DISPOSITIF[type_pose]
    deja = sum(1 for l in lignes.values() if l["type"] == type_pose)
    champs_pose = []
    for champ in config["champs"]:
        libelle, _prefixe, unite = listes.CHAMPS_DISPOSITIF[champ]
        champs_pose.append({"cle": champ, "libelle": f"{libelle} ({unite})" if unite else libelle,
                            "texte": champ in ("molecules", "technique"),
                            "drain": champ == "nature_drain"})
    intubation_en_place = next((e for e in en_place if e.type == "intubation"), None)

    explos = explorations_service.du_sejour(base, sid)
    type_exploration = (type_exploration if type_exploration in listes.TYPES_EXPLORATION
                        else next(iter(listes.TYPES_EXPLORATION)))
    historisables = [(t, c["cle"], f"{listes.TYPES_EXPLORATION[t]['libelle']} — {c['libelle']}")
                     for t in {e["type"] for e in explos} if t in listes.TYPES_EXPLORATION
                     for c in listes.champs_exploration(t) if c["type"] == "nombre"]
    graphique = None
    if cinetique and ":" in cinetique:
        t, cle = cinetique.split(":", 1)
        historique = explorations_service.historique_valeur(base, sid, t, cle)
        graphique = graphiques.courbe(
            [(h["date_heure"][:16].replace("T", " "), h["valeur_num"]) for h in historique])

    return {
        "cartes": cartes,
        "retires": retires,
        "rappel_intubation": ({"id": intubation.id, "date": canule.date_pose,
                               "texte": dom_dispositifs.RAPPEL_INTUBATION}
                              if intubation is not None and canule is not None else None),
        "types": [(c, listes.libelle_dispositif(c)) for c in listes.ORDRE_DISPOSITIFS],
        "pose": {
            "type": type_pose, "libelle": listes.libelle_dispositif(type_pose),
            "sites": list(config["sites"]), "champs": champs_pose,
            "repete": config.get("libelle_repete") if deja else None, "deja": deja,
            "draine": bool(config.get("draine")),
            "relais_possible": type_pose == "tracheotomie" and intubation_en_place is not None,
            "intubation": intubation_en_place.texte.split(" (")[0] if intubation_en_place else "",
        },
        "natures_drain": [(c, listes.libelle(listes.NATURES_DRAIN, c))
                          for c in listes.codes(listes.NATURES_DRAIN)],
        "explorations": [{"date": e["date_heure"][:10],
                          "texte": explorations_service.texte_exploration(base, e)[2:]}
                         for e in explos[:15]],
        "types_exploration": [(c, v["libelle"]) for c, v in listes.TYPES_EXPLORATION.items()],
        "exploration": {"type": type_exploration,
                        "libelle": listes.TYPES_EXPLORATION[type_exploration]["libelle"],
                        "champs": listes.champs_exploration(type_exploration)},
        "historisables": sorted(historisables, key=lambda x: x[2]),
        "cinetique": cinetique or "",
        "graphique": graphique,
    }
