"""Cohortes, indicateurs de service et tableau descriptif (blocs 16 à 18).

Trois choses que ce module refuse de faire, parce qu'elles produisent des
chiffres faux à l'air juste :

* **Compter un dénominateur qu'on n'a pas.** Un taux d'infection pour 1000
  jours de dispositif n'existe pas si les dates de pose et de retrait ne sont
  pas saisies : la fonction rend alors le dénominateur nul et le taux `None`,
  jamais zéro.
* **Confondre « non renseigné » et « non ».** Une proportion est toujours
  rendue avec le nombre de dossiers réellement renseignés, qui devient son
  dénominateur — c'est ce que demande STROBE.
* **Comparer des périodes sans le dire.** Chaque résultat porte le nombre de
  séjours et la période sur lesquels il est calculé.
"""

from __future__ import annotations

import statistics
from dataclasses import dataclass
from datetime import date, timedelta

from .. import referentiels
from ..database import Base
from ..models import devenir as dom_devenir
from ..models import dispositifs as dom_dispositifs
from ..models import inference
from ..models.dates import age_ans, parse_date
from . import dispositifs as dispositifs_service
from . import microbiologie as micro_service
from . import prescriptions as prescriptions_service
from . import scores as scores_service


# --------------------------------------------------------------------------
# Constructeur de cohorte (bloc 17)
# --------------------------------------------------------------------------

@dataclass
class Filtres:
    date_debut: str | None = None
    date_fin: str | None = None
    traumatique: bool | None = None
    age_min: int | None = None
    age_max: int | None = None
    provenances: tuple[str, ...] = ()
    modes_sortie: tuple[str, ...] = ()
    motifs: tuple[str, ...] = ()
    dispositifs: tuple[str, ...] = ()
    decedes: bool | None = None
    sejours_clos_seulement: bool = False

    def resume(self) -> str:
        morceaux = []
        if self.date_debut or self.date_fin:
            morceaux.append(f"admissions du {self.date_debut or '…'} au {self.date_fin or '…'}")
        if self.traumatique is not None:
            morceaux.append("traumatiques" if self.traumatique else "non traumatiques")
        if self.age_min is not None or self.age_max is not None:
            morceaux.append(f"âge {self.age_min or 0}–{self.age_max or 120} ans")
        if self.provenances:
            morceaux.append("provenance : " + ", ".join(self.provenances))
        if self.motifs:
            morceaux.append("motif : " + ", ".join(self.motifs))
        if self.dispositifs:
            morceaux.append("ayant eu : " + ", ".join(self.dispositifs))
        if self.decedes is not None:
            morceaux.append("décédés" if self.decedes else "survivants")
        if self.sejours_clos_seulement:
            morceaux.append("séjours clos")
        return " · ".join(morceaux) or "tous les séjours"


def cohorte(base: Base, filtres: Filtres | None = None) -> list[dict]:
    """Les séjours retenus, avec leur patient. Les filtres sont combinés par ET."""
    filtres = filtres or Filtres()
    sejours = base.requete(
        "SELECT s.*, p.date_naissance, p.sexe, p.identifiant_etude, p.matricule, "
        "       p.nom_affichage "
        "FROM sejour s JOIN patient p ON p.id = s.patient_id "
        "WHERE s.supprime = 0 ORDER BY s.date_admission"
    )
    retenus = []
    for s in sejours:
        admission = (s["date_admission"] or "")[:10]
        if filtres.date_debut and admission < filtres.date_debut:
            continue
        if filtres.date_fin and admission > filtres.date_fin:
            continue
        if filtres.sejours_clos_seulement and not s.get("date_sortie"):
            continue
        if filtres.traumatique is not None and bool(s.get("traumatique")) != filtres.traumatique:
            continue
        age = age_ans(s.get("date_naissance"), admission)
        if filtres.age_min is not None and (age is None or age < filtres.age_min):
            continue
        if filtres.age_max is not None and (age is None or age > filtres.age_max):
            continue
        if filtres.provenances and s.get("provenance_type") not in filtres.provenances:
            continue
        if filtres.modes_sortie and s.get("mode_sortie") not in filtres.modes_sortie:
            continue
        if filtres.motifs:
            codes = {
                m["code"] for m in base.requete(
                    "SELECT code FROM sejour_motif WHERE sejour_id = ? AND supprime = 0",
                    (s["id"],),
                )
            }
            if not codes & set(filtres.motifs):
                continue
        if filtres.dispositifs:
            types = {
                d["type"] for d in dispositifs_service.du_sejour(base, s["id"])
            }
            if not types & set(filtres.dispositifs):
                continue
        if filtres.decedes is not None and _est_decede(s) != filtres.decedes:
            continue
        retenus.append(s)
    return retenus


def _est_decede(sejour: dict) -> bool:
    """Décédé **en réanimation**. Le statut à J28 n'entre pas ici : un patient
    sorti vivant puis décédé à J20 dans le service d'aval n'est pas un décès
    de réanimation — le compter ferait monter la mortalité du service, le
    rapport O/A et la carte de contrôle d'autant de décès qui ne sont pas les
    siens (correction du 27 septembre). La mortalité à J28 a sa propre
    variable (`devenir.statut_j28`)."""
    return dom_devenir.deces_en_reanimation(sejour)


def _ventile(base: Base, sejour: dict) -> bool:
    return any(d["type"] in dom_dispositifs.TYPES_VENTILATION
               for d in dispositifs_service.du_sejour(base, sejour["id"]))


def _jours_vm(base: Base, sejour: dict) -> int:
    """Jours de ventilation, bornés à la sortie du séjour."""
    return dispositifs_service.duree_ventilation_jours(
        base, sejour["id"], fin_sejour=sejour.get("date_sortie"))


def duree_sejour_jours(sejour: dict, a_la_date: str | None = None) -> int | None:
    debut = parse_date(sejour.get("date_admission"))
    fin = parse_date(sejour.get("date_sortie")) or parse_date(a_la_date) or date.today()
    return (fin - debut).days + 1 if debut else None


def journees_hospitalisation(base: Base, sejours: list[dict]) -> int:
    return sum(duree_sejour_jours(s) or 0 for s in sejours)


# --------------------------------------------------------------------------
# Tableau descriptif — Table 1 de STROBE (bloc 18)
# --------------------------------------------------------------------------

@dataclass
class LigneTableau:
    libelle: str
    valeur: str
    renseignes: int
    total: int
    note: str = ""

    @property
    def manquants(self) -> int:
        return self.total - self.renseignes


def _mediane_iqr(valeurs: list[float]) -> str:
    """Médiane [Q1 – Q3], à la française (« 12,5 » et non « 12.5 »).

    Les quartiles par `statistics.quantiles` (méthode « exclusive », celle de
    SPSS), comme dans les Croisements : le tableau descriptif prenait les
    médianes des deux moitiés, et un même IQR différait d'un écran à l'autre.
    """
    if not valeurs:
        return "—"
    valeurs = sorted(valeurs)
    mediane = statistics.median(valeurs)
    if len(valeurs) >= 4:
        q1, _q2, q3 = statistics.quantiles(valeurs, n=4)
        return f"{_fr(mediane)} [{_fr(q1)} – {_fr(q3)}]"
    return _fr(mediane)


def _fr(nombre: float) -> str:
    return f"{round(nombre, 1):g}".replace(".", ",")


def _proportion(nb: int, renseignes: int) -> str:
    if renseignes == 0:
        return "—"
    return f"{nb} ({nb / renseignes * 100:.0f} %)"


def table_1(base: Base, sejours: list[dict]) -> list[LigneTableau]:
    """Le tableau descriptif attendu en tête de tout article observationnel.

    Chaque ligne porte le nombre de dossiers renseignés : STROBE demande de
    déclarer les données manquantes, pas de les diluer dans un pourcentage
    calculé sur l'effectif total.
    """
    total = len(sejours)
    lignes: list[LigneTableau] = []
    if total == 0:
        return lignes

    ages = [
        a for a in (age_ans(s.get("date_naissance"), s["date_admission"]) for s in sejours)
        if a is not None
    ]
    lignes.append(LigneTableau("Âge (ans), médiane [IQR]", _mediane_iqr(ages), len(ages), total))

    sexes = [s.get("sexe") for s in sejours if s.get("sexe") not in (None, "non_renseigne")]
    hommes = sum(1 for s in sexes if s == "M")
    lignes.append(LigneTableau("Sexe masculin", _proportion(hommes, len(sexes)), len(sexes), total))

    poids = [s["poids_kg"] for s in sejours if s.get("poids_kg")]
    lignes.append(LigneTableau("Poids (kg), médiane [IQR]", _mediane_iqr(poids), len(poids), total))

    trauma_connus = [s for s in sejours if s.get("traumatique") is not None]
    trauma = sum(1 for s in trauma_connus if s["traumatique"])
    lignes.append(
        LigneTableau("Admission traumatique", _proportion(trauma, len(trauma_connus)),
                     len(trauma_connus), total)
    )

    provenances = referentiels.charger("provenances")
    connues = [s for s in sejours if s.get("provenance_type")]
    for code, libelle in provenances:
        nb = sum(1 for s in connues if s["provenance_type"] == code)
        if nb:
            lignes.append(
                LigneTableau(f"  Provenance : {libelle}", _proportion(nb, len(connues)),
                             len(connues), total)
            )

    igs = [scores_service.igs2(base, s["id"]) for s in sejours]
    complets = [score.total for score in igs if score.complet]
    lignes.append(
        LigneTableau("IGS II, médiane [IQR]", _mediane_iqr(complets), len(complets), total,
                     "calculé sur les seuls scores complets ; barème non encore validé")
    )

    durees = [d for d in (duree_sejour_jours(s) for s in sejours) if d is not None]
    lignes.append(
        LigneTableau("Durée de séjour (jours), médiane [IQR]", _mediane_iqr(durees),
                     len(durees), total,
                     "séjours en cours inclus, comptés jusqu'à aujourd'hui")
    )

    # « Ventilé » = au moins une sonde ou une canule, et non « au moins un
    # jour » : un opéré intubé à 2 h et extubé à 16 h a été ventilé, pour
    # zéro minuit passé sous respirateur.
    jours_vm = [_jours_vm(base, s) for s in sejours if _ventile(base, s)]
    lignes.append(
        LigneTableau("Ventilation mécanique", _proportion(len(jours_vm), total), total, total)
    )
    lignes.append(
        LigneTableau("  Durée de ventilation (jours), médiane [IQR]", _mediane_iqr(jours_vm),
                     len(jours_vm), total)
    )

    clos = [s for s in sejours if s.get("date_sortie")]
    deces = sum(1 for s in clos if _est_decede(s))
    lignes.append(
        LigneTableau("Décès en réanimation", _proportion(deces, len(clos)), len(clos), total,
                     "sur les seuls séjours clos")
    )
    return lignes


# --------------------------------------------------------------------------
# Taux d'infections liées aux dispositifs (bloc 16)
# --------------------------------------------------------------------------

@dataclass
class Taux:
    libelle: str
    numerateur: int
    denominateur: int
    unite: str = "pour 1000 jours-dispositif"
    note: str = ""

    @property
    def valeur(self) -> float | None:
        """None, jamais zéro, quand le dénominateur est absent : « pas de
        données » et « aucune infection » ne se disent pas de la même façon."""
        if self.denominateur <= 0:
            return None
        return round(self.numerateur / self.denominateur * 1000, 2)

    @property
    def intervalle(self) -> inference.Intervalle | None:
        """Intervalle exact de Poisson : 2 infections sur 150 jours et 20 sur
        1500 donnent le même taux, pas la même certitude."""
        return inference.taux(self.numerateur, self.denominateur, 1000)

    @property
    def texte(self) -> str:
        if self.valeur is None:
            return f"{self.libelle} : incalculable (aucun jour-dispositif enregistré)"
        return (f"{self.libelle} : {self.valeur} {self.unite} "
                f"({self.numerateur} / {self.denominateur} jours)")


# Quel type d'infection se rapporte à quels dispositifs — la définition ECDC
# rapporte chaque infection aux jours d'exposition du dispositif en cause.
_DISPOSITIFS_PAR_INFECTION = {
    "pavm": ("intubation", "tracheotomie"),
    "ilc": ("kt_central", "picc"),
    "iu": ("sonde_urinaire", "ktsp"),
}
_LIBELLES_TAUX = {
    "pavm": "Pneumonies acquises sous ventilation",
    "ilc": "Infections liées au cathéter",
    "iu": "Infections urinaires sur sonde",
}


def taux_infections_dispositifs(base: Base, sejours: list[dict]) -> list[Taux]:
    """Taux pour 1000 jours-dispositif, dénominateur ECDC.

    Rapporter les infections au nombre de patients plutôt qu'aux jours
    d'exposition fait paraître bon un service qui ventile peu et mauvais un
    service qui ventile longtemps ; c'est pour cela que le dénominateur est
    en jours de dispositif.

    ECDC. Surveillance of healthcare-associated infections and prevention
    indicators in European intensive care units — HAI-Net ICU protocol.
    """
    resultats = []
    for type_infection, types_dispositif in _DISPOSITIFS_PAR_INFECTION.items():
        jours = 0
        infections = 0
        for s in sejours:
            # Un jour avec deux cathéters centraux est UN jour exposé ; et rien
            # ne compte après la sortie (`jours_exposition`).
            jours += dispositifs_service.jours_exposition(base, s, types_dispositif)
            for infection in micro_service.infections_du_sejour(base, s["id"]):
                if infection["type"] == type_infection and (
                    micro_service.acquise_en_reanimation(s, infection)
                ):
                    infections += 1
        resultats.append(
            Taux(_LIBELLES_TAUX[type_infection], infections, jours,
                 note="infections acquises seulement (≥ 48 h après l'admission)")
        )
    return resultats


# --------------------------------------------------------------------------
# Consommation d'antibiotiques (bloc 14)
# --------------------------------------------------------------------------

def consommation_antibiotiques(base: Base, sejours: list[dict]) -> dict:
    """Jours de traitement antibiotique pour 1000 journées d'hospitalisation.

    Le DOT (days of therapy) est retenu plutôt que la DDD tant que la table
    officielle des doses définies journalières n'a pas été saisie : une DDD
    recopiée de mémoire donnerait des chiffres faux et invérifiables, alors
    que le DOT ne demande aucun barème et se compare d'une année sur l'autre.
    Le fichier `referentiels/antibiotiques_ddd.json` attend cette table.
    """
    fragments = referentiels.charger(
        "antibiotiques_ddd", "fragments_antibiotiques"
    )
    journees = journees_hospitalisation(base, sejours)
    jours_traitement = 0
    molecules: dict[str, int] = {}
    for s in sejours:
        # Un épisode par traitement, pas une par changement de dose : compter
        # les versions doublerait la durée d'antibiothérapie de tout patient
        # dont la posologie a été adaptée une fois (SPEC §5.1).
        for ligne in prescriptions_service.episodes(base, s["id"]):
            produit = (ligne.get("produit") or "").lower()
            trouve = next((f for f in fragments if f in produit), None)
            if not trouve:
                continue
            debut = parse_date(ligne.get("date_debut"))
            fin = parse_date(ligne.get("date_arret")) or parse_date(s.get("date_sortie")) or date.today()
            duree = (fin - debut).days + 1 if debut else 0
            jours_traitement += max(duree, 0)
            molecules[trouve] = molecules.get(trouve, 0) + max(duree, 0)
    ddd_disponible = bool(
        referentiels.charger("antibiotiques_ddd", "molecules")
    )
    return {
        "journees_hospitalisation": journees,
        "jours_de_traitement": jours_traitement,
        "dot_pour_1000_journees": (
            round(jours_traitement / journees * 1000, 1) if journees else None
        ),
        "par_molecule": dict(sorted(molecules.items(), key=lambda kv: -kv[1])),
        "ddd_disponible": ddd_disponible,
        "note": (
            "Exprimé en jours de traitement (DOT). La table officielle des DDD "
            "n'est pas renseignée : voir referentiels/antibiotiques_ddd.json."
        ) if not ddd_disponible else "",
    }


# --------------------------------------------------------------------------
# Mortalité observée et attendue
# --------------------------------------------------------------------------

def mortalite(base: Base, sejours: list[dict]) -> dict:
    """Mortalité observée, et rapport à la mortalité prédite par l'IGS II.

    Le rapport observé/prédit (SMR) ne se lit que sur des séjours clos et des
    scores complets ; sinon il compare une mortalité réelle à une prédiction
    faite sur des dossiers incomplets, ce qui la sous-estime toujours.
    """
    clos = [s for s in sejours if s.get("date_sortie")]
    deces = [s for s in clos if _est_decede(s)]
    predits = []
    for s in clos:
        p = scores_service.mortalite_predite(base, s["id"])
        if p is not None:
            predits.append(p)
    attendus = sum(predits) if predits else None
    complet = bool(attendus) and len(predits) == len(clos)
    return {
        "ic_mortalite": inference.wilson(len(deces), len(clos)),
        "ic_rapport": inference.rapport_standardise(len(deces), attendus) if complet else None,
        "sejours_clos": len(clos),
        "deces": len(deces),
        "mortalite_observee": round(len(deces) / len(clos), 3) if clos else None,
        "scores_complets": len(predits),
        "deces_attendus": round(attendus, 1) if attendus is not None else None,
        "rapport_observe_attendu": (
            round(len(deces) / attendus, 2)
            if attendus and len(predits) == len(clos) and attendus > 0 else None
        ),
        "note": (
            "Rapport non calculé : tous les séjours clos n'ont pas un IGS II "
            "complet." if len(predits) != len(clos) else ""
        ),
    }


# --------------------------------------------------------------------------
# Ventilation : indicateurs de qualité (27 septembre)
# --------------------------------------------------------------------------

#: Délai en deçà duquel une réintubation signe un échec d'extubation.
DELAI_ECHEC_EXTUBATION_JOURS = 2


def indicateurs_ventilation(base: Base, sejours: list[dict]) -> dict:
    """Les indicateurs de qualité de la ventilation, avec leur précision.

    * **Ratio d'utilisation** (jours de VM / journées d'hospitalisation) : le
      dénominateur ECDC, qui dit si le service ventile beaucoup — sans lui, un
      taux de PAVM ne se compare à rien.
    * **Extubations non programmées** pour 100 jours de ventilation.
    * **Échec d'extubation** : réintubation dans les 48 h d'une extubation
      programmée. Trop bas peut vouloir dire qu'on extube trop tard ; trop
      haut, trop tôt — les deux se lisent ensemble.
    """
    journees = journees_hospitalisation(base, sejours)
    jours_vm = 0
    non_programmees = 0
    programmees = 0
    echecs = 0
    for sejour in sejours:
        intubations = sorted(
            (d for d in dispositifs_service.du_sejour(base, sejour["id"])
             if d["type"] == "intubation"),
            key=lambda d: d["date_pose"] or "",
        )
        jours_vm += _jours_vm(base, sejour)
        for rang, d in enumerate(intubations):
            if not d.get("date_retrait"):
                continue
            if (_est_decede(sejour)
                    and parse_date(d["date_retrait"]) == parse_date(sejour.get("date_sortie"))):
                # La sonde retirée le jour du décès n'est pas une extubation :
                # la compter gonflerait les extubations programmées, et
                # diluerait d'autant le taux d'échec.
                continue
            if d.get("motif_retrait") == "accidentelle":
                non_programmees += 1
                continue
            if d.get("motif_retrait") == dom_dispositifs.RELAIS_TRACHEOTOMIE:
                # Relais par une canule : la ventilation continue, ce n'est
                # ni une extubation ni, a fortiori, un échec d'extubation.
                continue
            programmees += 1
            suivante = intubations[rang + 1] if rang + 1 < len(intubations) else None
            retrait, repose = parse_date(d["date_retrait"]), parse_date(
                (suivante or {}).get("date_pose"))
            if retrait and repose and (repose - retrait).days <= DELAI_ECHEC_EXTUBATION_JOURS:
                echecs += 1
    return {
        "jours_vm": jours_vm,
        "journees": journees,
        # Pas d'intervalle ici : les journées d'un même patient ne sont pas
        # indépendantes, un IC binomial serait faussement étroit.
        "ratio_utilisation": round(jours_vm / journees, 2) if journees else None,
        "extubations_non_programmees": non_programmees,
        "taux_non_programmees": inference.taux(non_programmees, jours_vm, 100),
        "extubations_programmees": programmees,
        "echecs_extubation": echecs,
        "taux_echec": inference.wilson(echecs, programmees),
    }


# --------------------------------------------------------------------------
# L'IGS II sur nos patients : calibration et discrimination
# --------------------------------------------------------------------------

#: Classes de risque prédit pour le tableau de calibration.
CLASSES_RISQUE = (0.10, 0.25, 0.50, 0.75)


def calibration_igs2(base: Base, sejours: list[dict]) -> dict:
    """Le score prédit-il bien la mortalité **de ce service** ?

    Deux questions distinctes, qu'un seul rapport O/A mélange :
    * **Calibration** — par classe de risque prédit, décès observés contre
      attendus. Un O/A global à 1 peut cacher une surmortalité chez les
      moins graves compensée chez les plus graves.
    * **Discrimination** — l'aire sous la courbe ROC : le score classe-t-il
      plus haut ceux qui meurent ?
    Seuls les séjours clos avec un IGS II complet entrent.
    """
    paires = []
    for s in sejours:
        if not s.get("date_sortie"):
            continue
        p = scores_service.mortalite_predite(base, s["id"])
        if p is not None:
            paires.append((p, _est_decede(s)))
    bornes = (0.0, *CLASSES_RISQUE, 1.01)
    classes = []
    for bas, haut in zip(bornes, bornes[1:]):
        dedans = [(p, d) for p, d in paires if bas <= p < haut]
        if not dedans:
            continue
        observes = sum(1 for _p, d in dedans if d)
        attendus = sum(p for p, _d in dedans)
        classes.append({
            "classe": f"{bas * 100:.0f}–{min(haut, 1) * 100:.0f} %",
            "n": len(dedans),
            "observes": observes,
            "attendus": round(attendus, 1),
            "mortalite": inference.wilson(observes, len(dedans)),
            "predite": attendus / len(dedans),
        })
    return {
        "n": len(paires),
        "classes": classes,
        "auroc": inference.auroc([p for p, d in paires if d],
                                 [p for p, d in paires if not d]),
    }


# --------------------------------------------------------------------------
# Mois par mois — cartes de contrôle
# --------------------------------------------------------------------------

def tendances_mensuelles(base: Base, sejours: list[dict]) -> list[dict]:
    """Une ligne par mois : admissions, sorties, décès, durée de séjour,
    patients ventilés. La mortalité est rattachée au mois de **sortie** (c'est
    là que l'issue est connue), les admissions et la ventilation au mois
    d'**admission**."""
    mois: dict[str, dict] = {}

    def ligne(cle: str) -> dict:
        return mois.setdefault(cle, {"mois": cle, "admissions": 0, "ventiles": 0,
                                     "sorties": 0, "deces": 0, "durees": []})

    for s in sejours:
        admission = (s.get("date_admission") or "")[:7]
        if admission:
            m = ligne(admission)
            m["admissions"] += 1
            if _ventile(base, s):
                m["ventiles"] += 1
        sortie = (s.get("date_sortie") or "")[:7]
        if sortie:
            m = ligne(sortie)
            m["sorties"] += 1
            m["deces"] += int(_est_decede(s))
            duree = duree_sejour_jours(s)
            if duree is not None:
                m["durees"].append(duree)
    resultat = []
    for cle in sorted(mois):
        m = mois[cle]
        m["duree_mediane"] = statistics.median(m["durees"]) if m["durees"] else None
        del m["durees"]
        resultat.append(m)
    return resultat


def carte_mortalite(tendances: list[dict]):
    """La carte p de la mortalité mensuelle (mois de sortie)."""
    return inference.carte_p(
        [(m["mois"], m["sorties"], m["deces"]) for m in tendances]
    )


# --------------------------------------------------------------------------
# Qualité des données — ce qui manque pour que les chiffres tiennent
# --------------------------------------------------------------------------

#: Au-delà de ce délai après l'admission, le statut à J28 devrait être connu.
DELAI_STATUT_J28 = 28


def qualite_des_donnees(base: Base, sejours: list[dict]) -> list[dict]:
    """Pour chaque donnée qui conditionne une analyse : combien de dossiers
    concernés l'ont, et lesquels ne l'ont pas.

    Une analyse ne vaut que ce que valent ses données manquantes : un IGS II
    incomplet sur un tiers des patients rend le rapport O/A incalculable, un
    statut J28 manquant biaise la mortalité à J28 vers les survivants (on
    relance plus volontiers les vivants). Cette liste dit **quels dossiers
    compléter** avant d'exploiter la base.
    """
    from . import sejours as sejours_service

    aujourdhui = date.today()
    regles = [
        ("Âge (date de naissance)", lambda s: True,
         lambda s: bool(s.get("date_naissance"))),
        ("Sexe", lambda s: True,
         lambda s: s.get("sexe") not in (None, "", "non_renseigne")),
        ("Poids", lambda s: True, lambda s: bool(s.get("poids_kg"))),
        ("Heure d'admission", lambda s: True, lambda s: bool(s.get("heure_admission"))),
        ("Motif d'admission", lambda s: True,
         lambda s: bool(sejours_service.motifs_du_sejour(base, s["id"])
                        or sejours_service.regions_traumatiques(base, s["id"]))),
        ("Antécédents renseignés", lambda s: True,
         lambda s: sejours_service.etat_antecedents(base, s["patient_id"]) != "non_renseigne"),
        ("IGS II complet", lambda s: True,
         lambda s: scores_service.igs2(base, s["id"]).complet),
        ("Mode de sortie", lambda s: bool(s.get("date_sortie")),
         lambda s: bool(s.get("mode_sortie"))),
        # Seuls comptent ceux qu'il faut vraiment relancer : sortis vivants
        # avant J28. Un décès en réanimation ou un patient encore là à J28 a
        # un statut connu sans que personne ait à le saisir.
        ("Statut à J28", lambda s: (
            (parse_date(s.get("date_admission")) or aujourdhui)
            <= aujourdhui - timedelta(days=DELAI_STATUT_J28)),
         lambda s: dom_devenir.statut_j28(s, aujourdhui) is not None),
    ]
    resultat = []
    for libelle, concerne, present in regles:
        concernes = [s for s in sejours if concerne(s)]
        manquants = [s for s in concernes if not present(s)]
        resultat.append({
            "donnee": libelle,
            "concernes": len(concernes),
            "renseignes": len(concernes) - len(manquants),
            "manquants": manquants,
        })
    return resultat


def a_relancer_j28(sejours: list[dict]) -> list[dict]:
    """Les séjours dont le devenir à J28 reste à vérifier : sortis vivants
    avant J28, J28 passé, rien de saisi. Les plus anciens d'abord — plus on
    attend, plus un patient se perd de vue."""
    return sorted(
        (s for s in sejours if dom_devenir.a_relancer(s)),
        key=lambda s: s.get("date_admission") or "",
    )
