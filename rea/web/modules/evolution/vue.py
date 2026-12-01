"""L'onglet Évolution : la journée qu'on documente à la visite (la dernière
close, pas celle en cours), ses rappels, ses scores, les quatre plans, le
bilan hydrique, les escarres, les avis et le compte rendu à coller dans le
DMI.

Repris de `rea/ui/evolution.py`, sans Streamlit.
"""

from __future__ import annotations

from .... import listes, protocoles
from ....database import Base
from ....models import avis as dom_avis
from ....models import prescription as dom
from ....models.dates import format_date_fr
from ....services import aides as aides_service
from ....services import avis as avis_service
from ....services import constantes as constantes_service
from ....services import definitions_cliniques
from ....services import evolution as evolution_service
from ....services import prescriptions as prescriptions_service
from ....services import scores as scores_service
from ....services import vitesses as vitesses_service
from ... import graphiques
from ...gabarits import nombre

#: Les cases des 24 h que les infirmiers relèvent heure par heure.
RELEVE_HORAIRE = {"diurese_24h": "diurese"}


def _texte(valeur) -> str:
    if valeur is None:
        return ""
    return nombre(valeur) if isinstance(valeur, (int, float)) else str(valeur)


def _options(type_: str) -> list[tuple[str, str]]:
    if type_ == "liste_pupilles":
        return [("", "—")] + [(c, listes.libelle(listes.PUPILLES, c)) for c in listes.codes(listes.PUPILLES)]
    if type_ == "oui_non":
        return [(c, listes.libelle(listes.OUI_NON, c)) for c in listes.codes(listes.OUI_NON)]
    return [(c, listes.libelle(listes.TROIS_ETATS_PRESENCE, c))
            for c in listes.codes(listes.TROIS_ETATS_PRESENCE)]


def rappels(base: Base, sejour_id: str, jour: str) -> list[dict]:
    resultat = []
    for r in aides_service.rappels(base, sejour_id, jour):
        protos = []
        for p in protocoles.protocoles_pour_regle(r["code"]):
            lignes = []
            for l in p.lignes_prescription:
                posologie = " ".join(str(m) for m in (l.get("dose"), l.get("unite")) if m)
                if l.get("vitesse"):
                    posologie += f" à {l['vitesse']} cc/h"
                detail = " · ".join(m for m in (posologie.strip(), l.get("rythme"), l.get("note")) if m)
                lignes.append(f"{l.get('voie', '?')} — {l.get('produit', '?')}"
                              + (f" ({detail})" if detail else ""))
            protos.append({"code": p.code, "titre": p.titre, "version_protocole": p.version,
                           "date": p.date_version, "signe_par": p.signe_par or "?",
                           "consignes": p.consignes, "lignes": lignes,
                           "explorations": [e.get("libelle") or e.get("type", "")
                                            for e in p.explorations_proposees]})
        resultat.append({**r, "protocoles": protos})
    return resultat


def _score(score, complement: str = "") -> dict:
    return {"libelle": score.libelle, "total": score.total, "complet": score.complet,
            "manquantes": list(score.manquantes), "valide": score.valide,
            "complement": complement}


def scores(base: Base, sejour_id: str, jour: str) -> dict:
    mortalite = scores_service.mortalite_predite(base, sejour_id)
    serie = scores_service.evolution_sofa(base, sejour_id)
    return {
        "sofa": _score(scores_service.sofa(base, sejour_id, jour)),
        "igs2": _score(scores_service.igs2(base, sejour_id),
                       f"Mortalité prédite : {mortalite * 100:.0f} %" if mortalite is not None else ""),
        "jsv": scores_service.jours_sans_ventilation(base, sejour_id),
        "courbe_sofa": graphiques.courbe([(format_date_fr(str(d))[:5], v) for d, v in serie],
                                         hauteur=140) if len(serie) >= 2 else None,
    }


def _definition(verdict) -> dict:
    return {"definition": verdict.definition, "applicable": verdict.applicable,
            "manquants": list(verdict.manquants), "rempli": verdict.rempli,
            "texte": verdict.texte.split(": ", 1)[-1] if verdict.applicable else ""}


def definitions(base: Base, sejour_id: str, jour: str, *, infection: bool, vaso: bool,
                hypotension: bool, lactate: float | None) -> list[dict]:
    """SDRA (Berlin), IRA (KDIGO), qSOFA, Sepsis-3. Les cases de Sepsis-3 ne
    s'enregistrent pas : un jugement clinique qu'aucune donnée ne déduit."""
    return [_definition(v) for v in (
        definitions_cliniques.sdra(base, sejour_id, jour),
        definitions_cliniques.ira(base, sejour_id, jour),
        definitions_cliniques.qsofa(base, sejour_id, jour),
        definitions_cliniques.sepsis(base, sejour_id, jour, infection_suspectee=infection,
                                     vasopresseurs=vaso, hypotension_persistante=hypotension,
                                     lactate=lactate))]


def _mode_drain(base: Base, sejour_id: str, jour: str, dispositif_id: str) -> str:
    """Le dernier mode noté d'un drain thoracique ce jour-là."""
    etats = constantes_service.etats_du_jour(base, sejour_id, jour)
    cle = constantes_service.cle_etat_drain(dispositif_id)
    texte = None
    for heure in sorted(etats):
        if cle in etats[heure]:
            texte = etats[heure][cle]
    mode, bullage = constantes_service.lire_etat_drain(texte)
    morceaux = ([listes.libelle(listes.ETATS_DRAIN_THORACIQUE, mode)] if mode else []) \
        + (["bullage"] if bullage else [])
    return ", ".join(morceaux).lower()


def plans(base: Base, sejour: dict, jour: str, valeurs: dict | None) -> list[dict]:
    """Les quatre plans, chacun avec ce que le logiciel sait déjà, ses champs,
    ses drains (hémodynamique) et son commentaire. `valeurs` : ce qui a été
    envoyé (formulaire revenu), sinon ce qui est enregistré."""
    sid = sejour["id"]
    existants = evolution_service.elements_du_jour(base, sid, jour)
    entree = evolution_service.journee(base, sid, jour) or {}
    resultat = []
    for cle_plan in evolution_service.PLANS:
        plan = cle_plan.replace("plan_", "")
        champs = []
        for cle, libelle, unite, type_, plage in listes.ELEMENTS_PLAN.get(plan, ()):
            valeur = valeurs.get(f"e_{cle}", "") if valeurs is not None else _texte(existants.get(cle))
            releve = ""
            if cle in RELEVE_HORAIRE:
                total = constantes_service.total_du_jour(base, sid, jour, RELEVE_HORAIRE[cle])
                if total.volume_ml is not None:
                    releve = (f"Relevé infirmier : {nombre(round(total.volume_ml))} mL sur "
                              f"{total.heures_comptees} h"
                              + ("" if total.complet else " — incomplet"))
            champs.append({"cle": cle, "libelle": f"{libelle} ({unite})" if unite else libelle,
                           "type": type_, "plage": plage, "valeur": valeur,
                           "options": _options(type_) if type_ != "nombre" else [],
                           "releve": releve})
        drains = []
        if cle_plan == "plan_hemodynamique":
            for d in evolution_service.drains_du_jour(base, sid, jour):
                drains.append({
                    "cle": d["cle"], "libelle": f"{d['libelle']} (mL)",
                    "valeur": valeurs.get(f"e_{d['cle']}", "") if valeurs is not None else _texte(d["valeur"]),
                    "mode": _mode_drain(base, sid, jour, d["dispositif_id"])
                    if d["type"] == "drain_thoracique" else None,
                })
        resultat.append({
            "cle": cle_plan, "titre": evolution_service.LIBELLES_PLANS[cle_plan],
            "auto": evolution_service.elements_automatiques(base, sid, plan, jour),
            "champs": champs, "drains": drains,
            "texte": valeurs.get(f"t_{cle_plan}", "") if valeurs is not None else (entree.get(cle_plan) or ""),
        })
    return resultat


def bilan_hydrique(base: Base, sejour: dict, jour: str) -> dict:
    """Entrées − (diurèse + drains + pertes insensibles), sur ce qui est
    enregistré. Rien tant qu'il manque une donnée."""
    sid = sejour["id"]
    existants = evolution_service.elements_du_jour(base, sid, jour)
    drains = [(d["libelle"], float(d["valeur"])) for d in evolution_service.drains_du_jour(base, sid, jour)
              if d["valeur"] is not None]
    bilan = dom.bilan_hydrique(
        prescriptions_service.lignes_actives_le(base, sid, jour),
        diurese_ml=existants.get("diurese_24h") if isinstance(existants.get("diurese_24h"), (int, float)) else None,
        drains=drains, poids_kg=sejour.get("poids_kg"),
        temperature_c=existants.get("temperature") if isinstance(existants.get("temperature"), (int, float)) else None,
        reglages_par_ligne=vitesses_service.reglages_du_sejour(base, sid), date_jour=jour)
    if bilan.net_ml is None:
        return {"disponible": False, "motif": bilan.motif_indisponible}
    detail = [f"Diurèse {nombre(round(bilan.diurese_ml))} mL"]
    if bilan.drains_ml:
        detail.append(f"Drains {bilan.texte_drains}")
    detail.append(f"Pertes insensibles {nombre(round(bilan.pertes_insensibles_ml))} mL")
    note = f"{bilan.formule_insensibles} — {nombre(bilan.poids_kg)} kg"
    if bilan.majoration_fievre_ml:
        note += f", {nombre(bilan.temperature_c)} °C (+ {nombre(round(bilan.majoration_fievre_ml))} mL)"
    return {"disponible": True, "net": ("+" if bilan.net_ml > 0 else "") + nombre(round(bilan.net_ml)),
            "entrees": nombre(round(bilan.entrees_ml)), "sorties": nombre(round(bilan.sorties_ml)),
            "detail": " · ".join(detail), "note": note}


def escarres(base: Base, sejour_id: str, jour: str) -> dict:
    return {
        "liste": [{"id": e["id"], "texte": f"{e['localisation']} — grade {e['grade'] or '?'} · "
                   f"constatée le {format_date_fr(e['date_constat'])} · "
                   + (f"guérie le {format_date_fr(e['date_guerison'])}" if e["date_guerison"] else "en cours"),
                   # Guérie « ce jour-là » n'a de sens que si elle existait déjà.
                   "en_cours": not e["date_guerison"] and e["date_constat"][:10] <= jour}
                  for e in evolution_service.escarres(base, sejour_id)],
        "localisations": list(listes.LOCALISATIONS_ESCARRE),
        "grades": list(listes.GRADES_ESCARRE),
    }


def avis(base: Base, sejour_id: str) -> dict:
    return {
        "liste": [{"id": a["id"], "texte": dom_avis.ligne_avis(a)}
                  for a in avis_service.du_sejour(base, sejour_id)],
        "specialites": [(c, lib) for c, _court, lib in listes.SPECIALITES_AVIS],
        "grades": [(c, lib) for c, _court, lib in listes.GRADES_AVIS],
    }
