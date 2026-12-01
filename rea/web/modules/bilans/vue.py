"""L'onglet Bilans : saisir (gaz du sang en tête, puis la biologie par
groupe, la microbiologie), ou relire (dernière valeur et sa variation, le
tableau par date, les courbes, le texte prêt à coller).

Repris de `rea/ui/bilans.py`, sans Streamlit.
"""

from __future__ import annotations

from .... import analytes as cat
from .... import listes
from ....database import Base
from ....models import calculs, coherence
from ....models.dates import age_ans, format_date_fr
from ....services import analytes_locaux
from ....services import bilans as bilans_service
from ....services import microbiologie as micro_service
from ... import graphiques
from ...gabarits import nombre

#: Les champs du gaz du sang. La ventilation dépend du mode ; le sang, non.
VENTILATION = (("fio2", "FiO₂ (%)", "21 – 100"), ("pep", "PEP (cmH₂O)", "0 – 20"),
               ("fr", "FR (/min)", "12 – 25"), ("vt", "Vt (mL)", "6-8 mL/kg"),
               ("ai", "AI (cmH₂O)", "5 – 20"))
SANG = (("ph", "pH", "7,35 – 7,45"), ("pao2", "PaO₂ (mmHg)", "80 – 100"),
        ("paco2", "PaCO₂ (mmHg)", "35 – 45"), ("hco3", "HCO₃⁻ (mmol/L)", "22 – 26"),
        ("lactate", "Lactates (mmol/L)", "< 2"), ("sao2", "SaO₂ (%)", "≥ 94"),
        ("spo2", "SpO₂ (%)", "≥ 94"))
_RESUME_GAZ = (("ph", "pH"), ("pao2", "PaO₂"), ("paco2", "PaCO₂"), ("hco3", "HCO₃⁻"),
               ("lactate", "Lact."))


def plage(a) -> str:
    if a.borne_basse is not None and a.borne_haute is not None:
        return f"{nombre(a.borne_basse)} – {nombre(a.borne_haute)}"
    if a.borne_haute is not None:
        return f"< {nombre(a.borne_haute)}"
    if a.borne_basse is not None:
        return f"> {nombre(a.borne_basse)}"
    return ""


def resume_gaz(gaz: dict) -> str:
    morceaux = [f"{l} {nombre(gaz[c])}" for c, l in _RESUME_GAZ if gaz.get(c) is not None]
    return "Gaz du sang" + (f" — {' · '.join(morceaux)}" if morceaux else "")


def champs_ventilation(mode: str | None) -> list[tuple[str, str, str]]:
    parametres = listes.parametres_du_mode(mode)
    return [c for c in VENTILATION if c[0] in parametres]


def saisie(base: Base, sejour: dict, valeurs: dict, *, verifie: bool) -> dict:
    """Le formulaire de saisie. `valeurs` : ce qui a été tapé (texte) ;
    `verifie` : afficher les signalements et les valeurs calculées."""
    analytes_locaux.charger_dans_le_catalogue(base)
    courants, occasionnels = cat.groupes_de_saisie()
    mode = valeurs.get("mode") or None
    groupes = []
    lus: dict[str, float | None] = {}
    for groupe in (*courants, *occasionnels):
        champs = []
        for a in groupe.analytes:
            if a.calcule:
                continue
            texte = valeurs.get(f"a_{a.id}", "")
            signal = ""
            if verifie and texte:
                lu = _lire(texte)
                if lu is None:
                    signal = "valeur non numérique"
                else:
                    if groupe.code == "lipidique" and valeurs.get("unite_lipides") == "g/L":
                        lu = bilans_service.gl_vers_mmol(a.id, lu)
                    lus[a.id] = lu
                    if coherence.verifier_bilan({a.id: lu}):
                        signal = "⚠ hors bornes physiologiques"
                    elif a.hors_bornes(lu):
                        signal = ("↑ au-dessus" if a.hors_bornes(lu) == "haut" else "↓ en dessous") \
                                 + " de la plage usuelle"
            champs.append({"id": a.id, "libelle": f"{a.libelle} ({a.unite})" if a.unite else a.libelle,
                           "plage": plage(a), "valeur": texte, "signal": signal})
        groupes.append({"code": groupe.code, "titre": groupe.titre, "champs": champs,
                        "ouvert": any(c["valeur"] for c in champs)})
    gaz_lus = {c: _lire(valeurs.get(f"g_{c}", "")) for c, _l, _p in (*VENTILATION, *SANG)}
    derivees = []
    if verifie:
        derivees = [v for v in calculs.toutes_les_valeurs(
            resultats=lus, gaz=gaz_lus, poids_kg=sejour.get("poids_kg"),
            taille_cm=sejour.get("taille_cm"), age_ans=age_ans(sejour.get("date_naissance")),
            sexe=sejour.get("sexe")) if v.disponible]
    return {
        "modes": [(c, listes.libelle(listes.MODES_VENTILATOIRES, c))
                  for c in listes.codes(listes.MODES_VENTILATOIRES)],
        "mode": mode,
        "debit": "debit_o2" in listes.parametres_du_mode(mode),
        "ventilation": champs_ventilation(mode),
        "sang": SANG,
        "groupes": groupes,
        "derivees": [{"libelle": v.libelle, "valeur": nombre(v.valeur), "unite": v.unite,
                      "formule": v.formule} for v in derivees],
        "sans_poids": not sejour.get("poids_kg"),
        "locaux": analytes_locaux.tous(base),
    }


def _lire(texte: str | None) -> float | None:
    brut = (texte or "").strip().replace(" ", "").replace(",", ".")
    if not brut:
        return None
    try:
        return float(brut)
    except ValueError:
        return None


def microbiologie(base: Base, sejour: dict) -> dict:
    lignes = micro_service.du_sejour(base, sejour["id"])
    infections = micro_service.infections_du_sejour(base, sejour["id"])
    return {
        "attente": [{**l, "libelle": listes.libelle(listes.PRELEVEMENTS, l["type_prelevement"])}
                    for l in lignes if l["resultat"] == "en_cours"],
        "rendus": [
            f"{format_date_fr(l['date_prelevement'])} · "
            f"{listes.libelle(listes.PRELEVEMENTS, l['type_prelevement'])} — "
            f"{listes.libelle(listes.RESULTATS_MICROBIO, l['resultat'])}"
            + (f" : {l['germe']}" if l["germe"] else "")
            + (f" — {l['antibiogramme']}" if l.get("antibiogramme") else "")
            for l in lignes if l["resultat"] != "en_cours"],
        "infections": [
            f"{format_date_fr(i['date_diagnostic'])} · "
            f"{listes.libelle(listes.INFECTIONS_NOSOCOMIALES, i['type'])}"
            + (f" ({i['germe']})" if i["germe"] else "")
            + ("" if micro_service.acquise_en_reanimation(sejour, i)
               else " — présente à l'admission, non comptée comme acquise")
            for i in infections],
        "prelevements": [(c, listes.libelle(listes.PRELEVEMENTS, c))
                         for c in listes.codes(listes.PRELEVEMENTS)],
        "resultats": [(c, listes.libelle(listes.RESULTATS_MICROBIO, c))
                      for c in listes.codes(listes.RESULTATS_MICROBIO)],
        "types_infection": [(c, listes.libelle(listes.INFECTIONS_NOSOCOMIALES, c))
                            for c in listes.codes(listes.INFECTIONS_NOSOCOMIALES)],
        "antibiotiques": [(c, listes.libelle(listes.ANTIBIOTIQUES_ANTIBIOGRAMME, c))
                          for c in listes.codes(listes.ANTIBIOTIQUES_ANTIBIOGRAMME)],
        "categories": [("sensibles", "Sensible"), ("intermediaires", "Intermédiaire"),
                       ("resistants", "Résistant")],
    }


def suppression(base: Base, sejour_id: str, choisi: str | None) -> dict | None:
    """Le prélèvement choisi, ses valeurs à cocher."""
    analytes_locaux.charger_dans_le_catalogue(base)
    prelevements = bilans_service.prelevements_du_sejour(base, sejour_id)
    if not prelevements:
        return None
    par_heure = {p["date_heure"]: p for p in prelevements}
    choisi = choisi if choisi in par_heure else next(iter(par_heure))
    p = par_heure[choisi]
    valeurs = []
    for ligne in p["resultats"]:
        a = cat.analyte(ligne["analyte"])
        valeurs.append(("resultat", ligne["id"],
                        f"{a.libelle} {nombre(ligne['valeur_num'])} {a.unite or ''}".strip()))
    for ligne in p["gaz"]:
        valeurs.append(("gaz", ligne["id"], resume_gaz(ligne)))
    return {
        "choix": [(dh, f"{format_date_fr(dh)[:5]} à {dh[11:16]} — {len(q['resultats'])} valeur(s)"
                   + (" + gaz du sang" if q["gaz"] else "")) for dh, q in par_heure.items()],
        "choisi": choisi, "valeurs": valeurs,
    }


def cinetique(base: Base, sejour_id: str, panel: str | None) -> dict | None:
    analytes_locaux.charger_dans_le_catalogue(base)
    presents = bilans_service.analytes_renseignes(base, sejour_id)
    if not presents:
        return None
    panels = [(c, t, [a for a in ids if a in presents]) for c, t, ids in bilans_service.PANELS]
    panels = [p for p in panels if p[2]]
    ids = next((ids for c, _t, ids in panels if c == panel), presents)
    variations = []
    for v in bilans_service.dernieres_variations(base, sejour_id, ids):
        if v.valeur is None:
            continue
        a = cat.analyte(v.analyte)
        borne = (a.borne_haute if v.alerte == "haut" else a.borne_basse) if v.alerte else None
        variations.append({
            "libelle": f"{v.libelle} ({v.unite})" if v.unite else v.libelle,
            "valeur": nombre(v.valeur),
            "delta": ("+" if v.delta and v.delta > 0 else "") + nombre(v.delta)
            if v.delta not in (None, 0) else "",
            "alerte": v.alerte,
            # La couleur ne porte jamais seule le hors-norme : le mot le dit.
            "texte_alerte": (f"{'au-dessus' if v.alerte == 'haut' else 'en dessous'} de "
                             f"{nombre(borne)}") if v.alerte else "",
        })
    dates, matrice = bilans_service.tableau_par_date(base, sejour_id, ids)
    colonnes = dates[-8:]
    lignes = []
    for id_analyte in ids:
        if id_analyte not in matrice:
            continue
        a = cat.analyte(id_analyte)
        lignes.append((f"{a.libelle} ({a.unite})" if a.unite else a.libelle,
                       [nombre(matrice[id_analyte].get(d)) if matrice[id_analyte].get(d) is not None
                        else "" for d in colonnes]))
    courbes = []
    for id_analyte in ids:
        historique = bilans_service.historique_analyte(base, sejour_id, id_analyte)
        if len(historique) >= 2:
            a = cat.analyte(id_analyte)
            courbes.append((f"{a.libelle} ({a.unite})" if a.unite else a.libelle,
                            graphiques.courbe([(h["date_heure"][:16].replace("T", " "),
                                                h["valeur_num"]) for h in historique], hauteur=140)))
    return {
        "panels": [(c, t) for c, t, _ids in panels] + [("tout", "Tout")],
        "panel": panel if panel in {c for c, _t, _i in panels} else "tout",
        "variations": variations,
        "entetes": [format_date_fr(d[:10])[:5] + (f" {d[11:16]}" if len(d) >= 16 else "")
                    for d in colonnes],
        "lignes": lignes,
        "courbes": courbes,
    }
