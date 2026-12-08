"""Logique de la pancarte (SPEC §5) — horaires, compteurs de jours, bilan
hydrique. Cette fonction calcule des dates, des horaires et des volumes ;
elle ne calcule jamais une dose (SPEC §3.1)."""

from __future__ import annotations

from dataclasses import dataclass, field
from functools import lru_cache
from datetime import date, datetime, timedelta

from .. import config
from .dates import jour_traitement, parse_date

# --------------------------------------------------------------------------
# Horaires (SPEC §5.3)
# --------------------------------------------------------------------------


def horaires_pour_rythme(rythme: str | None, override: str | None = None) -> tuple[int, ...]:
    """Horaires en heures entières (0-24). `override` est la liste modifiée
    par le prescripteur pour cette ligne précise, ex. "8,14,20,2"."""
    if override:
        return tuple(int(h.strip()) for h in override.split(",") if h.strip() != "")
    if rythme is None:
        return ()
    return _horaires_du_referentiel().get(rythme, ())


@lru_cache(maxsize=1)
def _horaires_du_referentiel() -> dict[str, tuple[int, ...]]:
    """Les horaires proposés par rythme, lus dans `referentiels/rythmes.json`.

    Ils vivaient dans `config.py`, c'est-à-dire dans le code. L'heure d'une
    prise est une habitude de service — 8 h parce que c'est l'heure de la
    visite — pas une règle de programme : elle appartient aux référentiels,
    que le service peut revoir sans reprogrammer (règle R2).
    """
    from .. import referentiels

    table: dict[str, tuple[int, ...]] = {}
    for entree in referentiels.charger("rythmes"):
        heures = entree[2] if len(entree) > 2 else []
        table[entree[0]] = tuple(int(h) for h in heures)
    return table


def horaires_affiches(rythme: str | None, override: str | None = None) -> str:
    """Les heures de prise, telles qu'elles se lisent derrière un produit.

    Au-delà de six prises, la liste est repliée : « toutes les 2h dès 8h »
    plutôt que douze horaires collés au nom du médicament. Écrite en entier,
    une prise horaire donnait quatre-vingts caractères de chiffres sur la
    ligne, et le nom du produit se perdait dedans (rythmes rapprochés,
    10 septembre 2026). Ce sont les cases horaires de la feuille qui portent
    l'heure exacte de chaque prise ; cette parenthèse n'est qu'un rappel.
    """
    heures = horaires_pour_rythme(rythme, override)
    if not heures:
        return ""
    if len(heures) > 6:
        pas = _pas_regulier(heures)
        if pas == 1:
            return "toutes les heures"
        if pas:
            return f"toutes les {pas}h dès {heures[0]}h"
    return "-".join(f"{h}h" if h < 24 else "24h" for h in heures)


def _pas_regulier(heures: tuple[int, ...]) -> int | None:
    """L'intervalle entre deux prises, s'il est le même partout.

    Compté modulo 24 : les prises partent de 8 h et passent minuit (… 23 h,
    2 h, 5 h), l'écart de 23 h à 2 h vaut 3 h, pas −21."""
    ecarts = {(b - a) % 24 for a, b in zip(heures, heures[1:])}
    return ecarts.pop() if len(ecarts) == 1 else None


def _sans_accent(texte: str) -> str:
    import unicodedata

    return "".join(
        c for c in unicodedata.normalize("NFD", texte.lower())
        if unicodedata.category(c) != "Mn"
    )


def horaires_par_defaut(produit: str | None, rythme: str | None) -> tuple[int, ...]:
    """L'heure de prise proposée à la saisie d'une ligne.

    C'est l'horaire du rythme (une prise → 8 h), sauf pour les produits qui se
    donnent traditionnellement à une autre heure : l'enoxaparine préventive
    est du soir, et la prescrire à 8 h obligeait à corriger l'horaire à chaque
    ligne (demande du service, 8 septembre). Les exceptions sont déclarées
    dans `referentiels/horaires_par_produit.json`, pas ici.
    """
    from .. import referentiels

    nom = _sans_accent(produit or "")
    if nom:
        for regle in referentiels.charger("horaires_par_produit"):
            rythmes = regle.get("rythmes")
            if rythmes and rythme not in rythmes:
                continue
            if any(_sans_accent(f) in nom for f in regle.get("fragments", ())):
                return tuple(regle["horaires"])
    return horaires_pour_rythme(rythme)


def analyser_horaires(texte: str | None) -> str | None:
    """Lit des heures tapées à la main — « 20 », « 8h 20h », « 8, 14, 20 ».

    Renvoie la forme normalisée « 8,14,20 » que stocke `horaires_override`, ou
    None si rien d'exploitable n'a été tapé : une saisie illisible ne doit pas
    effacer silencieusement l'horaire du rythme.
    """
    if not texte or not texte.strip():
        return None
    heures = []
    for morceau in texte.replace("h", " ").replace(";", " ").replace(",", " ").split():
        try:
            heure = int(morceau)
        except ValueError:
            continue
        if 0 <= heure <= 24:
            heures.append(heure)
    return ",".join(str(h) for h in heures) or None


# --------------------------------------------------------------------------
# Vitesses réglées dans la journée (P.S.E. et perfusions)
# --------------------------------------------------------------------------

def heures_de_la_journee() -> tuple[int, ...]:
    """Les 24 heures dans l'ordre de la feuille : 8 h d'abord, 7 h en dernier.

    La colonne « 0 » en tête n'a jamais rien voulu dire pour personne : la
    relève du matin ouvre la feuille, et la grille imprimée suit cet ordre.
    """
    debut = config.HEURE_DEBUT_JOURNEE
    return tuple(range(debut, 24)) + tuple(range(0, debut))


def heures_repetees(debut: int, toutes_les: int | None) -> tuple[int, ...]:
    """« À 23 h, puis toutes les 6 h » → (23, 5) : de l'heure donnée jusqu'à
    la fin de la journée de la feuille (avant 8 h le lendemain). Sans
    intervalle, l'heure seule. Un intervalle qui ne divise rien de sensé
    (0, négatif) est ignoré."""
    ordre = heures_de_la_journee()
    if debut not in ordre:
        return ()
    if not toutes_les or toutes_les <= 0:
        return (debut,)
    return tuple(ordre[i] for i in range(ordre.index(debut), len(ordre), toutes_les))


def horodatage_dans_journee(date_jour: str | date, heure: int) -> str:
    """L'horodatage d'une heure de la journée du service (8 h → 8 h).

    Une heure d'avant l'ouverture appartient au petit matin du lendemain :
    c'est la nuit de *cette* feuille-là, pas celle de la précédente.
    """
    from .dates import lendemain

    jour = parse_date(date_jour)
    if heure < config.HEURE_DEBUT_JOURNEE:
        jour = lendemain(jour)
    return f"{jour.isoformat()}T{heure % 24:02d}:00"


def fenetre_journee(date_jour: str | date) -> tuple[str, str]:
    """La journée du service : de 8 h à 8 h le lendemain.

    C'est la fenêtre que couvre la grille horaire imprimée (8 h → 7 h). Un
    réglage noté à 2 h du matin appartient donc à la journée ouverte la veille,
    pas à celle qui commencera six heures plus tard — c'est ce que dit la
    feuille, et c'est ainsi que la garde la remplit.
    """
    jour = parse_date(date_jour)
    heure = config.HEURE_DEBUT_JOURNEE
    from .dates import lendemain

    return (f"{jour.isoformat()}T{heure:02d}:00",
            f"{lendemain(jour).isoformat()}T{heure:02d}:00")


def volume_perfuse(
    vitesse_initiale: float | None,
    reglages: list[dict],
    date_jour: str | date,
) -> float:
    """Le volume réellement passé dans la journée de service, en mL.

    L'ancien calcul faisait « vitesse de départ × 24 ». Une noradrénaline
    montée à 30 cc/h pendant la nuit puis redescendue à 8 le matin comptait
    donc pour sa valeur d'ouverture toute la journée — et le bilan hydrique,
    qui décide d'une déplétion ou d'un remplissage, était faux des deux côtés.
    L'erreur se voit sur une seringue : 25 cc/h passés à 10 à midi, c'est 600
    mL comptés au lieu de 340.

    On intègre donc réglage par réglage : chaque segment vaut sa vitesse
    multipliée par sa durée réelle, à la minute. Les réglages antérieurs à la
    journée ne comptent pas pour eux-mêmes, ils fixent la vitesse d'ouverture
    — même règle que la grille horaire imprimée, et c'est voulu : le bilan et
    la feuille doivent raconter la même journée.

    Reste une imprécision, qu'il vaut mieux nommer que masquer : une ligne
    porte une date de début, pas une heure. Le premier jour d'une seringue
    posée à 14 h est donc compté depuis 8 h. Y remédier demande une heure de
    pose sur la ligne — question ouverte, pas une invention à faire ici.
    """
    debut, fin = fenetre_journee(date_jour)
    en_vigueur = vitesse_initiale
    changements: list[tuple[str, float]] = []
    for reglage in sorted(reglages, key=lambda r: r.get("date_heure") or ""):
        horodatage = reglage.get("date_heure") or ""
        if horodatage < debut:
            en_vigueur = reglage["vitesse"]
        elif horodatage < fin:
            changements.append((horodatage, reglage["vitesse"]))

    volume = 0.0
    courant, vitesse = debut, en_vigueur
    for horodatage, suivante in changements + [(fin, None)]:
        heures = _heures_entre(courant, horodatage)
        if vitesse and heures > 0:
            volume += float(vitesse) * heures
        if horodatage > courant:
            courant = horodatage
        vitesse = suivante
    return volume


def _heures_entre(debut: str, fin: str) -> float:
    """La durée en heures entre deux horodatages « AAAA-MM-JJTHH:MM ».

    Un horodatage illisible rend 0 plutôt que de lever : un réglage mal saisi
    ne doit pas empêcher le reste du bilan de s'afficher.
    """
    try:
        ecart = datetime.fromisoformat(fin) - datetime.fromisoformat(debut)
    except ValueError:
        return 0.0
    return ecart.total_seconds() / 3600


def jour_de_service(instant: datetime | None = None) -> date:
    """La journée de service ouverte à cet instant.

    La journée court de 8 h à 8 h. À 6 h du matin le 9, on est donc encore
    dans la feuille ouverte le 8 — c'est ce que dit la feuille papier, et
    c'est ainsi que la garde la remplit.
    """
    instant = instant or datetime.now()
    jour = instant.date()
    if instant.hour < config.HEURE_DEBUT_JOURNEE:
        jour = jour - timedelta(days=1)
    return jour


def dernier_jour_clos(instant: datetime | None = None) -> date:
    """La dernière journée de service dont les 24 h sont écoulées.

    C'est celle qu'on documente à la visite du matin : à 9 h le 9 septembre,
    la journée qui vient de se terminer à 8 h est celle **du 8**. La journée
    du 9 vient de commencer et ne se remplira que demain.
    """
    return jour_de_service(instant) - timedelta(days=1)


def journee_close(date_jour: str | date, instant: datetime | None = None) -> bool:
    """Les 24 h de cette journée de service sont-elles écoulées ?

    Ce qui en dépend : un bilan hydrique des 24 h ne se calcule pas sur une
    journée en cours. Diurèse, drains, pertes insensibles se relèvent sur 24 h
    révolues ; les entrées, elles, se calculeraient sur la fenêtre entière
    d'une journée qui n'a que deux heures. On obtiendrait un bilan qui n'est
    ni celui d'aujourd'hui ni celui d'hier — c'est-à-dire un chiffre faux dans
    la case qui décide d'une déplétion ou d'un remplissage.
    """
    return parse_date(date_jour) <= dernier_jour_clos(instant)


def heures_ecoulees(date_jour: str | date, instant: datetime | None = None) -> float:
    """Combien d'heures de cette journée de service sont passées (0 à 24)."""
    instant = instant or datetime.now()
    debut, _fin = fenetre_journee(date_jour)
    ecart = (instant - datetime.fromisoformat(debut)).total_seconds() / 3600
    return max(0.0, min(24.0, ecart))


def vitesses_par_heure(
    vitesse_initiale: float | None, reglages: list[dict], date_jour: str | date
) -> dict[int, float]:
    """La vitesse à écrire dans chaque case horaire d'une journée.

    Une seringue ne se règle pas une fois pour toutes : elle part à 25 cc/h et
    on la descend à 15 à 16 h. Jusqu'ici la feuille n'imprimait que la vitesse
    de départ, dans la colonne dose — la suite se réécrivait à la main tous les
    jours (demande du service, 8 septembre).

    Ce qui est rendu : la vitesse en vigueur à l'ouverture de la journée, puis
    chaque changement à son heure. Un réglage antérieur à la journée ne
    s'imprime pas, il fixe seulement la vitesse d'ouverture.
    """
    ouverture = config.HEURE_DEBUT_JOURNEE
    debut, fin = fenetre_journee(date_jour)
    en_vigueur = vitesse_initiale
    par_heure: dict[int, float] = {}
    for reglage in sorted(reglages, key=lambda r: r.get("date_heure") or ""):
        horodatage = reglage.get("date_heure") or ""
        if horodatage < debut:
            en_vigueur = reglage["vitesse"]
        elif horodatage < fin:
            try:
                par_heure[int(horodatage[11:13]) % 24] = reglage["vitesse"]
            except ValueError:
                continue
    # La vitesse d'ouverture ne s'écrit que si rien ne la remplace déjà à cette
    # heure-là : un réglage noté à 8 h pile prime sur elle.
    if en_vigueur is not None and ouverture not in par_heure:
        par_heure[ouverture] = en_vigueur
    return par_heure


# --------------------------------------------------------------------------
# Jour de l'admission — la feuille ne commence pas à 8 h
# --------------------------------------------------------------------------

def admission_sur_la_journee(
    date_jour: str | date, date_admission: str | date | None,
    heure_admission: str | None,
) -> tuple[int, int] | None:
    """(heure, minute) de l'admission si elle tombe dans CETTE journée de
    service (8 h → 8 h), sinon None.

    Un patient admis à 18 h n'a rien reçu à 8 h : la feuille de son premier
    jour ne peut pas lui prescrire de prise à 8 h (demande du service,
    27 septembre). Une admission à 3 h du matin appartient à la journée ouverte
    la veille à 8 h — c'est sur la feuille de la veille qu'elle se marque.
    Sans heure saisie (dossiers anciens), rien : on ne devine pas une heure.
    """
    if not heure_admission or date_admission is None:
        return None
    try:
        heure, minute = (int(x) for x in str(heure_admission).split(":")[:2])
    except ValueError:
        return None
    if not (0 <= heure < 24 and 0 <= minute < 60):
        return None
    jour_adm = parse_date(date_admission)
    if jour_adm is None:
        return None
    if heure < config.HEURE_DEBUT_JOURNEE:
        jour_adm -= timedelta(days=1)
    return (heure, minute) if jour_adm == parse_date(date_jour) else None


def _a_heure_fixe(ligne: dict) -> bool:
    """Une prise à une heure donnée — ni ce qui coule, ni le « si besoin »."""
    return (ligne.get("statut", "active") == "active"
            and ligne.get("voie") not in ("PSE", "ENTREES")
            and ligne.get("rythme") not in ("continu", "conditionnel"))


#: Ce que le médecin décide d'une prise tombée avant l'arrivée (option D).
PREMIERE_DONNER, PREMIERE_DEJA_RECUE, PREMIERE_PROCHAIN = "donner_a", "deja_recue", "prochain_horaire"


def texte_premiere_prise(decision: dict | None) -> str:
    """« 1re dose à 18 h », « reçue à 16 h avant l'arrivée », « 1re prise au
    prochain horaire » — ou « 1re prise à décider » tant que rien n'est dit."""
    if decision is None:
        return "1re prise à décider"
    if decision["choix"] == PREMIERE_DONNER:
        return f"1re dose à {decision['heure']:02d} h"
    if decision["choix"] == PREMIERE_DEJA_RECUE:
        return (f"reçue à {decision['heure']:02d} h avant l'arrivée"
                + (f" ({decision['precision']})" if decision.get("precision") else ""))
    return "1re prise au prochain horaire"


def prises_avant_arrivee(ligne: dict, avant: frozenset[int]) -> tuple[int, ...]:
    """Les heures de prise de cette ligne qui tombent avant l'arrivée du
    patient — celles que la feuille du premier jour ne porte pas."""
    if not avant or not _a_heure_fixe(ligne):
        return ()
    return tuple(h % 24 for h in horaires_pour_rythme(ligne.get("rythme"),
                                                      ligne.get("horaires_override"))
                 if h % 24 in avant)


def prochaine_prise(ligne: dict, avant: frozenset[int]) -> int | None:
    """La première heure de prise après l'arrivée, dans la journée ; None
    s'il n'y en a plus (une prise par jour à 8 h, patient arrivé à 18 h)."""
    heures = {h % 24 for h in horaires_pour_rythme(ligne.get("rythme"),
                                                   ligne.get("horaires_override"))}
    return next((h for h in heures_de_la_journee() if h in heures and h not in avant), None)


def heures_avant_admission(admission: tuple[int, int] | None) -> frozenset[int]:
    """Les heures de la grille qui précèdent l'arrivée du patient.

    L'heure même de l'admission reste ouverte : un patient arrivé à 18 h 20
    peut recevoir sa prise de 18 h dès son installation.
    """
    if admission is None:
        return frozenset()
    ordre = heures_de_la_journee()
    return frozenset(ordre[:ordre.index(admission[0])])


def vitesses_depuis_admission(
    par_heure: dict[int, float], admission: tuple[int, int] | None
) -> dict[int, float]:
    """Les vitesses d'une journée d'admission : rien avant l'arrivée, et la
    vitesse en vigueur écrite à l'heure d'arrivée plutôt qu'à 8 h."""
    if admission is None or not par_heure:
        return par_heure
    ordre = heures_de_la_journee()
    rang_adm = ordre.index(admission[0])
    en_vigueur = None
    resultat: dict[int, float] = {}
    for rang, heure in enumerate(ordre):
        if heure not in par_heure:
            continue
        if rang <= rang_adm:
            en_vigueur = par_heure[heure]
        else:
            resultat[heure] = par_heure[heure]
    if en_vigueur is not None:
        resultat[admission[0]] = en_vigueur
    return resultat


# --------------------------------------------------------------------------
# Nombre de prises par jour — utile au bilan hydrique (SPEC §5.6)
# --------------------------------------------------------------------------

NB_PRISES_PAR_RYTHME: dict[str, float] = {
    "x1/j": 1,
    "x2/j": 2,
    "x3/j": 3,
    "x4/j": 4,
    "x6/j": 6,
    "1j/2": 0.5,
    "continu": 0,
    "conditionnel": 0,
}


def nb_prises_par_jour(rythme: str | None) -> float:
    if rythme is None:
        return 0
    return NB_PRISES_PAR_RYTHME.get(rythme, 0)


# --------------------------------------------------------------------------
# Additifs d'une perfusion (SPEC §5.2)
# --------------------------------------------------------------------------

def texte_additifs(choix) -> str | None:
    """« + (1 NaCl + 2 KCl) » à partir des additifs cochés et de leur nombre.

    `choix` : suite de (libellé, nombre). La quantité est un nombre d'ampoules
    ou de flacons — jamais des millimoles : c'est l'unité dans laquelle
    l'infirmière prépare, et convertir ici ferait écrire une chose et préparer
    l'autre.

    La forme est celle demandée par le service (8 septembre) : les additifs
    entre parenthèses derrière un seul « + », pour qu'un flacon chargé se lise
    d'un coup d'œil au lieu de s'étaler sur la largeur de la ligne.
    """
    morceaux = [
        f"{_nombre(nombre)} {libelle}".strip()
        for libelle, nombre in choix
        if libelle and nombre
    ]
    if not morceaux:
        return None
    return "+ (" + " + ".join(morceaux) + ")"


def analyser_additifs(texte: str | None) -> list[tuple[str, float]]:
    """Relit « + (1 NaCl + 2 KCl) » pour repeupler le formulaire.

    Sans ce chemin de retour, modifier une perfusion obligerait à retaper ses
    additifs de mémoire — et un additif oublié à la ressaisie disparaît de la
    prescription sans que personne ne l'ait décidé.

    Ce qui ne se relit pas est rendu tel quel, avec une quantité de 1 : les
    lignes écrites à la main avant que la liste n'existe restent lisibles
    plutôt que d'être effacées par un analyseur trop strict.
    """
    if not texte or not texte.strip():
        return []
    contenu = texte.strip().lstrip("+").strip()
    if contenu.startswith("(") and contenu.endswith(")"):
        contenu = contenu[1:-1]
    resultat = []
    for morceau in contenu.split("+"):
        morceau = morceau.strip()
        if not morceau:
            continue
        tete, _, reste = morceau.partition(" ")
        try:
            resultat.append((reste.strip(), float(tete.replace(",", "."))))
        except ValueError:
            resultat.append((morceau, 1.0))
    return resultat


# --------------------------------------------------------------------------
# Deux niveaux : l'épisode et ses versions de posologie (SPEC §5.1)
# --------------------------------------------------------------------------

#: Ce qu'une version de posologie décide, et que l'épisode ne décide pas.
CHAMPS_POSOLOGIE = (
    "dose", "unite", "rythme", "horaires_override", "condition_texte",
    "dilution", "nb_ampoules", "vitesse", "volume_dilution", "volume_24h",
    "additifs",
)


def posologie_en_vigueur(posologies: list[dict], a_la_date: str | date) -> dict | None:
    """La posologie qui s'applique ce jour-là : la dernière commencée avant ou
    ce jour même.

    Une version vaut jusqu'à ce que la suivante commence — il n'y a pas de date
    de fin à tenir à jour, donc pas de trou ni de recouvrement possible entre
    deux versions. Deux versions commencées le même jour (une dose corrigée
    dans la foulée) se départagent par l'ordre d'écriture : la dernière écrite
    est celle qui vaut.

    Rien avant la première : une posologie ne s'applique pas rétroactivement à
    des jours où elle n'était pas prescrite. Relire la pancarte de J2 doit
    montrer ce qui a été donné à J2, pas ce qu'on donne aujourd'hui.
    """
    reference = parse_date(a_la_date)
    applicables = [
        p for p in posologies
        if not p.get("supprime") and parse_date(p["date_debut"]) <= reference
    ]
    if not applicables:
        return None
    return max(
        applicables,
        key=lambda p: (parse_date(p["date_debut"]), p.get("cree_le") or ""),
    )


def appliquer_posologie(ligne: dict, posologie: dict | None) -> dict:
    """L'épisode vu avec la posologie d'un jour donné.

    Le reste du logiciel lit une « ligne » qui porte à la fois l'identité du
    traitement et sa dose ; c'est ici que les deux niveaux se recomposent, une
    fois, au lieu que chaque écran refasse la jointure à sa façon.

    Sans posologie pour ce jour-là — cas d'une base ancienne, avant que les
    versions n'existent — la ligne est rendue telle quelle : sa posologie
    d'introduction reste la seule qu'on connaisse, et l'inventer serait pire.
    """
    if posologie is None:
        return dict(ligne)
    fusion = dict(ligne)
    for champ in CHAMPS_POSOLOGIE:
        fusion[champ] = posologie.get(champ)
    fusion["posologie_id"] = posologie["id"]
    fusion["posologie_depuis"] = posologie["date_debut"]
    fusion["posologie_motif"] = posologie.get("motif_changement")
    return fusion


def posologie_differente(posologie: dict, champs: dict) -> bool:
    """Y a-t-il vraiment un changement ? Réenregistrer une ligne sans rien
    toucher ne doit pas créer une version : l'historique deviendrait illisible
    et « J4 : dose inchangée » n'apprend rien à personne."""
    return any(
        _comparable(posologie.get(c)) != _comparable(champs.get(c))
        for c in CHAMPS_POSOLOGIE
    )


def _comparable(valeur):
    """1 et 1.0 sont la même dose ; "" et None sont la même absence."""
    if valeur is None or valeur == "":
        return None
    if isinstance(valeur, (int, float)):
        return float(valeur)
    return valeur


# --------------------------------------------------------------------------
# Ligne active à une date, compteur de jours (SPEC §5.1, §5.4)
# --------------------------------------------------------------------------

def ligne_active_le(ligne: dict, a_la_date: str | date) -> bool:
    """Une ligne (active ou pas encore arrêtée) est-elle en vigueur ce
    jour-là ? Une ligne dupliquée n'existe jamais (décision v1.3) : on
    calcule la présence par intersection avec sa période."""
    if ligne.get("statut") == "arretee" and ligne.get("date_arret"):
        if parse_date(a_la_date) > parse_date(ligne["date_arret"]):
            return False
    debut = parse_date(ligne["date_debut"])
    reference = parse_date(a_la_date)
    if reference < debut:
        return False
    date_arret = parse_date(ligne.get("date_arret"))
    if date_arret is not None and reference > date_arret:
        return False
    return True


@dataclass
class EtiquetteJour:
    """Ce qu'on affiche devant une ligne de prescription un jour donné."""

    jour: int
    duree_prevue: int | None
    introduction: bool
    dernier_jour: bool
    echue: bool  # au-delà de la durée prévue — jamais supprimée, signalée

    @property
    def texte(self) -> str:
        if self.introduction:
            return "Introduction de"
        if self.duree_prevue:
            return f"J{self.jour}/{self.duree_prevue}"
        return f"J{self.jour}"


def etiquette_jour(ligne: dict, a_la_date: str | date) -> EtiquetteJour:
    """SPEC §5.4 :
    - jour d'introduction  → « Introduction de … »
    - jour suivant, sans durée prévue → « J2 … »
    - avec durée prévue → « J{n}/{durée} … », y compris le dernier jour
    """
    jour = jour_traitement(ligne["date_debut"], a_la_date)
    duree = ligne.get("duree_prevue_jours")
    return EtiquetteJour(
        jour=jour,
        duree_prevue=duree,
        introduction=(jour <= 1),
        dernier_jour=bool(duree) and jour == duree,
        echue=bool(duree) and jour > duree,
    )


@dataclass
class CureTerminee:
    """Une cure menée à son terme — « 10 J Imipénème » (demande du service,
    29 septembre)."""

    produit: str
    jours: int
    debut: str
    fin: str


def est_une_cure(ligne: dict, fragments_antibiotiques) -> bool:
    """Un antibiotique, ou tout traitement prescrit pour une durée prévue.

    C'est ce qui se compte en jours et dont la durée totale se relit après
    coup — « combien de jours d'imipénème a-t-il eus ? ». Un paracétamol
    arrêté n'est pas une cure : le noter encombrerait la case pour rien.
    """
    if ligne.get("duree_prevue_jours"):
        return True
    produit = _sans_accent(ligne.get("produit") or "")
    return any(_sans_accent(f) in produit for f in fragments_antibiotiques)


def cures_terminees(episodes: list[dict], date_jour: str | date,
                    fragments_antibiotiques) -> list[CureTerminee]:
    """Les cures arrêtées avant ce jour, de la plus ancienne à la plus récente.

    Le dernier jour d'une cure, la ligne est encore sur la grille avec son
    compteur ; elle passe ici à partir du lendemain. La durée compte les jours
    où la ligne était en vigueur, date de début et date d'arrêt comprises —
    le même compte que le compteur « J » de la feuille.
    """
    jour = parse_date(date_jour)
    cures = []
    for ligne in episodes:
        arret = parse_date(ligne.get("date_arret"))
        if (ligne.get("statut") != "arretee" or arret is None or arret >= jour
                or not est_une_cure(ligne, fragments_antibiotiques)):
            continue
        cures.append(CureTerminee(
            produit=ligne.get("produit") or "",
            jours=jour_traitement(ligne["date_debut"], arret),
            debut=ligne["date_debut"],
            fin=ligne["date_arret"],
        ))
    return sorted(cures, key=lambda c: (c.fin, c.debut))


def dose_affichee(posologie: dict) -> str:
    """« 1g x3/j », « 25 cc/h » — la posologie seule, sans le compteur ni le
    produit. Sert à comparer deux versions d'un même traitement, là où répéter
    le nom du produit à chaque ligne n'apprendrait rien.
    """
    morceaux = []
    if posologie.get("dose") is not None:
        morceaux.append(f"{_nombre(posologie['dose'])}{posologie.get('unite') or ''}")
    if posologie.get("dilution"):
        morceaux.append(str(posologie["dilution"]))
    if posologie.get("vitesse") is not None:
        morceaux.append(f"{_nombre(posologie['vitesse'])} cc/h")
    if posologie.get("volume_24h") is not None:
        morceaux.append(f"{_nombre(posologie['volume_24h'])} mL/24 h")
    if posologie.get("rythme") and posologie["rythme"] != "continu":
        morceaux.append(str(posologie["rythme"]))
    return " ".join(morceaux)


def parties_ligne(ligne: dict, a_la_date: str | date) -> tuple[EtiquetteJour, str, str]:
    """Les trois colonnes d'une ligne de pancarte : le compteur, ce qu'on
    donne, et combien.

    `libelle_ligne` en donne la version en une phrase, pour les endroits qui
    n'ont qu'une colonne — l'observation générée, l'export. Les écrans, eux,
    alignent : l'œil descend la colonne des doses pour vérifier une posologie,
    et une phrase d'un seul tenant l'oblige à relire chaque ligne en entier.

    Découpé ici et non à l'écran : reconstituer les colonnes en retranchant la
    dose de la phrase déjà composée marche jusqu'au jour où un horaire se
    glisse derrière elle — et alors la dose s'affiche deux fois.
    """
    etiquette = etiquette_jour(ligne, a_la_date)
    morceaux = [str(ligne.get("produit") or "")]
    voie = ligne.get("voie")
    if ligne.get("additifs"):
        morceaux.append(str(ligne["additifs"]))
    if ligne.get("nb_ampoules"):
        mot = "cp" if voie == "PO" else "amp"
        morceaux.append(f"({_nombre(ligne['nb_ampoules'])} {mot})")
    rythme = ligne.get("rythme")
    if rythme == "conditionnel" and ligne.get("condition_texte"):
        morceaux.append(f"si {ligne['condition_texte']}")
    elif rythme and rythme != "continu":
        horaires = horaires_affiches(rythme, ligne.get("horaires_override"))
        if horaires:
            morceaux.append(f"({horaires})")
    return etiquette, " ".join(m for m in morceaux if m), dose_affichee(ligne)


def libelle_court(ligne: dict) -> str:
    """« Tienam 1 g x3/j » — le produit et sa posologie, sans les horaires.

    Deux endroits en ont besoin, pour la même raison : les horaires y sont
    déjà dits ailleurs, et les répéter allonge chaque ligne d'un tiers pour
    rien. Sur l'écran de l'infirmier, les prises sont **groupées par heure** —
    « Enoxaparine (20h) » sous le titre « 20 h » est une redite. Dans les
    nouveautés du surveillant, l'heure de prise ne sert pas : ce qui compte
    est ce qui a été prescrit.
    """
    morceaux = [str(ligne.get("produit") or "")]
    if ligne.get("additifs"):
        morceaux.append(str(ligne["additifs"]))
    if ligne.get("nb_ampoules"):
        mot = "cp" if ligne.get("voie") == "PO" else "amp"
        morceaux.append(f"({_nombre(ligne['nb_ampoules'])} {mot})")
    if ligne.get("rythme") == "conditionnel" and ligne.get("condition_texte"):
        morceaux.append(f"si {ligne['condition_texte']}")
    return " ".join(m for m in morceaux if m)


def libelle_ligne(ligne: dict, a_la_date: str | date,
                  avec_horaires: bool = True) -> str:
    """Texte complet d'une ligne tel qu'affiché sur la pancarte, ex.
    « J2 Targocid 400mg x2/j (8h-20h) » ou « Introduction de Targocid… ».
    Le corps de la description suit la voie (SPEC §5.2) : un PSE ne montre
    jamais de rythme, un PO ne montre jamais de vitesse.

    `avec_horaires=False` retire les heures de prise derrière le rythme :
    l'observation d'évolution qu'on colle au dossier n'a pas besoin de
    « (8h-20h) » derrière chaque produit — c'est la pancarte qui porte les
    heures, pas le texte (demande du service, 12 septembre)."""
    etiquette = etiquette_jour(ligne, a_la_date)
    morceaux = [etiquette.texte, ligne["produit"]]
    voie = ligne.get("voie")

    if voie == "PSE":
        if ligne.get("dilution"):
            morceaux.append(str(ligne["dilution"]))
        if ligne.get("vitesse") is not None:
            morceaux.append(f"— vitesse {_nombre(ligne['vitesse'])}")
    elif voie == "ENTREES":
        if ligne.get("vitesse") is not None:
            morceaux.append(f"v{_nombre(ligne['vitesse'])}")
        if ligne.get("volume_24h") is not None:
            morceaux.append(f"{_nombre(ligne['volume_24h'])} mL/24 h")
        if ligne.get("additifs"):
            morceaux.append(str(ligne["additifs"]))
    elif voie in ("SOINS", "KINE"):
        if ligne.get("rythme"):
            morceaux.append(ligne["rythme"])
    else:
        if ligne.get("dose") is not None:
            morceaux.append(f"{_nombre(ligne['dose'])}{ligne.get('unite') or ''}")
        if ligne.get("rythme") and ligne["rythme"] not in ("continu", "conditionnel"):
            horaires = horaires_affiches(ligne["rythme"], ligne.get("horaires_override"))
            suffixe = f" ({horaires})" if horaires and avec_horaires else ""
            morceaux.append(f"{ligne['rythme']}{suffixe}")
        elif ligne.get("rythme") == "conditionnel" and ligne.get("condition_texte"):
            morceaux.append(f"si {ligne['condition_texte']}")
        elif ligne.get("rythme") == "continu" and ligne.get("vitesse") is not None:
            morceaux.append(f"— vitesse {_nombre(ligne['vitesse'])}")

    if ligne.get("nb_ampoules"):
        morceaux.append(f"({_nombre(ligne['nb_ampoules'])} amp)")
    texte = " ".join(str(m) for m in morceaux if m)
    if etiquette.dernier_jour:
        texte += "  ← dernier jour"
    return texte


def _nombre_fr(valeur) -> str:
    """Comme `_nombre`, mais avec la virgule décimale française — pour les
    phrases lues à l'écran, pas pour les libellés de pancarte."""
    return _nombre(valeur).replace(".", ",")


def _nombre(valeur) -> str:
    if valeur is None:
        return ""
    if float(valeur) == int(valeur):
        return str(int(valeur))
    return str(valeur).rstrip("0").rstrip(".")


# --------------------------------------------------------------------------
# Bilan hydrique — entrées sur 24 h (SPEC §5.6)
# --------------------------------------------------------------------------

@dataclass
class BilanEntrees:
    total_ml: float = 0.0
    detail: list[tuple[str, float]] = field(default_factory=list)
    #: Les lignes d'entrées prescrites dont on ne sait pas ce qu'elles
    #: apportent : ni vitesse, ni volume sur 24 h. Le total les ignore
    #: forcément — il ne peut pas inventer — mais il ne doit pas passer pour
    #: complet, parce qu'une perfusion qu'on oublie de chiffrer ressemble
    #: alors à une perfusion qui ne coule pas.
    sans_debit: list[str] = field(default_factory=list)

    def ajouter(self, libelle: str, volume_ml: float) -> None:
        if volume_ml:
            self.total_ml += volume_ml
            self.detail.append((libelle, volume_ml))

    def signaler_sans_debit(self, libelle: str) -> None:
        self.sans_debit.append(libelle)

    @property
    def complet(self) -> bool:
        return not self.sans_debit


# `kw_only` pour que les champs se lisent dans l'ordre du bilan — entrées,
# diurèse, jetés, drains — et non dans l'ordre où Python tolère les valeurs
# par défaut. Sans lui, ajouter une composante facultative l'exilerait en fin
# de classe, loin des trois autres avec lesquelles elle s'additionne.
@dataclass(frozen=True, kw_only=True)
class BilanHydrique:
    """Le bilan des 24 h : ce qui est entré, ce qui est sorti, ce qui reste.

    Chaque composante est gardée à part plutôt que fondue dans un seul chiffre :
    un bilan positif de 800 mL ne se lit pas pareil selon qu'il vient d'une
    diurèse effondrée ou d'un litre de remplissage, et c'est le détail qu'on
    relit à la visite.

    Ce qui manque manque : le net n'est calculé que si la diurèse et le poids
    sont là (règle 3 de `calculs.py` — un calcul n'invente jamais une valeur
    par défaut). Une case vide dit « non mesuré », jamais « zéro ».
    """

    entrees_ml: float
    detail_entrees: list[tuple[str, float]]
    diurese_ml: float | None
    drains_ml: float
    detail_drains: list[tuple[str, float]]
    poids_kg: float | None
    temperature_c: float | None
    pertes_base_ml: float | None
    majoration_fievre_ml: float | None
    formule_insensibles: str
    #: Les 24 h de la journée sont-elles écoulées ? Sans quoi il n'y a pas de
    #: bilan des 24 h : diurèse, drains et pertes insensibles se relèvent sur
    #: une journée révolue, et les entrées se compteraient sur une fenêtre
    #: pleine alors que la journée n'a que deux heures.
    journee_close: bool = True
    heures_ecoulees: float | None = None

    @property
    def pertes_insensibles_ml(self) -> float | None:
        if self.pertes_base_ml is None:
            return None
        return self.pertes_base_ml + (self.majoration_fievre_ml or 0)

    @property
    def sorties_ml(self) -> float | None:
        """Le **total des pertes** : diurèse, drains et pertes insensibles.

        Il s'affiche désormais tel quel (demande du service, 9 septembre).
        Auparavant on ne montrait que les trois composantes et le net : pour
        savoir combien un patient avait perdu — la question qu'on se pose
        devant un redon qui donne — il fallait en additionner trois de tête,
        au lit du malade.
        """
        if self.diurese_ml is None or self.pertes_insensibles_ml is None:
            return None
        # Ce que le sac a recueilli est **déjà** la diurèse : le compter une
        # seconde fois sous un autre nom — « jetés » — doublait l'urine du
        # patient dans le total des pertes. Jeter un sac est un geste de
        # comptage, pas une perte de plus (correction du 10 septembre).
        return self.diurese_ml + self.drains_ml + self.pertes_insensibles_ml

    @property
    def texte_drains(self) -> str:
        """« thoracique 320 + redon 180 = 500 mL » — le détail avant le total.

        Deux redons qui donnent 90 et 410 ne se lisent pas comme deux qui
        donnent 250 chacun, et c'est le genre de chiffre qui fait rappeler le
        chirurgien.
        """
        if not self.detail_drains:
            return ""
        if len(self.detail_drains) == 1:
            libelle, volume = self.detail_drains[0]
            return f"{libelle} {volume:.0f} mL"
        morceaux = " + ".join(
            f"{libelle} {volume:.0f}" for libelle, volume in self.detail_drains
        )
        return f"{morceaux} = {self.drains_ml:.0f} mL"

    @property
    def net_ml(self) -> float | None:
        if not self.journee_close:
            return None
        sorties = self.sorties_ml
        return None if sorties is None else self.entrees_ml - sorties

    @property
    def motif_indisponible(self) -> str | None:
        """Pourquoi il n'y a pas de bilan — en une phrase, pas une case vide.

        L'ordre compte : une journée en cours n'a pas de bilan *incomplet*,
        elle n'en a pas du tout. Réclamer la diurèse des 24 h d'une journée
        qui vient de commencer serait absurde.
        """
        if not self.journee_close:
            reste = 24 - (self.heures_ecoulees or 0)
            return (
                "Journée en cours : le bilan des 24 h se calcule quand elles "
                f"sont écoulées, dans {reste:.0f} h. C'est la journée de la "
                "veille qu'on documente à la visite."
            )
        if self.manquants:
            return "Il manque " + " et ".join(self.manquants) + "."
        return None

    @property
    def manquants(self) -> list[str]:
        """Ce qu'il faudrait saisir pour que le bilan se calcule."""
        absents = []
        if self.diurese_ml is None:
            absents.append("la diurèse des 24 h")
        if self.poids_kg is None:
            absents.append("le poids (pertes insensibles)")
        return absents


def pertes_insensibles_24h(
    poids_kg: float | None,
    temperature_c: float | None,
    reglages: dict | None = None,
) -> tuple[float | None, float | None, str]:
    """(pertes de base, majoration fièvre, formule) sur 24 h.

    Convention du service (8 septembre 2026), tenue dans
    `referentiels/bilan_hydrique.json` pour qu'un senior puisse la revoir sans
    reprogrammer : 0,5 mL/kg/h à 37 °C, majorées de 2 mL/kg/24 h par degré
    au-dessus — ou d'un forfait par degré, selon le mode choisi.

    Sans poids, rien n'est calculé : une perte insensible sans poids n'existe
    pas, et un chiffre inventé dans un bilan hydrique est pire que pas de
    chiffre du tout.

    `reglages` sert à essayer une autre convention sans toucher au fichier —
    c'est ce que fait le test du mode forfait.
    """
    if reglages is None:
        from .. import referentiels

        reglages = referentiels.charger("bilan_hydrique")
    par_kg_h = reglages["pertes_insensibles_ml_kg_h"]
    reference = reglages["temperature_reference_c"]
    # Une phrase lue par un médecin français : virgule décimale.
    formule = f"{_nombre_fr(par_kg_h)} mL/kg/h × 24 h à {_nombre_fr(reference)} °C"

    if not poids_kg:
        return None, None, formule
    base = par_kg_h * poids_kg * 24

    if temperature_c is None or temperature_c <= reference:
        return base, 0.0, formule

    degres = temperature_c - reference
    if reglages["majoration_fievre_mode"] == "forfait":
        forfait = reglages["majoration_fievre_forfait_ml_par_degre"]
        majoration = forfait * degres
        formule += f", + {_nombre_fr(forfait)} mL par degré au-dessus"
    else:
        par_kg = reglages["majoration_fievre_ml_kg_24h_par_degre"]
        majoration = par_kg * poids_kg * degres
        formule += f", + {_nombre_fr(par_kg)} mL/kg/24 h par degré au-dessus"
    return base, majoration, formule


def bilan_hydrique(
    lignes_actives: list[dict],
    *,
    diurese_ml: float | None,
    drains: list[tuple[str, float]] | None = None,
    poids_kg: float | None,
    temperature_c: float | None,
    reglages_par_ligne: dict[str, list[dict]] | None = None,
    date_jour: str | date | None = None,
    instant: datetime | None = None,
) -> BilanHydrique:
    """Le bilan des 24 h, tel que le service l'a défini (8 septembre 2026) :

        entrées − (diurèse + drains + pertes insensibles)

    Les entrées viennent du prescrit — c'est déjà ce que calcule
    `volume_entrees_24h`. Les sorties se saisissent dans le plan
    hémodynamique de l'évolution : elles sont relevées au lit du malade, le
    logiciel n'a aucun moyen de les deviner.
    """
    entrees = volume_entrees_24h(
        lignes_actives, reglages_par_ligne=reglages_par_ligne, date_jour=date_jour
    )
    drains = list(drains or [])
    base, majoration, formule = pertes_insensibles_24h(poids_kg, temperature_c)
    close = journee_close(date_jour, instant) if date_jour else True
    return BilanHydrique(
        journee_close=close,
        heures_ecoulees=(
            None if date_jour is None else heures_ecoulees(date_jour, instant)
        ),
        entrees_ml=entrees.total_ml,
        detail_entrees=entrees.detail,
        diurese_ml=diurese_ml,
        drains_ml=sum(v for _l, v in drains),
        detail_drains=drains,
        poids_kg=poids_kg,
        temperature_c=temperature_c,
        pertes_base_ml=base,
        majoration_fievre_ml=majoration,
        formule_insensibles=formule,
    )


def volume_entrees_24h(
    lignes_actives: list[dict],
    *,
    reglages_par_ligne: dict[str, list[dict]] | None = None,
    date_jour: str | date | None = None,
) -> BilanEntrees:
    """SPEC §5.6 :
        Σ (perfusions : volume réellement passé sur la journée)
      + Σ (PSE : volume réellement passé sur la journée)
      + Σ (médicaments IV : volume de dilution × nombre de prises)
      + nutrition entérale (volume/j)
      + nutrition parentérale (volume/j)
    Les sorties restent manuscrites — ce bilan ne porte que les entrées.

    Ce qui coule en continu se compte **réglage par réglage** dès qu'on donne
    `reglages_par_ligne` et `date_jour` : c'est `volume_perfuse` qui intègre,
    et le résultat colle à ce que la grille horaire imprime. Sans cet
    historique — un appelant qui ne l'a pas sous la main, un test du domaine —
    on retombe sur « vitesse de départ × 24 », qui est une estimation et non
    une mesure. Les deux écrans qui affichent le bilan, eux, le fournissent.
    """
    bilan = BilanEntrees()

    def continu(ligne: dict) -> float:
        vitesse = ligne.get("vitesse")
        if reglages_par_ligne is None or date_jour is None:
            return float(vitesse) * 24 if vitesse else 0.0
        return volume_perfuse(
            vitesse, reglages_par_ligne.get(ligne.get("id"), []), date_jour
        )

    for ligne in lignes_actives:
        voie = ligne.get("voie")
        if voie == "PSE":
            bilan.ajouter(f"{ligne['produit']} (PSE)", continu(ligne))
        elif voie == "ENTREES":
            # Une entrée se chiffre de deux façons, et l'une n'est pas plus
            # vraie que l'autre : un volume sur 24 h (« 1500 mL de Kabiven »)
            # ou une vitesse (« Kabiven à 80 cc/h »), qui est ce qu'on règle
            # sur la pompe. On lisait le volume pour la nutrition et la
            # vitesse pour les perfusions : une nutrition parentérale réglée
            # en cc/h ne comptait donc nulle part, et le bilan affichait 0 mL
            # devant une poche qui coulait (corrigé le 10 septembre).
            volume = ligne.get("volume_24h")
            if volume:
                bilan.ajouter(ligne["produit"], float(volume))
            elif ligne.get("vitesse"):
                bilan.ajouter(ligne["produit"], continu(ligne))
            else:
                # Ni l'un ni l'autre : on ne devine pas, et on ne se tait pas
                # non plus. Le bilan dira qu'il est incomplet.
                bilan.signaler_sans_debit(str(ligne.get("produit") or "?"))
        elif voie == "IV":
            volume_dilution = ligne.get("volume_dilution")
            prises = nb_prises_par_jour(ligne.get("rythme"))
            if volume_dilution and prises:
                bilan.ajouter(ligne["produit"], float(volume_dilution) * prises)
    return bilan
