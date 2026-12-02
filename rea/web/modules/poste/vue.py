"""Le poste infirmier, pensé pour le téléphone (SPEC §5.8, Dossier
NéoParcours §12 et §13).

Repris de `rea/ui/infirmier.py`, avec ce que NéoParcours a appris :

* **« À faire »** : ce qui tombe dans les trois prochaines heures, pour tous
  mes malades, **les retards en tête** — on ne cherche plus ses prises
  patient par patient ;
* **mes malades triés par prochaine tâche**, et non par numéro de lit ;
* **des boutons qui disent ce qu'ils font** : « Donné » note la prise, et un
  second appui — un doigt qui insiste sur un réseau lent — ne l'efface pas.
  Défaire est un geste à part (« Annuler ») ;
* **des heures explicites** (« 20:00 · 01/12 ») : une relève de nuit ne
  confond pas le 2 h d'aujourd'hui avec celui d'hier.

Rien ici ne modifie une prescription : l'écran infirmier lit le prescrit et
note ce qui a été donné ou prélevé.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta

from .... import listes
from ....database import Base
from ....models import prescription as dom_prescription
from ....models import vacations as dom_vacations
from ....models.dates import age_ans, jour_hospitalisation
from ....services import administrations as adm_service
from ....services import affectations as affectations_service
from ....services import prelevements as prelevements_service
from ....services import premieres_prises as premieres_service
from ....services import prescriptions as prescriptions_service
from ....services import sejours as sejours_service
from ....services import supervision as supervision_service

#: L'horizon de « À faire » (Dossier NéoParcours §12).
HORIZON_HEURES = 3

RETARD, MAINTENANT, A_VENIR, FAIT = "retard", "maintenant", "a_venir", "fait"
#: Une seringue ou une perfusion qui coule : pas d'heure de prise, elle se
#: vérifie à la prise de poste. Elle n'est jamais « en retard ».
A_VERIFIER = "a_verifier"
VERIFIE = {adm_service.DONNE: "Débit vérifié", adm_service.NON_DONNE: "Non vérifié"}


def _virgule(texte: str) -> str:
    """« 0.5mg » → « 0,5mg » : la virgule décimale, partout à l'écran."""
    return re.sub(r"(\d)\.(\d)", r"\1,\2", texte)


def quand(instant: datetime) -> str:
    """« 20:00 · 01/12 » — jamais « hier », à cause des relèves de garde."""
    return f"{instant:%H:%M} · {instant:%d/%m}"


# -- la vacation ------------------------------------------------------------------

def postes(maintenant: datetime | None = None) -> list[dict]:
    """La vacation en cours, puis la précédente : on rattrape une prise de la
    fin de garde après la relève, sur la feuille de la bonne équipe."""
    maintenant = maintenant or datetime.now()
    rendu = []
    for instant in (maintenant, None):
        if instant is None:
            debut, _fin = dom_vacations.fenetre(rendu[0]["vacation"], rendu[0]["jour"])
            instant = debut - timedelta(minutes=1)
        code, jour = dom_vacations.jour_de_vacation(instant)
        debut, fin = dom_vacations.fenetre(code, jour)
        rendu.append({
            "vacation": code, "jour": jour.isoformat(),
            "libelle": dom_vacations.libelle(code), "horaire": dom_vacations.horaire(code),
            "debut": debut, "fin": fin,
            "titre": f"{dom_vacations.libelle(code)} du {jour:%d/%m} "
                     f"({dom_vacations.horaire(code)})",
        })
    return rendu


def poste_choisi(code: str | None, jour: str | None, maintenant: datetime | None = None) -> dict:
    """Le poste demandé s'il est l'actuel ou le précédent ; l'actuel sinon.
    Jamais un poste arbitraire : on ne coche pas la feuille d'il y a trois
    jours depuis un téléphone."""
    courant, precedent = postes(maintenant)
    if code == precedent["vacation"] and jour == precedent["jour"]:
        return {**precedent, "precedent": True}
    return {**courant, "precedent": False}


# -- un patient ----------------------------------------------------------------------

def identification(base: Base, sejour: dict) -> dict:
    """La même étiquette partout (D48) : lit, nom, âge, jour, allergies."""
    age = age_ans(sejour.get("date_naissance"))
    return {
        "sejour_id": sejour["id"], "lit": sejour["lit_admission"],
        "nom": sejour["nom_affichage"],
        "age": f"{age} ans" if age is not None else "âge ?",
        "j": jour_hospitalisation(sejour["date_admission"]),
        "allergies": [a["libelle"] for a in
                      sejours_service.allergies_du_patient(base, sejour["patient_id"])],
    }


def _etat(instant: datetime, maintenant: datetime) -> str:
    if instant + timedelta(hours=1) <= maintenant:
        return RETARD
    if instant <= maintenant:
        return MAINTENANT
    return A_VENIR


def _detail(note: dict, statuts: dict, libelle_motif) -> str:
    texte = statuts[note["statut"]]
    if note.get("motif_code"):
        texte += f" — {libelle_motif(note['motif_code'])}"
    if note.get("motif"):
        texte += f" ({note['motif']})"
    if note.get("date_heure_reelle"):
        texte += f" · {note['date_heure_reelle'][11:16]}"
    if note.get("soignant"):
        texte += f" · {note['soignant']}"
    return texte


def taches(base: Base, sejour: dict, poste: dict, maintenant: datetime | None = None) -> dict:
    """Les prises et les prélèvements de ce poste pour ce patient."""
    maintenant = maintenant or datetime.now()
    sid, jour = sejour["id"], poste["jour"]
    lignes = prescriptions_service.lignes_actives_le(base, sid, jour)
    avant = dom_prescription.heures_avant_admission(
        dom_prescription.admission_sur_la_journee(
            jour, sejour.get("date_admission"), sejour.get("heure_admission")))
    notees = adm_service.du_jour(base, sid, jour)
    a_donner = list(dom_vacations.prises_de_la_vacation(lignes, poste["vacation"], avant))
    # Le jour de l'admission (option D) : une première dose que le médecin a
    # ajoutée à l'arrivée est une prise comme les autres, à son heure.
    concernees = premieres_service.lignes_concernees(base, sejour, jour)
    heures_poste = dom_vacations.heures(poste["vacation"])
    premieres = set()
    for c in concernees:
        d = c["decision"]
        if d and d["choix"] == premieres_service.DONNER and d["heure"] in heures_poste \
                and (d["heure"], c["ligne"]) not in a_donner:
            a_donner.append((d["heure"], c["ligne"]))
            premieres.add((c["ligne"]["id"], d["heure"]))
    rang = {h: i for i, h in enumerate(heures_poste)}
    a_donner.sort(key=lambda p: (rang.get(p[0], 99), p[1].get("produit") or ""))
    prises = []
    for heure, ligne in a_donner:
        note = notees.get((ligne["id"], heure))
        instant = dom_vacations.instant_du_releve(jour, heure)
        # Ce qui coule sans heure de prise (seringue, perfusion) : à vérifier
        # à l'ouverture du poste, une seule fois.
        continu = ligne.get("voie") in ("PSE", "ENTREES") or ligne.get("rythme") == "continu"
        prises.append({
            "genre": "prise", "id": f"p-{ligne['id']}-{heure}", "sejour_id": sid,
            "ligne_id": ligne["id"], "heure": heure, "instant": instant, "quand": quand(instant),
            "texte": ("1re dose — " if (ligne["id"], heure) in premieres else "")
            + _virgule(" ".join(m for m in (dom_prescription.libelle_court(ligne),
                                            dom_prescription.dose_affichee(ligne)) if m)),
            "voie": listes.VOIES.get(ligne.get("voie"), {}).get("titre", ligne.get("voie") or ""),
            "continu": continu,
            "note": note, "fait": bool(note and note["statut"] == adm_service.DONNE),
            "non_fait": bool(note and note["statut"] == adm_service.NON_DONNE),
            "detail": _detail(note, VERIFIE if continu else adm_service.STATUTS,
                              adm_service.libelle_motif) if note else "",
            "etat": FAIT if note else (A_VERIFIER if continu else _etat(instant, maintenant)),
        })
    notes = prelevements_service.du_jour(base, sid, jour)
    prelevements = []
    for d in prelevements_service.de_la_vacation(base, sid, jour, poste["vacation"]):
        note = notes.get((d["examen_code"], d["heure"]))
        instant = dom_vacations.instant_du_releve(jour, d["heure"])
        prelevements.append({
            "genre": "prelevement", "id": f"e-{d['examen_code']}-{d['heure']}", "sejour_id": sid,
            "examen_code": d["examen_code"], "heure": d["heure"], "instant": instant,
            "quand": quand(instant), "texte": d["libelle"], "voie": "", "continu": False,
            "note": note, "fait": bool(note and note["statut"] == prelevements_service.FAIT),
            "non_fait": bool(note and note["statut"] == prelevements_service.NON_FAIT),
            "detail": _detail(note, prelevements_service.STATUTS,
                              prelevements_service.libelle_motif) if note else "",
            "etat": FAIT if note else _etat(instant, maintenant),
        })
    return {"prises": prises, "prelevements": prelevements,
            # Ce que le médecin a décidé (ou pas encore) des prises tombées
            # avant l'arrivée : l'infirmier le lit, il ne le décide pas.
            "premieres": [{"texte": _virgule(dom_prescription.libelle_court(c["ligne"])),
                           "note": premieres_service.texte(c["decision"]),
                           "a_decider": c["decision"] is None} for c in concernees],
            "si_besoin": [{"texte": _virgule(dom_prescription.libelle_court(l)),
                           "condition": l.get("condition_texte") or "si besoin"}
                          for l in dom_vacations.prises_conditionnelles(lignes)]}


def par_heure(elements: list[dict]) -> list[dict]:
    """Par heure de prise ; ce qui coule en continu forme son propre groupe,
    en tête : on le vérifie en prenant le poste."""
    continus = [e for e in elements if e["continu"]]
    groupes: list[dict] = []
    if continus:
        groupes.append({"heure": None, "quand": "À vérifier à la prise de poste — "
                                                "seringues et perfusions", "elements": continus})
    for e in (e for e in elements if not e["continu"]):
        if not groupes or groupes[-1]["heure"] != e["heure"]:
            groupes.append({"heure": e["heure"], "quand": e["quand"], "elements": []})
        groupes[-1]["elements"].append(e)
    return groupes


def resume(t: dict) -> dict:
    restantes = [e for e in t["prises"] + t["prelevements"] if e["etat"] not in (FAIT, A_VERIFIER)]
    return {
        "a_donner": sum(1 for e in t["prises"] if e["etat"] not in (FAIT, A_VERIFIER)),
        "a_verifier": sum(1 for e in t["prises"] if e["etat"] == A_VERIFIER),
        "a_prelever": sum(1 for e in t["prelevements"] if e["etat"] != FAIT),
        "retards": sum(1 for e in restantes if e["etat"] == RETARD),
        "prochaine": min((e["instant"] for e in restantes), default=None),
    }


# -- mes malades, à faire --------------------------------------------------------------

def mes_malades(base: Base, uid: str, poste: dict, maintenant: datetime | None = None) -> list[dict]:
    """Mes malades de ce poste, **triés par prochaine tâche** — les retards
    d'abord, puis ce qui vient ; un malade dont tout est fait passe en bas."""
    maintenant = maintenant or datetime.now()
    rendu = []
    for a in affectations_service.du_soignant(base, uid, poste["jour"], poste["vacation"]):
        sejour = sejours_service.sejour_avec_patient(base, a["sejour_id"])
        if sejour is None or sejour.get("date_sortie") or sejour.get("supprime"):
            continue
        t = taches(base, sejour, poste, maintenant)
        rendu.append({**identification(base, sejour), "affectation_id": a["id"],
                      "taches": t, "resume": resume(t)})
    lointain = datetime.max
    return sorted(rendu, key=lambda m: (m["resume"]["prochaine"] or lointain, m["lit"]))


def a_faire(malades: list[dict], maintenant: datetime | None = None) -> list[dict]:
    """Ce qui tombe d'ici trois heures, pour tous mes malades : en retard
    d'abord (le plus ancien en tête), puis maintenant, puis à venir. Les
    seringues et perfusions en continu n'y sont pas : elles se vérifient sur
    la page de chaque malade, en prenant le poste.

    `montrer_patient` : le nom n'est répété que lorsqu'il change d'une ligne
    à la suivante — dix lignes du même malade ne portent pas dix fois son nom
    et ses allergies."""
    maintenant = maintenant or datetime.now()
    limite = maintenant + timedelta(hours=HORIZON_HEURES)
    ordre = {RETARD: 0, MAINTENANT: 1, A_VENIR: 2}
    elements = []
    for m in malades:
        patient = {k: m[k] for k in ("sejour_id", "lit", "nom", "allergies")}
        for e in m["taches"]["prises"] + m["taches"]["prelevements"]:
            if e["etat"] in ordre and e["instant"] <= limite:
                elements.append({**e, "patient": patient})
    elements.sort(key=lambda e: (ordre[e["etat"]], e["instant"], e["patient"]["lit"]))
    precedent = None
    for e in elements:
        e["montrer_patient"] = e["patient"]["sejour_id"] != precedent
        precedent = e["patient"]["sejour_id"]
    return elements


def sejours_a_prendre(base: Base, mes: list[dict]) -> list[dict]:
    deja = {m["sejour_id"]: m["affectation_id"] for m in mes}
    return [{"sejour_id": s["id"], "lit": s["lit_admission"], "nom": s["nom_affichage"],
             "matricule": s.get("matricule"), "affectation_id": deja.get(s["id"])}
            for s in supervision_service.sejours_ouverts(base)]


def motifs() -> dict:
    return {
        "prise": [(c, l) for c, l, *_ in listes.MOTIFS_NON_ADMINISTRATION],
        "prelevement": [(c, l) for c, l, *_ in listes.MOTIFS_NON_PRELEVEMENT],
    }
