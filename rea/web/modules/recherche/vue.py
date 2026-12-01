"""La Recherche : une cohorte définie par des filtres (dans l'adresse, pour
qu'une vue se partage et se recharge), puis une vue à la fois.

Repris de `rea/ui/recherche.py`, sans Streamlit. Les calculs sont tous dans
`services/statistiques.py` et `services/croisements.py`.
"""

from __future__ import annotations

from .... import listes
from ....database import Base
from ....services import croisements as croisements_service
from ....services import statistiques as stats
from ... import formulaires as f
from ... import graphiques
from ...gabarits import nombre

VUES = (
    ("descriptif", "Tableau descriptif"), ("indicateurs", "Indicateurs de service"),
    ("mois", "Mois par mois"), ("gravite", "Gravité et mortalité"),
    ("croisements", "Croisements"), ("apyrexie", "Délai d'apyrexie"),
    ("antibiotiques", "Antibiotiques"), ("qualite", "Qualité des données"),
    ("methode", "Méthode"), ("export", "Export"),
)
STATUTS = (("tous", "Tous"), ("clos", "Clos seulement"), ("decedes", "Décédés"),
           ("survivants", "Survivants"))
MOTIFS = (("tous", "Tous"), ("trauma", "Traumatique"), ("non_trauma", "Non traumatique"))


def filtres(q) -> tuple[stats.Filtres, dict]:
    """Les filtres lus dans l'adresse, et leurs valeurs pour le formulaire."""
    debut, fin = f.jour(q.get("debut")), f.jour(q.get("fin"))

    def entier(cle, defaut):
        try:
            return int(q.get(cle) or defaut)
        except ValueError:
            return defaut

    age_min, age_max = entier("age_min", 0), entier("age_max", 120)
    statut = q.get("statut") if q.get("statut") in dict(STATUTS) else "tous"
    motif = q.get("motif") if q.get("motif") in dict(MOTIFS) else "tous"
    provenances = tuple(p for p in q.getlist("provenance") if p in listes.codes(listes.PROVENANCES))
    dispositifs = tuple(d for d in q.getlist("dispositif") if d in listes.ORDRE_DISPOSITIFS)
    filtre = stats.Filtres(
        date_debut=debut.isoformat() if debut else None,
        date_fin=fin.isoformat() if fin else None,
        traumatique={"tous": None, "trauma": True, "non_trauma": False}[motif],
        age_min=age_min or None, age_max=age_max if age_max < 120 else None,
        provenances=provenances, dispositifs=dispositifs,
        decedes={"tous": None, "clos": None, "decedes": True, "survivants": False}[statut],
        sejours_clos_seulement=statut != "tous",
    )
    return filtre, {
        "debut": debut.strftime("%d/%m/%Y") if debut else "",
        "fin": fin.strftime("%d/%m/%Y") if fin else "", "age_min": age_min, "age_max": age_max,
        "statut": statut, "motif": motif, "provenances": set(provenances),
        "dispositifs": set(dispositifs),
    }


def options() -> dict:
    return {
        "provenances": [(c, listes.libelle(listes.PROVENANCES, c)) for c in listes.codes(listes.PROVENANCES)],
        "dispositifs": [(c, listes.libelle_dispositif(c)) for c in listes.ORDRE_DISPOSITIFS],
        "statuts": STATUTS, "motifs": MOTIFS, "vues": VUES,
    }


def _pct(x) -> str:
    return f"{x * 100:.0f} %"


def _fr(texte: str) -> str:
    return texte.replace(".", ",")


def indicateurs(base: Base, selection: list[dict]) -> dict:
    morts = stats.mortalite(base, selection)
    taux = []
    for t in stats.taux_infections_dispositifs(base, selection):
        ic = t.intervalle
        taux.append({
            "libelle": t.libelle, "unite": t.unite, "note": t.note,
            "valeur": "—" if t.valeur is None else _fr(f"{t.valeur:.1f}"),
            "detail": "Incalculable : aucun jour-dispositif enregistré." if t.valeur is None
            else _fr(f"{t.numerateur} infections / {t.denominateur} jours-dispositif · "
                     f"IC95 {ic.bas:.1f}–{ic.haut:.1f}"),
        })
    v = stats.indicateurs_ventilation(base, selection)
    tnp, echec = v["taux_non_programmees"], v["taux_echec"]
    ic_r = morts["ic_rapport"]
    return {
        "sejours": len(selection), "journees": stats.journees_hospitalisation(base, selection),
        "mortalite": _pct(morts["mortalite_observee"]) if morts["mortalite_observee"] is not None else "—",
        "morts": morts,
        "ic_mortalite": (f"{morts['deces']}/{morts['sejours_clos']} — intervalle de confiance à 95 % : "
                         f"{morts['ic_mortalite'].bas * 100:.0f} à {morts['ic_mortalite'].haut * 100:.0f} %")
        if morts["ic_mortalite"] else "",
        "rapport": (nombre(morts["rapport_observe_attendu"])
                    + (_fr(f" — IC95 {ic_r.bas:.2f} à {ic_r.haut:.2f}") if ic_r else ""))
        if morts["rapport_observe_attendu"] is not None else None,
        "taux": taux,
        "ventilation": {
            "ratio": _fr(f"{v['ratio_utilisation']:.2f}") if v["ratio_utilisation"] is not None else "—",
            "non_programmees": _fr(f"{tnp.valeur:.1f} / 100 j VM") if tnp else "—",
            "detail_np": _fr(f"{v['extubations_non_programmees']} sur {v['jours_vm']} jours de ventilation"
                             f" · IC95 {tnp.bas:.1f}–{tnp.haut:.1f}") if tnp else "aucun jour de ventilation",
            "echecs": f"{v['echecs_extubation']}/{v['extubations_programmees']}"
            + (f" ({echec.valeur * 100:.0f} %)" if echec else ""),
            "detail_echec": f"IC95 {echec.bas * 100:.0f}–{echec.haut * 100:.0f} % · repère habituel : 10 à 20 %"
            if echec else "",
        },
    }


def mois(base: Base, selection: list[dict]) -> dict:
    tendances = stats.tendances_mensuelles(base, selection)
    if len(tendances) < 3:
        return {"assez": False}
    centre, points = stats.carte_mortalite(tendances)
    return {
        "assez": True, "centre": _pct(centre) if centre is not None else None,
        "carte": graphiques.carte_controle(points, centre) if centre is not None else None,
        "signaux": [f"{p.periode} ({p.signal})" for p in points if p.signal],
        "tendances": [{**m, "duree_mediane": nombre(m["duree_mediane"])} for m in tendances],
    }


def gravite(base: Base, selection: list[dict]) -> dict:
    cal = stats.calibration_igs2(base, selection)
    auc = cal["auroc"]
    return {
        "n": cal["n"],
        "classes": [{"classe": c["classe"], "n": c["n"], "predite": _pct(c["predite"]),
                     "observee": f"{c['observes']}/{c['n']} ({c['mortalite'].valeur * 100:.0f} %)",
                     "ic": f"{c['mortalite'].bas * 100:.0f}–{c['mortalite'].haut * 100:.0f} %",
                     "attendus": nombre(c["attendus"])} for c in cal["classes"]],
        "auroc": _fr(f"{auc.valeur:.2f}") if auc else None,
        "auroc_ic": _fr(f"IC95 {auc.bas:.2f}–{auc.haut:.2f}") if auc else "",
    }


def lire_seuils(saisie: str) -> tuple[float, ...] | None:
    """« 100, 200, 300 » → (100.0, 200.0, 300.0) ; None si vide ou illisible.
    Le point est le séparateur décimal : la virgule sépare les seuils."""
    if not saisie.strip():
        return None
    try:
        return tuple(sorted(float(m) for m in saisie.replace(";", " ").replace(",", " ").split())) or None
    except ValueError:
        return None


def croisements(base: Base, selection: list[dict], q) -> dict:
    facteurs = croisements_service.facteurs_disponibles(base)
    familles: dict[str, list] = {}
    for v in facteurs:
        familles.setdefault(v.famille, []).append(v)
    resultats = list(croisements_service.RESULTATS)
    resultat = next((r for r in resultats if r.code == q.get("resultat")), resultats[0])
    famille = q.get("famille") if q.get("famille") in familles else None
    facteur = next((v for v in familles.get(famille, []) if v.code == q.get("facteur")), None)
    donnees = {
        "resultats": [(r.code, r.libelle) for r in resultats], "resultat": resultat.code,
        "familles": sorted(familles), "famille": famille,
        "facteurs": [(v.code, v.libelle) for v in familles.get(famille, [])],
        "facteur": facteur.code if facteur else None, "nb_facteurs": len(facteurs),
        "nb_familles": len(familles), "continu": bool(facteur and facteur.genre == "continu"),
        "seuils": q.get("seuils", ""), "erreur": None, "tableau": None,
    }
    if facteur is None:
        return donnees
    seuils = None
    if facteur.genre == "continu":
        if "seuils" not in q:
            defaut = croisements_service.SEUILS_CLINIQUES.get(facteur.code)
            donnees["seuils"] = ", ".join(nombre(s).replace(",", ".") for s in defaut) if defaut else ""
        seuils = lire_seuils(donnees["seuils"])
        if donnees["seuils"].strip() and seuils is None:
            donnees["erreur"] = "Seuils illisibles — des nombres séparés par des virgules."
            return donnees
    c = croisements_service.croiser(base, selection, code_facteur=facteur.code,
                                    code_resultat=resultat.code, seuils=seuils)
    donnees["tableau"] = {
        "titre": f"{c.resultat.libelle} selon {c.facteur.libelle}",
        "retenus": c.total - c.non_renseignes,
        "strates": [{"libelle": str(s.libelle), "effectif": s.effectif, "texte": s.texte,
                     "interpretable": s.interpretable} for s in c.strates],
        "avertissements": c.avertissements,
    }
    return donnees


def apyrexie(base: Base, selection: list[dict], produit: str | None) -> dict:
    produits = [v.code.split(":", 1)[1] for v in croisements_service.facteurs_disponibles(base)
                if v.code.startswith("produit:")]
    donnees = {"produits": produits, "produit": produit if produit in produits else None,
               "r": None}
    if donnees["produit"] is None:
        return donnees
    r = croisements_service.delai_apyrexie(base, selection, donnees["produit"])
    km = r.kaplan_meier
    donnees["r"] = {
        "episodes": r.episodes,
        "decroches": f"{r.decroches}/{r.episodes}"
        + (f" ({r.part_decroches * 100:.0f} %)" if r.part_decroches is not None else ""),
        "mediane": f"{km.mediane:.0f} j" if km.mediane is not None else "non atteint",
        "courbe": graphiques.courbe_escalier(km.temps, [round((1 - s) * 100) for s in km.survie])
        if km.temps else None,
        "delais": ", ".join(str(d) for d in sorted(r.delais)),
        "delai_median": f"{r.delai_median:.0f} j" if r.delai_median is not None else None,
        "avertissements": r.avertissements,
    }
    return donnees


def qualite(base: Base, selection: list[dict]) -> dict:
    lignes = []
    for ligne in stats.qualite_des_donnees(base, selection):
        concernes, renseignes = ligne["concernes"], ligne["renseignes"]
        if not concernes:
            continue
        part = renseignes / concernes
        lignes.append({
            "titre": f"{ligne['donnee']} — {renseignes}/{concernes} ({part * 100:.0f} %)",
            # Le niveau se dit en mots : sous 80 %, la donnée n'est plus exploitable.
            "niveau": "complet" if not ligne["manquants"] else
            "à compléter" if part >= 0.95 else "incomplet" if part >= 0.8 else "inexploitable en l'état",
            "manquants": ligne["manquants"],
        })
    a_relancer = stats.a_relancer_j28(selection)
    return {"lignes": lignes, "j28": a_relancer[:25], "j28_reste": max(0, len(a_relancer) - 25)}
