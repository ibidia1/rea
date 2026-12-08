"""La surveillance horaire : la grille qu'on lit, le relevé qu'on saisit.

Repris de `rea/ui/surveillance.py` (lecture du médecin) et de la partie
« Surveillance » de `rea/ui/infirmier.py`, avec la règle d'interface D48 de
NéoParcours : la **norme appliquée** à côté de chaque valeur, la
**tendance** par rapport à la mesure précédente, et une seule couleur
d'alarme, toujours accompagnée d'un texte.

Les heures se lisent dans l'ordre du poste (7 → 6) ; on ne totalise que ce
qui se totalise : extrêmes pour les constantes, somme pour les sorties.
"""

from __future__ import annotations

from datetime import date, timedelta

from .... import listes
from ....database import Base
from ....models import surveillance as dom
from ....models import vacations as dom_vacations
from ....services import alertes as alertes_service
from ....services import constantes as constantes_service
from ....services import evolution as evolution_service

ABREGE_TAILLE = {"myosis": "myo", "intermediaire": "int", "mydriase": "myd"}
ABREGE_REACTIVITE = {"reactive": "R", "areactive": "A"}
#: En toutes lettres au survol : « int R » ne se devine pas.
EN_CLAIR = {"myosis": "myosis", "intermediaire": "intermédiaire", "mydriase": "mydriase",
            "reactive": "réactive", "areactive": "aréactive"}


def _serie(base: Base, sejour_id: str, jour: str, cle: str) -> list[tuple]:
    """(instant, valeur) de la veille et du jour, dans l'ordre : la première
    mesure d'un jour se compare à la dernière de la veille."""
    veille = (date.fromisoformat(jour) - timedelta(days=1)).isoformat()
    points = []
    for j in (veille, jour):
        for heure, mesures in constantes_service.du_jour(base, sejour_id, j).items():
            if mesures.get(cle) is not None:
                points.append((dom_vacations.instant_du_releve(j, heure), mesures[cle]))
    return sorted(points)


def _pam_du_jour(grille: dict) -> dict[int, float]:
    return {h: dom.pam(m.get("pas"), m.get("pad")) for h, m in grille.items()
            if dom.pam(m.get("pas"), m.get("pad")) is not None}


def _cellule(cle: str, valeur) -> dict:
    sens, texte = dom.interpreter(cle, valeur)
    return {"texte": dom.nombre(valeur), "hors": bool(sens), "titre": texte}


def _rangee(cle: str, libelle: str, unite: str, valeurs: list, derniere=None) -> dict:
    norme = dom.norme(cle)
    nombres = [v for v in valeurs if v is not None]
    return {
        "libelle": libelle, "unite": unite, "norme": norme.texte if norme else "",
        "cellules": [_cellule(cle, v) if v is not None else None for v in valeurs],
        "extremes": (f"{dom.nombre(min(nombres))}–{dom.nombre(max(nombres))}"
                     if len(nombres) > 1 else dom.nombre(nombres[0]) if nombres else ""),
        "derniere": derniere,
    }


def derniere_valeur(points: list[tuple], cle: str, avant=None) -> dict | None:
    """La dernière mesure (avant `avant` si donné), avec sa tendance par
    rapport à la précédente et son interprétation."""
    if avant is not None:
        points = [p for p in points if p[0] < avant]
    if not points:
        return None
    instant, valeur = points[-1]
    precedente = points[-2][1] if len(points) > 1 else None
    sens, texte = dom.interpreter(cle, valeur)
    return {"texte": dom.nombre(valeur), "tendance": dom.tendance(valeur, precedente),
            "quand": f"{instant:%H:%M} · {instant:%d/%m}", "hors": bool(sens), "titre": texte}


def grille(base: Base, sejour: dict, jour: str, heures: tuple[int, ...]) -> dict:
    """Le tableau à lire : une rangée par constante relevée, une colonne par
    heure, la norme et la dernière valeur (avec sa tendance) en tête."""
    sid = sejour["id"]
    g = constantes_service.du_jour(base, sid, jour)
    etats = constantes_service.etats_du_jour(base, sid, jour)
    jetes = constantes_service.sacs_jetes_du_jour(base, sid, jour)
    rangees = []
    for cle, libelle, unite in constantes_service.VITALES:
        valeurs = [g.get(h, {}).get(cle) for h in heures]
        if any(v is not None for v in valeurs):
            rangees.append(_rangee(cle, libelle, unite, valeurs,
                                   derniere_valeur(_serie(base, sid, jour, cle), cle)))
        if cle == "pad":
            pam = _pam_du_jour(g)
            valeurs = [pam.get(h) for h in heures]
            if any(v is not None for v in valeurs):
                rangees.append(_rangee("pam", "PAM (calculée)", "mmHg", valeurs))

    for cle, libelle in constantes_service.PUPILLES:
        cases = []
        for h in heures:
            taille, react = constantes_service.lire_etat_pupille(etats.get(h, {}).get(cle))
            texte = " ".join(m for m in (ABREGE_TAILLE.get(taille or "", taille or ""),
                                         ABREGE_REACTIVITE.get(react or "", "")) if m)
            clair = ", ".join(EN_CLAIR.get(m, m) for m in (taille, react) if m)
            cases.append({"texte": texte, "hors": react == "areactive", "titre": clair}
                         if texte else None)
        if any(cases):
            rangees.append({"libelle": libelle, "unite": "", "norme": "", "cellules": cases,
                            "extremes": "", "derniere": None})

    drains = evolution_service.drains_du_jour(base, sid, jour)
    for drain in (d for d in drains if d["type"] == "drain_thoracique"):
        cle = constantes_service.cle_etat_drain(drain["dispositif_id"])
        cases = []
        for h in heures:
            mode, bulle = constantes_service.lire_etat_drain(etats.get(h, {}).get(cle))
            texte = " ".join(m for m in (listes.libelle(listes.ETATS_DRAIN_THORACIQUE, mode, "")
                                         if mode else "", "bulle" if bulle else "") if m)
            cases.append({"texte": texte, "hors": False, "titre": ""} if texte else None)
        if any(cases):
            rangees.append({"libelle": f"{drain['libelle']} — état", "unite": "", "norme": "",
                            "cellules": cases, "extremes": "", "derniere": None})

    recueils = list(constantes_service.SORTIES) + [
        (constantes_service.cle_drain(d["dispositif_id"]), d["libelle"], "mL") for d in drains]
    poids = sejour.get("poids_kg")
    reserves = []
    for cle, libelle, unite in recueils:
        niveaux = [g.get(h, {}).get(cle) for h in heures]
        if not any(v is not None for v in niveaux):
            continue
        rangees.append({
            "libelle": f"{libelle} — niveau lu", "unite": unite, "norme": "", "discret": True,
            "cellules": [{"texte": dom.nombre(v) + (" ↺" if (h, cle) in jetes else ""),
                          "hors": False, "titre": "sac vidé après ce relevé"
                          if (h, cle) in jetes else ""} if v is not None else None
                         for h, v in zip(heures, niveaux)],
            "extremes": "", "derniere": None})
        sorties = constantes_service.sorties_du_jour(base, sid, jour, cle)
        volumes = [sorties[h].volume_ml if h in sorties else None for h in heures]
        total = sum(v for v in volumes if v is not None)
        rangees.append({
            "libelle": f"{libelle} — sortie", "unite": unite, "norme": "",
            "cellules": [{"texte": dom.nombre(v), "hors": False, "titre": ""}
                         if v is not None else None for v in volumes],
            "extremes": f"total {dom.nombre(total)} {unite}", "derniere": None})
        if cle == "diurese" and poids:
            par_kg = [round(v / poids, 2) if v is not None else None for v in volumes]
            rangees.append(_rangee("diurese_kg_h", "Diurèse", "mL/kg/h", par_kg))
        for s in sorties.values():
            if s.anomalie:
                reserves.append(f"{libelle} à {s.instant:%H:%M} — {s.anomalie}")
    return {"heures": heures, "rangees": rangees, "reserves": reserves,
            "vide": not rangees, "sans_poids": not poids}


# -- le relevé d'une heure (infirmier) ---------------------------------------------------------

def formulaire(base: Base, sejour: dict, jour: str, heure: int, saisies: dict | None = None) -> dict:
    """Les champs du relevé de cette heure, préremplis, chacun avec sa norme
    et la dernière valeur relevée **avant** cette heure (et sa tendance)."""
    sid = sejour["id"]
    instant = dom_vacations.instant_du_releve(jour, heure)
    deja = constantes_service.du_jour(base, sid, jour).get(heure, {})
    etats = constantes_service.etats_du_jour(base, sid, jour).get(heure, {})
    jetes = constantes_service.sacs_jetes_du_jour(base, sid, jour)
    saisies = saisies or {}

    def valeur(cle):
        if cle in saisies:
            return saisies[cle]
        return dom.nombre(deja.get(cle)) if deja.get(cle) is not None else ""

    vitales = []
    for cle, libelle, unite in constantes_service.VITALES:
        norme = dom.norme(cle)
        vitales.append({
            "cle": cle, "libelle": libelle, "unite": unite, "valeur": valeur(cle),
            "norme": norme.texte if norme else ("baisse de 2 points = alerte" if cle == "glasgow" else ""),
            "avant": derniere_valeur(_serie(base, sid, jour, cle), cle, instant),
        })
    drains = evolution_service.drains_du_jour(base, sid, jour)
    recueils = [{"cle": cle, "libelle": libelle, "unite": unite, "valeur": valeur(cle),
                 "jete": (heure, cle) in jetes}
                for cle, libelle, unite in list(constantes_service.SORTIES) + [
                    (constantes_service.cle_drain(d["dispositif_id"]), d["libelle"], "mL")
                    for d in drains]]
    thoraciques = []
    for d in (d for d in drains if d["type"] == "drain_thoracique"):
        cle = constantes_service.cle_etat_drain(d["dispositif_id"])
        mode, bulle = constantes_service.lire_etat_drain(etats.get(cle))
        thoraciques.append({"cle": cle, "libelle": d["libelle"],
                            "mode": saisies.get(f"mode:{cle}", mode or ""),
                            "bullage": saisies.get(f"bulle:{cle}", bulle)})
    pupilles = []
    for cle, libelle in constantes_service.PUPILLES:
        taille, react = constantes_service.lire_etat_pupille(etats.get(cle))
        pupilles.append({"cle": cle, "libelle": libelle,
                         "taille": saisies.get(f"taille:{cle}", taille or ""),
                         "reactivite": saisies.get(f"react:{cle}", react or "")})
    return {
        "heure": heure, "quand": f"{instant:%H:%M} · {instant:%d/%m}",
        "vitales": vitales, "recueils": recueils, "thoraciques": thoraciques,
        "pupilles": pupilles,
        "modes": listes.ETATS_DRAIN_THORACIQUE, "tailles": listes.TAILLES_PUPILLE,
        "reactivites": listes.REACTIVITES_PUPILLE, "normes_signees": dom.normes_signees(),
    }


def lire_releve(form) -> tuple[dict, dict, set, dict, list]:
    """Le formulaire → (valeurs, textes, sacs jetés, saisies brutes, erreurs).

    Une case vide efface la mesure ; une case illisible **n'efface rien** et
    renvoie le formulaire : écrire 0 serait écrire un arrêt cardiaque."""
    from ... import formulaires as f

    valeurs, textes, saisies, erreurs = {}, {}, {}, []
    jetes = set()
    for cle in [k for k in form.keys() if k.startswith("v:")]:
        nom = cle[2:]
        saisies[nom] = (form.get(cle) or "").strip()
        libelle = "Drain" if nom.startswith(constantes_service.PREFIXE_DRAIN) \
            else constantes_service.libelle(nom)
        try:
            valeurs[nom] = f.nombre(form, cle, libelle)
        except f.Illisible as exc:
            erreurs.append(str(exc))
        if form.get(f"jete:{nom}"):
            jetes.add(nom)
    for cle in [k for k in form.keys() if k.startswith("mode:")]:
        nom = cle[5:]
        mode = form.get(cle) or None
        mode = mode if mode in listes.codes(listes.ETATS_DRAIN_THORACIQUE) else None
        bulle = bool(form.get(f"bulle:{nom}"))
        saisies[cle], saisies[f"bulle:{nom}"] = mode or "", bulle
        textes[nom] = constantes_service.etat_drain(mode, bulle)
    for cle, _l in constantes_service.PUPILLES:
        taille = form.get(f"taille:{cle}") or None
        react = form.get(f"react:{cle}") or None
        taille = taille if taille in listes.codes(listes.TAILLES_PUPILLE) else None
        react = react if react in listes.codes(listes.REACTIVITES_PUPILLE) else None
        saisies[f"taille:{cle}"], saisies[f"react:{cle}"] = taille or "", react or ""
        textes[cle] = constantes_service.etat_pupille(taille, react)
    return valeurs, textes, jetes, saisies, erreurs


def alertes_du_jour(base: Base, sejour_id: str, jour: str) -> list[dict]:
    return alertes_service.du_sejour(base, sejour_id, jour)
