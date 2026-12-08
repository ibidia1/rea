"""Le tableau des lits : les chiffres du service, une carte par lit, et les
pancartes du lendemain qui restent à préparer.

Repris de `rea/ui/lits.py`, sans Streamlit : des données, que le gabarit
met en forme.
"""

from __future__ import annotations

from datetime import date

from .... import config, listes
from ....database import Base
from ....models import prescription as dom
from ....models.dates import lendemain
from ....services import alertes as alertes_service
from ....services import bilans as bilans_service
from ....services import dispositifs as dispositifs_service
from ....services import lits as lits_service
from ....services import prescriptions as prescriptions_service
from ....services import sejours as sejours_service

#: Sur une carte étroite, seuls les dispositifs qui changent la conduite.
DISPOSITIFS_DE_CARTE = ("intubation", "sedation", "eer", "kt_central")
#: Ceux dont la durée en place se discute chaque jour à partir de J7.
DISPOSITIFS_A_REVOIR = ("kt_central", "kta", "sonde_urinaire", "picc", "ktsp", "intubation")
ANALYTES_SYNOPTIQUE = (("crp", "CRP"), ("creat", "Créat."), ("hb", "Hb"))


def _valeur(variation) -> str:
    """« 182 ↑ H » : la flèche dit le sens depuis le prélèvement d'avant,
    H / B le dépassement des bornes — lisibles sans ouvrir le dossier."""
    if variation is None or variation.valeur is None:
        return "—"
    v = variation.valeur
    texte = (str(int(v)) if float(v) == int(v) else f"{v:g}").replace(".", ",")
    if variation.delta:
        texte += " ↑" if variation.delta > 0 else " ↓"
    return texte + {"haut": " H", "bas": " B"}.get(variation.alerte or "", "")


def visite(base: Base, occupes: list[dict], etats: dict, aujourdhui: str, demain: str,
           prets: set[str]) -> dict:
    """La vue de la visite : une ligne par patient avec l'essentiel, et à côté
    ce qui demande une décision aujourd'hui. Tout est calculé depuis ce qui
    est déjà saisi — rien à ressaisir, rien à cocher."""
    lignes, echeances, anciens = [], [], []
    for lit in sorted(occupes, key=lambda l: l["lit"]):
        sid, qui = lit["sejour_id"], f"Lit {lit['lit']} · {lit['nom_affichage']}"
        pancarte = prescriptions_service.pancarte_du_jour(base, sid, aujourdhui)
        durees = []
        for ligne in pancarte["lignes"]:
            if ligne["statut"] != "active" or not ligne["duree_prevue_jours"]:
                continue
            etiquette = dom.etiquette_jour(ligne, aujourdhui)
            durees.append(f"{ligne['produit']} {etiquette.texte}")
            if etiquette.dernier_jour:
                echeances.append({"qui": qui, "sejour_id": sid, "sens": "attention",
                                  "texte": f"{ligne['produit']} — dernier jour ({etiquette.texte})"})
            elif etiquette.echue:
                echeances.append({"qui": qui, "sejour_id": sid, "sens": "alerte",
                                  "texte": f"{ligne['produit']} — au-delà de la durée prévue "
                                           f"({etiquette.texte})"})
        for e in etats.get(sid, []):
            if e.en_place and e.jour >= 7 and e.type in DISPOSITIFS_A_REVOIR:
                anciens.append({"qui": qui, "sejour_id": sid, "texte": e.texte})
        variations = {v.analyte: v for v in bilans_service.dernieres_variations(
            base, sid, [code for code, _ in ANALYTES_SYNOPTIQUE])}
        lignes.append({
            "lit": lit["lit"], "sejour_id": sid, "nom": lit["nom_affichage"],
            "j": lit["jour_hospitalisation"], "motif": motif_court(base, sid, lit["traumatique"]),
            "dispositifs": " · ".join(e.texte.split(" (")[0] for e in etats.get(sid, [])
                                      if e.en_place) or "—",
            "durees": " · ".join(durees) or "—",
            "entrees": f"{pancarte['bilan_entrees'].total_ml:.0f} mL",
            "analytes": [_valeur(variations.get(code)) for code, _ in ANALYTES_SYNOPTIQUE],
            "bilans_demain": _nb_bilans(base, sid, demain),
            "prete": sid in prets,
        })
    return {"synoptique": lignes, "echeances": echeances, "dispositifs_anciens": anciens,
            "colonnes_analytes": [libelle for _, libelle in ANALYTES_SYNOPTIQUE]}


def _nb_bilans(base: Base, sejour_id: str, jour: str) -> int:
    """Les examens déjà demandés pour ce jour-là (0 sans journée ouverte)."""
    if not prescriptions_service.etat_journee(base, sejour_id, jour):
        return 0
    return len(prescriptions_service.pancarte_du_jour(base, sejour_id, jour)["bilans_demandes"])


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
    cartes, a_preparer, prets = [], [], set()
    for lit in etat:
        carte = {"lit": lit["lit"], "chambre": lit["chambre"], "occupe": lit["occupe"]}
        if lit["occupe"]:
            sid = lit["sejour_id"]
            pastilles = [(f"J{lit['jour_hospitalisation']}", "info")]
            # Les alertes de surveillance d'abord : c'est ce qui appelle un geste.
            nb_alertes = len(alertes_service.regrouper(alertes_service.ouvertes(base, sid)))
            if nb_alertes:
                pastilles.append((f"{nb_alertes} relevé{'s' if nb_alertes > 1 else ''} hors norme",
                                  "alerte"))
            if sejours_service.allergies_du_patient(base, lit["patient_id"]):
                pastilles.append(("Allergie", "alerte"))
            for e in etats[sid]:
                if e.en_place and e.type in DISPOSITIFS_DE_CARTE:
                    style = "fort" if e.type != "kt_central" else "neutre"
                    pastilles.append((e.texte.split(" (")[0], style))
            pancarte_prete = prescriptions_service.pancarte_preparee(base, sid, demain)
            if pancarte_prete:
                prets.add(sid)
            else:
                a_preparer.append({"lit": lit["lit"], "nom": lit["nom_affichage"],
                                   "sejour_id": sid})
            carte.update(sejour_id=sid, nom=lit["nom_affichage"],
                         motif=motif_court(base, sid, lit["traumatique"]),
                         pastilles=pastilles[:6], pancarte_prete=pancarte_prete)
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
        **visite(base, occupes, etats, aujourdhui, demain, prets),
    }
