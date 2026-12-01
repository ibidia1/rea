"""Les alertes de la surveillance horaire (règle d'interface D48).

Une valeur hors norme ne disparaît jamais seule. Elle ouvre une alerte, qui
reste affichée — sur le poste de l'infirmier, dans un bandeau sur les pages
du médecin — tant que personne n'a dit **ce qui a été fait** : une conduite
choisie dans une liste, à son nom et à son heure. « Médecin prévenu » ne la
ferme pas : il la signale, et le médecin la ferme.

Une alerte par (séjour, jour, heure, constante) : réenregistrer le même
relevé ne la duplique pas ; une valeur corrigée met à jour le message d'une
alerte encore ouverte, sans la fermer.
"""

from __future__ import annotations

from datetime import datetime

from .. import listes
from ..database import Base
from ..models import surveillance as dom
from ..models import vacations as dom_vacations

OUVERTE, SIGNALEE, TRAITEE = "ouverte", "signalee", "traitee"

#: Ce qui se lit dans la norme, dans l'ordre du verso de la feuille.
CLES_SURVEILLEES = ("temperature", "fc", "pas", "pad", "pam", "fr", "spo2", "glasgow", "dextro")
LIBELLES = {"temperature": "T°", "fc": "FC", "pas": "PA syst.", "pad": "PA diast.",
            "pam": "PAM", "fr": "FR", "spo2": "SpO₂", "glasgow": "Glasgow", "dextro": "Dextro"}


def _maintenant() -> str:
    return datetime.now().isoformat(timespec="minutes")


def conduites(qui: str) -> list[tuple[str, str, bool]]:
    """(code, libellé, ferme l'alerte) permis pour « infirmier » ou « medecin »."""
    return [(c, l, bool(ferme)) for c, l, pour, ferme in listes.CONDUITES_ALERTE
            if pour in (qui, "tous")]


def _valeur_precedente(base: Base, sejour_id: str, cle: str, avant) -> float | None:
    meilleur = None
    for l in base.requete(
        "SELECT date_jour, heure, valeur_num FROM constante_horaire WHERE sejour_id = ? "
        "AND cle = ? AND supprime = 0 AND valeur_num IS NOT NULL",
        (sejour_id, cle),
    ):
        instant = dom_vacations.instant_du_releve(l["date_jour"], l["heure"])
        if instant < avant and (meilleur is None or instant > meilleur[0]):
            meilleur = (instant, l["valeur_num"])
    return meilleur[1] if meilleur else None


def constats(base: Base, sejour_id: str, date_jour: str, heure: int) -> dict[str, tuple[float, str]]:
    """Ce qui sort de la norme dans le relevé de cette heure : clé ->
    (valeur, message)."""
    releve = {
        l["cle"]: l["valeur_num"]
        for l in base.requete(
            "SELECT cle, valeur_num FROM constante_horaire WHERE sejour_id = ? AND date_jour = ? "
            "AND heure = ? AND supprime = 0 AND valeur_num IS NOT NULL",
            (sejour_id, date_jour, heure),
        )
    }
    releve["pam"] = dom.pam(releve.get("pas"), releve.get("pad"))
    trouves: dict[str, tuple[float, str]] = {}
    for cle in CLES_SURVEILLEES:
        valeur = releve.get(cle)
        if valeur is None:
            continue
        if cle == "glasgow":
            avant = dom_vacations.instant_du_releve(date_jour, heure)
            precedente = _valeur_precedente(base, sejour_id, "glasgow", avant)
            if dom.chute_glasgow(valeur, precedente):
                trouves[cle] = (valeur, f"Glasgow {dom.nombre(valeur)} — baisse de "
                                        f"{dom.nombre(precedente - valeur)} points "
                                        f"(précédent {dom.nombre(precedente)})")
            continue
        sens, texte = dom.interpreter(cle, valeur)
        if sens:
            n = dom.norme(cle)
            trouves[cle] = (valeur, f"{LIBELLES[cle]} {dom.nombre(valeur)} {n.unite} — {texte}")
    return trouves


def examiner_releve(base: Base, sejour_id: str, date_jour: str, heure: int, *,
                    utilisateur_id: str | None = None) -> list[str]:
    """Ouvre (ou met à jour) les alertes du relevé de cette heure. Rend les
    messages des alertes ouvertes par ce relevé.

    Une valeur revenue dans la norme ne ferme pas l'alerte de cette heure :
    elle reste à acquitter, avec la conduite « erreur de mesure » si c'en
    était une."""
    messages = []
    for cle, (valeur, message) in constats(base, sejour_id, date_jour, heure).items():
        with base.transaction():
            existante = base.une_ligne(
                "SELECT * FROM alerte_surveillance WHERE sejour_id = ? AND date_jour = ? "
                "AND heure = ? AND cle = ? AND supprime = 0",
                (sejour_id, date_jour, heure, cle),
            )
            if existante is None:
                base.inserer("alerte_surveillance", {
                    "sejour_id": sejour_id, "date_jour": date_jour, "heure": heure, "cle": cle,
                    "valeur": valeur, "message": message, "statut": OUVERTE,
                }, utilisateur_id=utilisateur_id)
                messages.append(message)
            elif existante["statut"] != TRAITEE and existante["valeur"] != valeur:
                base.mettre_a_jour("alerte_surveillance", existante["id"],
                                   {"valeur": valeur, "message": message},
                                   utilisateur_id=utilisateur_id)
                messages.append(message)
    return messages


def _enrichir(lignes: list[dict]) -> list[dict]:
    for a in lignes:
        a["instant"] = dom_vacations.instant_du_releve(a["date_jour"], a["heure"])
        a["quand"] = f"{a['instant']:%H:%M} · {a['instant']:%d/%m}"
    return lignes


def ouvertes(base: Base, sejour_id: str | None = None) -> list[dict]:
    """Les alertes pas encore traitées (ouvertes ou signalées), la plus
    ancienne d'abord, avec le patient."""
    sql = ("SELECT a.*, s.lit_admission, p.nom_affichage, u.nom AS saisie_par, "
           "       us.nom AS signalee_par_nom "
           "FROM alerte_surveillance a JOIN sejour s ON s.id = a.sejour_id "
           "JOIN patient p ON p.id = s.patient_id "
           "LEFT JOIN utilisateur u ON u.id = a.cree_par "
           "LEFT JOIN utilisateur us ON us.id = a.signalee_par "
           "WHERE a.statut != ? AND a.supprime = 0 AND s.supprime = 0 AND s.date_sortie IS NULL ")
    parametres: tuple = (TRAITEE,)
    if sejour_id:
        sql += "AND a.sejour_id = ? "
        parametres += (sejour_id,)
    lignes = _enrichir(base.requete(sql, parametres))
    return sorted(lignes, key=lambda a: a["instant"])


def regrouper(alertes: list[dict]) -> list[dict]:
    """Les alertes par relevé : un patient qui se dégrade à 20 h, c'est un
    évènement, pas sept. Une conduite se note pour le relevé entier ; chaque
    valeur garde sa ligne (et sa trace)."""
    ordre = {cle: i for i, cle in enumerate(CLES_SURVEILLEES)}
    groupes: dict[tuple, dict] = {}
    for a in alertes:
        g = groupes.setdefault((a["sejour_id"], a["date_jour"], a["heure"]), {
            "sejour_id": a["sejour_id"], "date_jour": a["date_jour"], "heure": a["heure"],
            "quand": a["quand"], "instant": a["instant"], "lit_admission": a.get("lit_admission"),
            "nom_affichage": a.get("nom_affichage"), "saisie_par": a.get("saisie_par"),
            "alertes": []})
        g["alertes"].append(a)
    for g in groupes.values():
        g["alertes"].sort(key=lambda a: ordre.get(a["cle"], 99))
        statuts = {a["statut"] for a in g["alertes"]}
        g["statut"] = OUVERTE if OUVERTE in statuts else SIGNALEE if SIGNALEE in statuts else TRAITEE
        g["premiere"] = next((a for a in g["alertes"] if a["statut"] != TRAITEE), g["alertes"][0])
    return sorted(groupes.values(), key=lambda g: g["instant"])


def nombre_ouvertes(base: Base) -> int:
    """Le nombre de **relevés** hors norme à traiter."""
    return len(regrouper(ouvertes(base)))


def du_sejour(base: Base, sejour_id: str, date_jour: str) -> list[dict]:
    """Toutes les alertes d'un jour, traitées comprises, avec qui a fait quoi."""
    return _enrichir(base.requete(
        "SELECT a.*, u.nom AS saisie_par, ut.nom AS traitee_par_nom, us.nom AS signalee_par_nom "
        "FROM alerte_surveillance a LEFT JOIN utilisateur u ON u.id = a.cree_par "
        "LEFT JOIN utilisateur ut ON ut.id = a.traitee_par "
        "LEFT JOIN utilisateur us ON us.id = a.signalee_par "
        "WHERE a.sejour_id = ? AND a.date_jour = ? AND a.supprime = 0 ORDER BY a.heure",
        (sejour_id, date_jour)))


def alerte(base: Base, alerte_id: str) -> dict | None:
    return base.une_ligne(
        "SELECT * FROM alerte_surveillance WHERE id = ? AND supprime = 0", (alerte_id,))


def noter_conduite(base: Base, alerte_id: str, conduite_code: str, precision: str = "", *,
                   qui: str, utilisateur_id: str | None = None,
                   tout_le_releve: bool = False) -> str:
    """Enregistre la conduite tenue. Rend le nouveau statut.

    `qui` : « infirmier » ou « medecin » — la conduite doit lui être permise.
    « Autre » exige une précision : une alerte fermée sur « autre » sans un
    mot ne dirait rien à celui qui relit la nuit."""
    permises = {c: ferme for c, _l, ferme in conduites(qui)}
    if conduite_code not in permises:
        raise ValueError("Cette conduite n'est pas permise ici.")
    precision = (precision or "").strip()
    if conduite_code == "autre" and not precision:
        raise ValueError("Préciser la conduite tenue.")
    existante = alerte(base, alerte_id)
    if existante is None or existante["statut"] == TRAITEE:
        raise ValueError("Cette alerte a déjà été traitée.")
    texte = listes.libelle(listes.CONDUITES_ALERTE, conduite_code)
    if precision:
        texte += f" — {precision}"
    if permises[conduite_code]:
        champs = {"statut": TRAITEE, "conduite_code": conduite_code, "conduite_texte": texte,
                  "traitee_le": _maintenant(), "traitee_par": utilisateur_id}
    else:
        champs = {"statut": SIGNALEE, "signalee_le": _maintenant(),
                  "signalee_par": utilisateur_id, "conduite_texte": texte}
    cibles = [existante]
    if tout_le_releve:
        cibles = base.requete(
            "SELECT * FROM alerte_surveillance WHERE sejour_id = ? AND date_jour = ? AND heure = ? "
            "AND statut != ? AND supprime = 0",
            (existante["sejour_id"], existante["date_jour"], existante["heure"], TRAITEE))
    with base.transaction():
        for cible in cibles:
            base.mettre_a_jour("alerte_surveillance", cible["id"], champs,
                               utilisateur_id=utilisateur_id)
    return champs["statut"]
