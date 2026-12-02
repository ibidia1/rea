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

from .... import config, listes
from ....database import Base
from ....models import prescription as dom
from ....models import vacations as dom_vacations
from ....models.dates import lendemain
from ....services import administrations as adm_service
from ....services import affectations as affectations_service
from ....services import dispositifs as dispositifs_service
from ....services import medicaments as medicaments_service
from ....services import pancarte as pancarte_service
from ....services import premieres_prises as premieres_service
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
        "dose_modifiable": ligne["statut"] == "active" and ligne["voie"] not in ("SOINS", "KINE"),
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
        "historique": pancarte_service.snapshots_du_sejour(base, sid),
        "qui_coule": elements_qui_coulent(base, sejour, donnees["lignes"], jour),
        "soignants": soignants(base, sid),
        "non_donnes": non_donnes(base, sid, jour),
        "bilans_a_demander": bilans_a_demander(donnees["bilans_demandes"]),
        "premieres_prises": premieres_prises(base, sejour, jour),
    }


# -- autour de la pancarte ---------------------------------------------------------

def soignants(base: Base, sejour_id: str) -> list[dict]:
    """Qui s'occupe de ce patient, et à quel numéro l'appeler : la vacation en
    cours d'abord — c'est celle qu'on appelle maintenant."""
    vacation_courante, jour = affectations_service.poste_courant()
    resultat = []
    for a in sorted(affectations_service.du_sejour(base, sejour_id, jour),
                    key=lambda x: x["vacation"] != vacation_courante):
        resultat.append({
            "vacation": dom_vacations.libelle(a["vacation"]),
            "nom": a["soignant"],
            "telephone": a.get("telephone") or "",
            "courante": a["vacation"] == vacation_courante,
        })
    return resultat


def non_donnes(base: Base, sejour_id: str, jour: str) -> list[dict]:
    """Ce qui n'est pas passé ce jour-là : sans cela, une courbe qui ne baisse
    pas se lit comme un échec du traitement, alors que la dose n'a pas été
    donnée."""
    return [{
        "produit": medicaments_service.nom_affiche(base, l["produit"]),
        "heure": l["heure_prevue"],
        "motif": (l["libelle_motif"] or "motif non précisé")
                 + (f" ({l['motif']})" if l.get("motif") else ""),
    } for l in adm_service.non_donnees_du_sejour(base, sejour_id, jour)]


def elements_qui_coulent(base: Base, sejour: dict, lignes: list[dict], jour: str) -> list[dict]:
    """Ce dont on peut régler la vitesse heure par heure : les lignes qui
    portent une vitesse, et la sédation posée comme dispositif."""
    elements = []
    for ligne in lignes:
        if ligne.get("vitesse") is None or ligne["statut"] != "active":
            continue
        par_heure = vitesses_service.par_heure(base, vitesses_service.LIGNE, ligne["id"],
                                               ligne["vitesse"], jour)
        elements.append({"cible": vitesses_service.LIGNE, "id": ligne["id"],
                         "libelle": medicaments_service.nom_affiche(base, ligne["produit"]),
                         "vitesses": texte_vitesses(par_heure)})
    etats = dispositifs_service.etats(base, sejour["id"], jour)
    seda = next((e for e in etats if e.type == "sedation" and e.en_place), None)
    if seda is not None:
        details = seda.details or {}
        par_heure = vitesses_service.par_heure(base, vitesses_service.DISPOSITIF, seda.id,
                                               details.get("vitesse"), jour)
        elements.append({"cible": vitesses_service.DISPOSITIF, "id": seda.id,
                         "libelle": f"{details.get('molecules') or 'Sédation'} — sédation",
                         "vitesses": texte_vitesses(par_heure)})
    return elements


#: « Répéter toutes les N h » : les intervalles proposés.
INTERVALLES_REPETITION = (2, 3, 4, 6, 8, 12)


def bilans_a_demander(demandes: list[dict]) -> dict:
    """Les demandes déjà faites (une par examen **et** par heure, chacune
    retirable), et le formulaire d'ajout — qui ajoute sans rien effacer."""
    codes = listes.codes(listes.EXAMENS_A_DEMANDER)
    ordre = {h: i for i, h in enumerate(dom.heures_de_la_journee())}

    def rang(d):
        try:
            return ordre.get(int(str(d.get("heure_prelevement") or "8").split(":")[0]) % 24, 99)
        except ValueError:
            return 99

    return {
        "demandes": [{"id": d["id"], "heure": d.get("heure_prelevement") or "",
                      "libelle": listes.libelle(listes.EXAMENS_A_DEMANDER, d["examen_code"],
                                                d["examen_code"])}
                     for d in sorted(demandes, key=lambda d: (rang(d), d["examen_code"]))],
        "examens": [(c, listes.libelle(listes.EXAMENS_A_DEMANDER, c)) for c in codes],
        # Enregistrés autrefois, disparus du référentiel : à dire, jamais à taire.
        "oublies": sorted({d["examen_code"] for d in demandes} - set(codes)),
        "heure": config.HEURE_PRELEVEMENT_DEFAUT,
        "intervalles": INTERVALLES_REPETITION,
    }


def heures() -> list[int]:
    return list(dom.heures_de_la_journee())


# -- le formulaire d'ajout -----------------------------------------------------------

def formulaire_ajout(base: Base, voie: str) -> dict:
    """Ce qu'il faut pour dessiner le formulaire « Ajouter une ligne » d'une
    voie : ses champs (référentiel des voies) et les listes à proposer."""
    champs = set(listes.VOIES[voie]["champs"])
    if voie == "ENTREES":
        produits = [(listes.libelle(listes.PRODUITS_ENTREES, c), "")
                    for c in listes.codes(listes.PRODUITS_ENTREES)]
    else:
        produits = []
        for m in medicaments_service.catalogue(base):
            # « Imipénème · Tienam » : la marque est visible pour qu'on la
            # trouve en tapant « tie » ; c'est la DCI qui s'enregistre.
            noms = [n for n in (m.marque, *m.synonymes[:3]) if n]
            etiquette = " · ".join(noms) + ("  (ajoutée par le service)" if getattr(m, "locale", False) else "")
            produits.append((m.libelle, etiquette))
    return {
        "voie": voie,
        "titre": listes.VOIES[voie]["titre"],
        "champs": champs,
        "produits": produits,
        "unites": list(listes.UNITES),
        "rythmes": [(c, listes.libelle(listes.RYTHMES, c)) for c in listes.codes(listes.RYTHMES)],
        "additifs": [(c, listes.libelle(listes.ADDITIFS_PERFUSION, c))
                     for c in listes.codes(listes.ADDITIFS_PERFUSION)],
        "sous_types": [(c, listes.libelle(listes.SOUS_TYPES_ENTREES, c))
                       for c in listes.codes(listes.SOUS_TYPES_ENTREES)],
        "avec_indication": voie not in ("SOINS", "KINE"),
        "avec_duree": voie in ("IV", "PSE"),
        "mot_unites": "Nombre de comprimés" if voie == "PO" else "Nombre d'ampoules",
    }


def voies() -> list[tuple[str, str]]:
    return [(c, listes.VOIES[c]["titre"]) for c in listes.ORDRE_VOIES]


def apercu_jour(date_debut: str, jour: str) -> str:
    """« Introduit le 28/11 — la pancarte du 30/11 l'affichera « J3 ». »"""
    from ....models.dates import format_date_fr

    if date_debut == jour:
        return ""
    etiquette = dom.etiquette_jour({"date_debut": date_debut}, jour)
    return (f"Introduit le {format_date_fr(date_debut)} — la pancarte du "
            f"{format_date_fr(jour)} l'affichera « {etiquette.texte} ».")


def posologie(base: Base, ligne: dict) -> dict:
    """Le formulaire « changer la dose » d'une ligne, avec son historique."""
    versions = prescriptions_service.posologies(base, ligne["id"])
    from ....models.dates import format_date_fr

    return {
        "ligne": ligne,
        "libelle": f"{medicaments_service.nom_affiche(base, ligne['produit'])} — "
                   f"{virgule(dom.dose_affichee(ligne)) or 'sans dose'}",
        "historique": [
            f"{format_date_fr(v['date_debut'])} : {virgule(dom.dose_affichee(v)) or '—'}"
            + (f" ({v['motif_changement']})" if v["motif_changement"] else "")
            for v in versions
        ] if len(versions) > 1 else [],
        "unites": list(listes.UNITES),
        "rythmes": [(c, listes.libelle(listes.RYTHMES, c)) for c in listes.codes(listes.RYTHMES)],
    }


# -- prises tombées avant l'arrivée (option D) ------------------------------------------

def premieres_prises(base: Base, sejour: dict, jour: str) -> dict | None:
    """Le jour de l'admission : chaque ligne dont une prise tombe avant
    l'arrivée, avec ce qui a été décidé — ou rien, et c'est à décider."""
    concernees = premieres_service.lignes_concernees(base, sejour, jour)
    if not concernees:
        return None
    arrivee = concernees[0]["arrivee"]
    ordre = list(dom.heures_de_la_journee())
    rang = ordre.index(arrivee[0])
    lignes = []
    for c in concernees:
        horaires = {h % 24 for h in dom.horaires_pour_rythme(c["ligne"].get("rythme"),
                                                             c["ligne"].get("horaires_override"))}
        d = c["decision"]
        lignes.append({
            "ligne_id": c["ligne"]["id"],
            "produit": virgule(" ".join(m for m in (dom.libelle_court(c["ligne"]),
                                                    dom.dose_affichee(c["ligne"])) if m)),
            "tombees": ", ".join(f"{h:02d} h" for h in sorted(c["tombees"], key=ordre.index)),
            "prochaine": f"{c['prochaine']:02d} h" if c["prochaine"] is not None else "demain",
            "decision": d, "texte": c["texte"],
            "heures_donner": [h for h in ordre[rang:] if h not in horaires],
            "heures_recue": ordre[:rang + 1],
            "heure_donner": d["heure"] if d and d["choix"] == premieres_service.DONNER else arrivee[0],
            "heure_recue": d["heure"] if d and d["choix"] == premieres_service.DEJA_RECUE else arrivee[0],
        })
    return {"arrivee": f"{arrivee[0]:02d}:{arrivee[1]:02d}", "lignes": lignes,
            "a_decider": sum(1 for l in lignes if l["decision"] is None),
            "choix": premieres_service.CHOIX}
