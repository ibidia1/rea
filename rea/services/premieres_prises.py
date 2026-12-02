"""Les prises tombées avant l'arrivée du patient, décidées ligne par ligne
(option D, validée par le service le 2 décembre 2026).

Le jour de l'admission, la feuille ne prescrit rien avant l'arrivée : une
prise de 8 h n'est pas à donner à un patient arrivé à 18 h. Mais la laisser
disparaître sans rien dire retardait un antibiotique de six heures ; ajouter
d'office une prise à l'arrivée risquait une double dose, quand l'antibiotique
a déjà été fait aux urgences ou l'anticoagulant le matin dans le service
d'origine. Seul le médecin sait ce qui a été donné avant.

D'où : chaque ligne concernée est **signalée**, et le médecin choisit —
donner une première dose à une heure qu'il fixe, noter qu'elle a déjà été
reçue (à quelle heure), ou attendre le prochain horaire. Rien n'est choisi
d'avance ; tant qu'une ligne n'a pas de réponse, la feuille et le poste
infirmier portent « 1re prise à décider ».
"""

from __future__ import annotations

from ..database import Base
from ..models import prescription as dom
from . import prescriptions as prescriptions_service

DONNER, DEJA_RECUE, PROCHAIN = dom.PREMIERE_DONNER, dom.PREMIERE_DEJA_RECUE, dom.PREMIERE_PROCHAIN
CHOIX = {
    DONNER: "Donner une première dose",
    DEJA_RECUE: "Déjà reçue avant l'arrivée",
    PROCHAIN: "Attendre le prochain horaire",
}


def arrivee(sejour: dict, date_jour: str) -> tuple[int, int] | None:
    return dom.admission_sur_la_journee(date_jour, sejour.get("date_admission"),
                                        sejour.get("heure_admission"))


def decisions(base: Base, sejour_id: str, date_jour: str) -> dict[str, dict]:
    """ligne_id -> la décision prise pour ce jour-là."""
    return {
        d["ligne_id"]: d
        for d in base.requete(
            "SELECT p.*, u.nom AS auteur FROM premiere_prise p "
            "LEFT JOIN utilisateur u ON u.id = COALESCE(p.modifie_par, p.cree_par) "
            "WHERE p.sejour_id = ? AND p.date_jour = ? AND p.supprime = 0",
            (sejour_id, date_jour),
        )
    }


texte = dom.texte_premiere_prise


def lignes_concernees(base: Base, sejour: dict, date_jour: str) -> list[dict]:
    """Les lignes actives ce jour-là dont au moins une prise tombe avant
    l'arrivée — rien les autres jours, ni sans heure d'admission saisie."""
    adm = arrivee(sejour, date_jour)
    if adm is None:
        return []
    avant = dom.heures_avant_admission(adm)
    deja = decisions(base, sejour["id"], date_jour)
    rendu = []
    for ligne in prescriptions_service.lignes_actives_le(base, sejour["id"], date_jour):
        tombees = dom.prises_avant_arrivee(ligne, avant)
        if not tombees:
            continue
        rendu.append({"ligne": ligne, "tombees": tombees, "arrivee": adm,
                      "prochaine": dom.prochaine_prise(ligne, avant),
                      "decision": deja.get(ligne["id"]), "texte": texte(deja.get(ligne["id"]))})
    return rendu


def decider(base: Base, sejour: dict, ligne_id: str, date_jour: str, choix: str,
            heure: int | None = None, precision: str = "", *,
            utilisateur_id: str | None = None) -> None:
    """Enregistre (ou remplace) la décision pour une ligne.

    `donner_a` : l'heure de la première dose, à l'arrivée ou après, et qui
    n'est pas déjà une heure de prise. `deja_recue` : l'heure où elle a été
    reçue, avant l'arrivée ou à l'arrivée. `prochain_horaire` : sans heure."""
    # Lire (la ligne concernée, la décision déjà prise) puis écrire : une
    # seule transaction, sinon deux clics croisés écriraient deux décisions.
    with base.transaction():
        concernee = next((c for c in lignes_concernees(base, sejour, date_jour)
                          if c["ligne"]["id"] == ligne_id), None)
        if concernee is None:
            raise ValueError("Cette ligne n'a pas de prise tombée avant l'arrivée ce jour-là.")
        if choix not in CHOIX:
            raise ValueError("Choisir ce qui est fait de la première prise.")
        ordre = list(dom.heures_de_la_journee())
        rang_arrivee = ordre.index(concernee["arrivee"][0])
        horaires = {h % 24 for h in dom.horaires_pour_rythme(
            concernee["ligne"].get("rythme"), concernee["ligne"].get("horaires_override"))}
        if choix == PROCHAIN:
            heure = None
        elif heure is None or heure not in ordre:
            raise ValueError("Indiquer l'heure.")
        elif choix == DONNER:
            if ordre.index(heure) < rang_arrivee:
                raise ValueError("La première dose ne peut pas être donnée avant l'arrivée.")
            if heure in horaires:
                raise ValueError(f"{heure:02d} h est déjà une heure de prise de cette ligne.")
        elif ordre.index(heure) > rang_arrivee:
            raise ValueError("« Déjà reçue » : une heure avant l'arrivée, ou à l'arrivée.")
        valeurs = {"choix": choix, "heure": heure, "precision": (precision or "").strip() or None}
        existante = base.une_ligne(
            "SELECT id FROM premiere_prise WHERE ligne_id = ? AND date_jour = ? AND supprime = 0",
            (ligne_id, date_jour))
        if existante:
            base.mettre_a_jour("premiere_prise", existante["id"], valeurs,
                               utilisateur_id=utilisateur_id)
        else:
            base.inserer("premiere_prise", {"sejour_id": sejour["id"], "ligne_id": ligne_id,
                                            "date_jour": date_jour, **valeurs},
                         utilisateur_id=utilisateur_id)


def prises_ajoutees(base: Base, sejour_id: str, date_jour: str) -> dict[str, int]:
    """ligne_id -> l'heure de la première dose ajoutée ce jour-là."""
    return {l: d["heure"] for l, d in decisions(base, sejour_id, date_jour).items()
            if d["choix"] == DONNER and d["heure"] is not None}


def a_decider(base: Base, sejour: dict, date_jour: str) -> list[dict]:
    return [c for c in lignes_concernees(base, sejour, date_jour) if c["decision"] is None]
