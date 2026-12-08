"""Couche base de données.

Une connexion SQLite unique, un fichier unique (SPEC §2.2). Sauvegardes
automatiques à l'ouverture, toutes les 15 minutes, et à la fermeture.

Tout ce qui écrit passe par `executer()` ou `inserer()` / `mettre_a_jour()`
qui journalisent l'action (SPEC §3, §10 — bloc 7).
"""

from __future__ import annotations

import gzip
import json
import re
import shutil
import sqlite3
import threading
import uuid
from collections.abc import Mapping
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from types import MappingProxyType

from .. import config


# Mots qui commencent une contrainte de table, pas une colonne.
_MOTS_CLES_SQL = {"PRIMARY", "UNIQUE", "FOREIGN", "CHECK", "CONSTRAINT"}


class ConflitDeVersion(Exception):
    """La ligne a changé entre le moment où l'écran l'a lue et l'enregistrement.

    Deux internes sur le même patient, le même jour : sans cette exception, le
    second écrase le premier et personne ne voit jamais que quelque chose a été
    perdu. C'est la seule catégorie de bug qui détruit des données sans laisser
    de trace — un écran qui refuse est toujours préférable.

    Aucune fusion, aucune résolution de conflit : refuser, dire pourquoi, et
    laisser l'utilisateur relire ce qui est en base.
    """

    def __init__(self, table: str, id_ligne: str, attendue: int, actuelle: int):
        self.table = table
        self.id_ligne = id_ligne
        self.attendue = attendue
        self.actuelle = actuelle
        super().__init__(
            f"{table} {id_ligne} : version attendue {attendue}, trouvée {actuelle}"
        )


# `pancarte_snapshot.version` existe depuis l'origine et désigne le numéro
# d'impression d'une feuille (v1, v2 du même jour) : l'incrémenter à chaque
# écriture renuméroterait les feuilles déjà sorties de l'imprimante. Cette
# table est de toute façon immuable — on ne modifie jamais un instantané.
TABLES_SANS_COMPTEUR_DE_VERSION = {"pancarte_snapshot"}


def nouvel_id() -> str:
    return str(uuid.uuid4())


def maintenant() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _dict_factory(cursor: sqlite3.Cursor, row: tuple) -> dict:
    champs = [c[0] for c in cursor.description]
    return dict(zip(champs, row))


#: Les modes ventilatoires étaient enregistrés sous leur libellé. Ils portent
#: maintenant un code (referentiels/modes_ventilatoires.json) : un libellé peut
#: être réécrit, un code non — et c'est le code qui décide quels paramètres ont
#: un sens pour ce mode.
_ANCIENS_MODES_VENTILATOIRES = {
    "VAC": "vac", "VS AI": "vs_ai", "VS-AI": "vs_ai",
    "Masque": "masque", "Lunette": "lunette", "Air ambiant": "air_ambiant",
}


class Base:
    """Enveloppe autour d'une connexion SQLite vers le fichier du service."""

    def __init__(self, chemin: Path | str | None = None):
        self.chemin = Path(chemin) if chemin else config.FICHIER_BASE
        self.chemin.parent.mkdir(parents=True, exist_ok=True)
        # Réentrant : une transaction garde le verrou pendant qu'elle appelle
        # `inserer()`, qui le reprend. Un verrou simple se bloquerait lui-même.
        self._verrou = threading.RLock()
        self._profondeur_transaction = 0
        self.connexion = sqlite3.connect(
            str(self.chemin), check_same_thread=False, isolation_level=None
        )
        self.connexion.row_factory = _dict_factory
        self.connexion.execute("PRAGMA foreign_keys = ON")
        self.connexion.execute("PRAGMA journal_mode = WAL")
        self._initialiser_schema()
        self._minuteur_sauvegarde: threading.Timer | None = None
        # Le dernier mouvement du journal au moment de la dernière sauvegarde :
        # si rien n'a bougé depuis, la sauvegarde périodique n'a rien à copier.
        self._journal_sauvegarde: int | None = None
        # Appelés après chaque sauvegarde réussie, avec (fichier, motif) : la
        # copie hors du poste s'y branche (`rea/services/copie_externe.py`)
        # sans que la base ait à connaître les services.
        self.apres_sauvegarde: list = []
        # Calculs déjà faits sur l'état présent de la base (`memoire`).
        self._memoires: dict[str, dict] = {}
        self._etat_des_memoires: tuple | None = None

    # -- schéma -----------------------------------------------------------
    def _initialiser_schema(self) -> None:
        """Crée le schéma, puis rattrape ce qui manque à une base plus ancienne.

        L'ordre compte. Le script complet contient des index qui portent sur des
        colonnes ajoutées après coup (`idx_sejour_ouvert` sur `date_sortie`, par
        exemple) : le jouer en entier sur une base ancienne échoue avant même
        d'arriver au rattrapage, et l'application ne démarre plus du tout. Les
        tables sont donc créées d'abord, les colonnes manquantes ajoutées
        ensuite, et le reste du script seulement à la fin.
        """
        sql = (Path(__file__).parent / "schema.sql").read_text(encoding="utf-8")
        tables = "\n".join(
            bloc.group(0)
            for bloc in re.finditer(r"CREATE TABLE IF NOT EXISTS.*?\n\);", sql, re.S)
        )
        with self._verrou:
            self.connexion.executescript(tables)
        self._completer_colonnes_manquantes(sql)
        with self._verrou:
            self.connexion.executescript(sql)
            existe = self.connexion.execute(
                "SELECT valeur FROM meta WHERE cle = 'version_schema'"
            ).fetchone()
            if not existe:
                self.connexion.execute(
                    "INSERT INTO meta(cle, valeur) VALUES ('version_schema', ?)",
                    (config.__dict__.get("VERSION_SCHEMA", "1"),),
                )
        self._rattraper_posologies_initiales()
        self._rattraper_modes_ventilatoires()

    def _rattraper_modes_ventilatoires(self) -> None:
        """Traduit en codes les modes enregistrés sous leur libellé (v3.12).

        Sans ce rattrapage, un gaz du sang écrit par la version précédente
        garderait « VAC » là où le programme attend « vac » : ses paramètres
        ventilatoires ne seraient plus reconnus, et la ligne d'observation
        cesserait de les afficher sans rien dire.
        """
        with self._verrou:
            for ancien, code in _ANCIENS_MODES_VENTILATOIRES.items():
                self.connexion.execute(
                    "UPDATE gaz_du_sang SET mode_ventilatoire = ? "
                    "WHERE mode_ventilatoire = ?",
                    (code, ancien),
                )

    def _rattraper_posologies_initiales(self) -> None:
        """Donne sa première version de posologie à chaque ligne écrite avant
        qu'elles n'existent (SPEC §5.1, v3.8).

        Une base ouverte par la version précédente contient des lignes de
        prescription sans aucune version : elles s'afficheraient sans dose. La
        posologie d'introduction est restée sur la ligne — c'est elle qu'on
        recopie, datée du début du traitement.

        Idempotent : ne touche qu'aux lignes qui n'ont encore aucune version.
        Une ligne dont toutes les versions ont été retirées logiquement en
        garde la trace et n'est donc pas rattrapée non plus.
        """
        with self._verrou:
            lignes = self.connexion.execute(
                "SELECT l.* FROM prescription_ligne l "
                "WHERE NOT EXISTS (SELECT 1 FROM prescription_posologie p "
                "                  WHERE p.ligne_id = l.id)"
            ).fetchall()
            for ligne in lignes:
                self.connexion.execute(
                    "INSERT INTO prescription_posologie("
                    "  id, ligne_id, date_debut, dose, unite, rythme,"
                    "  horaires_override, condition_texte, dilution, nb_ampoules,"
                    "  vitesse, volume_dilution, volume_24h, additifs,"
                    "  motif_changement, cree_le, cree_par"
                    ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        nouvel_id(), ligne["id"], ligne["date_debut"],
                        ligne["dose"], ligne["unite"], ligne["rythme"],
                        ligne["horaires_override"], ligne["condition_texte"],
                        ligne["dilution"], ligne["nb_ampoules"], ligne["vitesse"],
                        ligne["volume_dilution"], ligne["volume_24h"],
                        ligne["additifs"], None,
                        ligne["cree_le"], ligne["cree_par"],
                    ),
                )

    def _completer_colonnes_manquantes(self, sql: str) -> None:
        """Ajoute aux tables existantes les colonnes apparues dans le schéma.

        `CREATE TABLE IF NOT EXISTS` ne touche pas à une table déjà créée : sans
        ce rattrapage, une base ouverte par une version plus ancienne du
        logiciel resterait sans les nouvelles colonnes, et le programme
        planterait à la première écriture. Le jour où le service tourne pour de
        bon, on ne peut plus se permettre de repartir d'une base vide.

        Seules les colonnes ajoutables sans risque le sont : SQLite refuse
        d'ajouter une colonne NOT NULL sans valeur par défaut, et un tel ajout
        n'aurait de toute façon pas de sens sur des lignes déjà écrites.
        """
        for bloc in re.finditer(
            r"CREATE TABLE IF NOT EXISTS\s+(\w+)\s*\((.*?)\n\);", sql, re.S
        ):
            table, corps = bloc.group(1), bloc.group(2)
            existantes = self._colonnes(table)
            if not existantes:
                continue
            for ligne in corps.splitlines():
                ligne = ligne.split("--")[0].strip().rstrip(",")
                if not ligne:
                    continue
                nom = ligne.split()[0]
                if not nom.isidentifier() or nom.upper() in _MOTS_CLES_SQL:
                    continue
                if nom in existantes:
                    continue
                definition = ligne
                if "NOT NULL" in definition.upper() and "DEFAULT" not in definition.upper():
                    continue
                with self._verrou:
                    self.connexion.execute(f"ALTER TABLE {table} ADD COLUMN {definition}")

    # -- requêtes -----------------------------------------------------------
    def requete(self, sql: str, parametres: tuple = ()) -> list[dict]:
        with self._verrou:
            return self.connexion.execute(sql, parametres).fetchall()

    def une_ligne(self, sql: str, parametres: tuple = ()) -> dict | None:
        lignes = self.requete(sql, parametres)
        return lignes[0] if lignes else None

    def _colonnes(self, table: str) -> set[str]:
        return {ligne["name"] for ligne in self.requete(f"PRAGMA table_info({table})")}

    # -- transactions -------------------------------------------------------
    @contextmanager
    def transaction(self):
        """Rend atomique un groupe d'écritures : tout passe, ou rien.

        Sans elle, la connexion est en validation automatique — chaque écriture
        est définitive dès qu'elle est faite. Une admission, qui crée d'abord le
        patient puis le séjour, laissait donc un patient sans séjour si la
        seconde écriture échouait.

        Le verrou est tenu pendant toute la transaction : c'est lui qui empêche
        deux onglets (Streamlit sert chacun dans son propre fil) de lire le même
        compteur avant que l'autre ne l'ait incrémenté. `BEGIN IMMEDIATE` prend
        le verrou d'écriture de SQLite tout de suite, plutôt qu'à la première
        écriture, ce qui écarte le même écueil entre deux processus.

        S'imbrique : une transaction ouverte dans une autre rejoint la première
        et ne valide rien avant elle.
        """
        with self._verrou:
            if self._profondeur_transaction:
                self._profondeur_transaction += 1
                try:
                    yield self
                finally:
                    self._profondeur_transaction -= 1
                return
            self.connexion.execute("BEGIN IMMEDIATE")
            self._profondeur_transaction = 1
            try:
                yield self
            except BaseException:
                self.connexion.execute("ROLLBACK")
                raise
            else:
                self.connexion.execute("COMMIT")
            finally:
                self._profondeur_transaction = 0

    def executer(self, sql: str, parametres: tuple = ()) -> None:
        with self._verrou:
            self.connexion.execute(sql, parametres)

    def inserer(
        self,
        table: str,
        valeurs: dict,
        *,
        utilisateur_id: str | None = None,
        action: str = "creation",
    ) -> str:
        """Insère une ligne avec horodatage (règle de conception 3) et
        journalise l'action (règle de conception 8, SPEC bloc 7)."""
        valeurs = dict(valeurs)
        colonnes_table = self._colonnes(table)
        valeurs.setdefault("id", nouvel_id())
        if "cree_le" not in valeurs and "cree_le" in colonnes_table:
            valeurs["cree_le"] = maintenant()
        if "cree_par" not in valeurs and "cree_par" in colonnes_table:
            valeurs["cree_par"] = utilisateur_id
        colonnes = ", ".join(valeurs.keys())
        espaces = ", ".join("?" for _ in valeurs)
        # La ligne et sa trace au journal partent ensemble : une écriture sans
        # trace ne serait pas opposable (règle de conception 8).
        with self.transaction():
            self.connexion.execute(
                f"INSERT INTO {table} ({colonnes}) VALUES ({espaces})",
                tuple(valeurs.values()),
            )
            self._journaliser(table, valeurs["id"], action, utilisateur_id, valeurs)
        return valeurs["id"]

    def mettre_a_jour(
        self,
        table: str,
        id_ligne: str,
        valeurs: dict,
        *,
        utilisateur_id: str | None = None,
        action: str = "modification",
    ) -> None:
        valeurs = dict(valeurs)
        colonnes = self._colonnes(table)
        if "modifie_le" in colonnes:
            valeurs["modifie_le"] = maintenant()
        if "modifie_par" in colonnes:
            valeurs["modifie_par"] = utilisateur_id
        affectation = ", ".join(f"{cle} = ?" for cle in valeurs)
        # §2.4, invariant 1 : `version` s'incrémente à chaque écriture. Personne
        # ne la lit encore — elle est là pour que détecter un conflit entre deux
        # postes, le jour venu, ne demande pas de migrer des données cliniques
        # déjà écrites. Incrémentée en SQL et non en Python : c'est la base qui
        # doit compter, pas la lecture qui a précédé.
        if "version" in colonnes and table not in TABLES_SANS_COMPTEUR_DE_VERSION:
            affectation += ", version = version + 1"
        with self.transaction():
            self.connexion.execute(
                f"UPDATE {table} SET {affectation} WHERE id = ?",
                (*valeurs.values(), id_ligne),
            )
            self._journaliser(table, id_ligne, action, utilisateur_id, valeurs)

    def verifier_version(self, table: str, id_ligne: str, version_attendue: int | None) -> None:
        """Refuse d'écrire si la ligne a bougé depuis sa lecture.

        À appeler dans la même transaction que l'écriture qu'elle protège :
        vérifier puis écrire en deux temps laisserait passer exactement ce
        qu'on cherche à empêcher.

        `version_attendue` à None ne vérifie rien — c'est le cas de tous les
        écrans qui n'ont pas encore besoin de la garde.
        """
        if version_attendue is None:
            return
        ligne = self.une_ligne(f"SELECT version FROM {table} WHERE id = ?", (id_ligne,))
        if ligne is None:
            return
        if ligne["version"] != version_attendue:
            raise ConflitDeVersion(table, id_ligne, version_attendue, ligne["version"])

    def supprimer_logiquement(
        self, table: str, id_ligne: str, *, utilisateur_id: str | None = None
    ) -> None:
        """Jamais de DELETE — règle de conception 2."""
        self.mettre_a_jour(
            table, id_ligne, {"supprime": 1}, utilisateur_id=utilisateur_id, action="suppression"
        )

    def journaliser_forcage(
        self,
        *,
        cible: str,
        avertissements,
        utilisateur_id: str | None = None,
        ligne_id: str | None = None,
    ) -> None:
        """Trace le franchissement d'un garde-fou de cohérence (bloc 4).

        Un avertissement « impossible » — sortie avant l'admission, extubation
        avant l'intubation — se franchit à un second clic. Le médecin garde le
        dernier mot, mais le dossier doit dire qu'un garde-fou a été franchi :
        sans ça, la ligne écrite ressemble à n'importe quelle autre, et personne
        ne peut savoir plus tard que le logiciel avait signalé quelque chose.

        `bilan_resultat` porte en plus une colonne `saisie_forcee` ; ici on
        garde la trace pour tous les écrans, y compris ceux qui n'ont pas de
        colonne où la mettre.
        """
        self._journaliser(
            cible,
            ligne_id,
            "forcage_coherence",
            utilisateur_id,
            {
                "avertissements": [
                    {"gravite": a.gravite, "message": a.message} for a in avertissements
                ]
            },
        )

    def journaliser_evenement(
        self,
        *,
        action: str,
        details: dict,
        cible: str = "systeme",
        ligne_id: str | None = None,
        utilisateur_id: str | None = None,
    ) -> None:
        """Trace un événement qui ne correspond à aucune ligne créée ou
        modifiée — un export, un gel de base.

        À utiliser plutôt que `inserer("journal", ...)` : `inserer()`
        journalise automatiquement toute écriture, donc insérer directement
        dans `journal` par ce chemin laisse une seconde trace fantôme, qui dit
        seulement « une ligne a été créée dans journal » sans rien d'utile.
        """
        self._journaliser(cible, ligne_id, action, utilisateur_id, details)

    def _journaliser(
        self, table: str, ligne_id: str | None, action: str, utilisateur_id: str | None, details: dict
    ) -> None:
        details_serialisables = {
            k: v for k, v in details.items() if k not in ("id",) and not isinstance(v, (bytes,))
        }
        with self._verrou:
            self.connexion.execute(
                "INSERT INTO journal(id, date_heure, utilisateur_id, table_cible, ligne_id, "
                "action, details) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    nouvel_id(),
                    maintenant(),
                    utilisateur_id,
                    table,
                    ligne_id,
                    action,
                    json.dumps(details_serialisables, ensure_ascii=False, default=str),
                ),
            )

    def revision(self) -> int:
        """Change à chaque écriture : un écran qui se rafraîchit la compare à
        celle qu'il affiche, et ne se redessine que si elle a bougé."""
        return self._dernier_mouvement()

    #: Écritures qui ne changent aucun séjour : le carnet n'a rien à oublier.
    _SANS_SEJOUR = frozenset({"utilisateur", "demande_code", "sauvegarde"})
    #: Lignes rattachées à leur séjour par une autre table.
    _PARENTS = {
        "bilan_demande": ("journee_id", "journee"),
        "prescription_posologie": ("ligne_id", "prescription_ligne"),
        "exploration_valeur": ("exploration_id", "exploration"),
    }
    #: Lignes dont la table parente est écrite dans la ligne elle-même.
    _CIBLES = {"vitesse_reglage": ("cible", "cible_id")}
    #: Au-delà, tout refaire coûte moins que trier ce qui a bougé.
    _ECRITURES_A_TRIER = 500

    def memoire(self, nom: str) -> Mapping[str, object]:
        """Un carnet de calculs rangés par séjour (`ranger`), faits sur la
        base telle qu'elle est.

        Une écriture fait oublier les séjours qu'elle touche — trouvés par le
        journal, que toute écriture remplit (règle de conception 8) ; un
        relevé du lit 3 ne fait pas recalculer trois ans de séjours clos.
        Une écriture qu'on ne sait pas rattacher à un séjour, ou une
        restauration, vide tout. Au milieu d'une transaction, un carnet vide :
        ce qu'on y lirait peut encore être annulé.

        Le calcul rangé sous un séjour ne doit dépendre que des lignes de ce
        séjour et de son patient, ou noter lui-même ce dont il dépend d'autre
        (barème, jour).
        """
        with self._verrou:
            if self._profondeur_transaction:
                return MappingProxyType({})
            return MappingProxyType(self._carnet(nom))

    def ranger(self, nom: str, sejour_id: str, valeur: object, rang: int) -> None:
        """Range dans le carnet un calcul commencé quand la base était au
        rang `rang` (`revision`) — sauf si elle a bougé depuis : un autre
        poste a pu écrire pendant le calcul, qui serait alors périmé avant
        d'être rangé."""
        with self._verrou:
            # Le carnet doit avoir été ouvert à ce rang, sur cette connexion
            # (une restauration en ouvre une autre), et rien écrit depuis.
            if (self._profondeur_transaction
                    or self._etat_des_memoires != (self.connexion, rang)
                    or self._dernier_mouvement() != rang):
                return
            self._memoires.setdefault(nom, {})[sejour_id] = valeur

    def _carnet(self, nom: str) -> dict:
        """Le carnet, après avoir oublié ce que les écritures ont touché."""
        with self._verrou:
            rang = self._dernier_mouvement()
            avant = self._etat_des_memoires
            if avant is None or avant[0] is not self.connexion:
                self._memoires = {}
            elif avant[1] != rang:
                touches = self._sejours_touches(avant[1], rang)
                if touches is None:
                    self._memoires = {}
                else:
                    for carnet in self._memoires.values():
                        for sejour_id in touches:
                            carnet.pop(sejour_id, None)
            self._etat_des_memoires = (self.connexion, rang)
            return self._memoires.setdefault(nom, {})

    def _sejours_touches(self, depuis: int, jusqua: int) -> set[str] | None:
        """Les séjours qu'ont pu changer les écritures du journal entre ces
        deux rangs ; None si l'une d'elles ne se rattache à aucun."""
        if not 0 <= jusqua - depuis <= self._ECRITURES_A_TRIER:
            return None
        touches: set[str] = set()
        for ecriture in self.connexion.execute(
            "SELECT table_cible, ligne_id FROM journal WHERE rowid > ? AND rowid <= ?",
            (depuis, jusqua),
        ).fetchall():
            if ecriture["table_cible"] in self._SANS_SEJOUR:
                continue
            sejours = self._sejours_de(ecriture["table_cible"], ecriture["ligne_id"])
            if sejours is None:
                return None
            touches |= sejours
        return touches

    def _sejours_de(self, table: str | None, ligne_id: str | None) -> set[str] | None:
        if not table or not table.isidentifier() or ligne_id is None:
            return None
        if table == "sejour":
            return {ligne_id}
        if table in self._PARENTS:
            colonne, parent = self._PARENTS[table]
            ligne = self.connexion.execute(
                f"SELECT {colonne} AS parent FROM {table} WHERE id = ?", (ligne_id,)
            ).fetchone()
            return self._sejours_de(parent, ligne["parent"]) if ligne else None
        if table in self._CIBLES:
            colonne_table, colonne_id = self._CIBLES[table]
            ligne = self.connexion.execute(
                f"SELECT {colonne_table} AS t, {colonne_id} AS i FROM {table} WHERE id = ?",
                (ligne_id,),
            ).fetchone()
            return self._sejours_de(ligne["t"], ligne["i"]) if ligne else None
        colonnes = self._colonnes(table)
        if "sejour_id" in colonnes:
            ligne = self.connexion.execute(
                f"SELECT sejour_id FROM {table} WHERE id = ?", (ligne_id,)
            ).fetchone()
            return {ligne["sejour_id"]} if ligne else None
        if table == "patient":
            patient_id = ligne_id
        elif "patient_id" in colonnes:
            ligne = self.connexion.execute(
                f"SELECT patient_id FROM {table} WHERE id = ?", (ligne_id,)
            ).fetchone()
            if not ligne:
                return None
            patient_id = ligne["patient_id"]
        else:
            return None
        return {s["id"] for s in self.connexion.execute(
            "SELECT id FROM sejour WHERE patient_id = ?", (patient_id,)
        ).fetchall()}

    # -- sauvegardes (SPEC §2.2) --------------------------------------------
    def _dernier_mouvement(self) -> int:
        """Le rang de la dernière trace au journal : toute écriture en laisse
        une (règle de conception 8), c'est donc le compteur de modifications."""
        ligne = self.connexion.execute("SELECT MAX(rowid) AS n FROM journal").fetchone()
        return (ligne or {}).get("n") or 0

    def sauvegarder(
        self, motif: str = "manuelle", *, seulement_si_modifiee: bool = False
    ) -> Path | None:
        """Copie la base vers le dossier de sauvegardes, horodatée dans le nom.
        Utilise la sauvegarde en ligne de SQLite (fonctionne même pendant
        l'écriture, contrairement à un `cp` brut).

        Les sauvegardes que le logiciel écrit tout seul — périodiques, à
        l'ouverture, à la fermeture — sont **compressées** (`.db.gz`, trois à
        cinq fois plus petites) : ce sont elles qui remplissaient le disque.
        Celles qu'on demande à la main, l'export et les gels restent des `.db`
        ordinaires, qu'on ouvre ou qu'on emporte tels quels.

        `seulement_si_modifiee` : rien n'est écrit si la base n'a pas bougé
        depuis la dernière sauvegarde — la nuit, un dimanche calme, une
        centaine de copies identiques en moins. Rend alors None.
        """
        mouvement = self._dernier_mouvement()
        if seulement_si_modifiee and mouvement == self._journal_sauvegarde:
            return None
        config.DOSSIER_SAUVEGARDES.mkdir(parents=True, exist_ok=True)
        horodatage = datetime.now().strftime("%Y%m%d-%H%M%S")
        compresser = motif in MOTIFS_COMPRESSES
        extension = ".db.gz" if compresser else ".db"
        destination = config.DOSSIER_SAUVEGARDES / f"rea-{horodatage}-{motif}{extension}"
        # Deux sauvegardes dans la même seconde portaient le même nom : la
        # seconde écrasait la première. Ça n'arrive jamais avec les sauvegardes
        # périodiques, mais toujours avec le filet de sécurité posé juste avant
        # une restauration — c'est-à-dire au pire moment possible.
        rang = 1
        while destination.exists():
            rang += 1
            destination = (
                config.DOSSIER_SAUVEGARDES / f"rea-{horodatage}-{motif}-{rang}{extension}"
            )
        # La copie brute porte « .tmp » tant qu'elle n'est pas finie : une
        # sauvegarde à moitié écrite ne doit jamais apparaître dans la liste
        # de celles qu'on peut restaurer.
        copie = destination.with_name(destination.name + ".tmp") if compresser else destination
        # Seule la copie SQLite tient le verrou (moins d'une seconde pour une
        # base de 250 Mo, mesuré). La compression, elle, prend plusieurs
        # secondes sur une base de quelques années : faite sous le verrou, elle
        # figeait tous les écrans du service toutes les quinze minutes.
        with self._verrou:
            sauvegarde_connexion = sqlite3.connect(str(copie))
            with sauvegarde_connexion:
                self.connexion.backup(sauvegarde_connexion)
            sauvegarde_connexion.close()
        if compresser:
            with open(copie, "rb") as brut, gzip.open(destination, "wb", compresslevel=6) as gz:
                shutil.copyfileobj(brut, gz)
            copie.unlink()
        with self._verrou:
            self.connexion.execute(
                "INSERT INTO sauvegarde(id, date_heure, fichier, taille, motif) "
                "VALUES (?, ?, ?, ?, ?)",
                (
                    nouvel_id(),
                    maintenant(),
                    str(destination),
                    destination.stat().st_size,
                    motif,
                ),
            )
            self._journal_sauvegarde = mouvement
        self._purger_anciennes_sauvegardes()
        for rappel in list(self.apres_sauvegarde):
            # Une copie hors du poste qui échoue (clé absente) ne doit jamais
            # faire échouer la sauvegarde elle-même : elle note son erreur.
            try:
                rappel(destination, motif)
            except Exception:  # noqa: BLE001
                pass
        return destination

    def _purger_anciennes_sauvegardes(self) -> None:
        fichiers = [
            (f, date_sauvegarde(f)) for f in fichiers_de_sauvegarde()
        ]
        for fichier in sauvegardes_a_supprimer(fichiers, datetime.now()):
            fichier.unlink(missing_ok=True)
        # Une copie « .tmp » vieille de plus d'une heure est celle d'une
        # compression interrompue (logiciel fermé, poste éteint) : elle ne
        # sera jamais terminée, et elle occupe la taille d'une base entière.
        limite = datetime.now().timestamp() - 3600
        for reste in config.DOSSIER_SAUVEGARDES.glob("rea-*.tmp"):
            try:
                if reste.stat().st_mtime < limite:
                    reste.unlink()
            except OSError:
                pass

    def demarrer_sauvegardes_periodiques(self) -> None:
        """À appeler une fois à l'ouverture. Programme une sauvegarde toutes
        les `INTERVALLE_SAUVEGARDE_MINUTES` minutes."""
        if self._minuteur_sauvegarde is not None:
            return

        def _boucle() -> None:
            self.sauvegarder(motif="periodique", seulement_si_modifiee=True)
            self._minuteur_sauvegarde = threading.Timer(
                config.INTERVALLE_SAUVEGARDE_MINUTES * 60, _boucle
            )
            self._minuteur_sauvegarde.daemon = True
            self._minuteur_sauvegarde.start()

        self._minuteur_sauvegarde = threading.Timer(
            config.INTERVALLE_SAUVEGARDE_MINUTES * 60, _boucle
        )
        self._minuteur_sauvegarde.daemon = True
        self._minuteur_sauvegarde.start()

    def arreter_sauvegardes_periodiques(self) -> None:
        if self._minuteur_sauvegarde is not None:
            self._minuteur_sauvegarde.cancel()
            self._minuteur_sauvegarde = None

    # -- restauration (feuille de route, critère de fin du bloc 0) ----------
    def sauvegardes_disponibles(self) -> list[dict]:
        """Les fichiers de sauvegarde présents, du plus récent au plus ancien."""
        fichiers = sorted(
            ((f, date_sauvegarde(f)) for f in fichiers_de_sauvegarde()),
            key=lambda paire: paire[1], reverse=True,
        )
        return [
            {
                "chemin": f,
                "nom": f.name,
                "taille": f.stat().st_size,
                "date": quand.isoformat(timespec="seconds"),
            }
            for f, quand in fichiers
        ]

    def restaurer(self, chemin_sauvegarde: Path | str) -> Path:
        """Remplace la base courante par une sauvegarde.

        « Une sauvegarde jamais restaurée n'existe pas » : cette fonction est
        le critère de fin du bloc 0, et elle est testée.

        La base actuelle est sauvegardée avant tout — restaurer par erreur ne
        doit jamais être irréversible.
        """
        source = Path(chemin_sauvegarde)
        if not source.exists():
            raise FileNotFoundError(f"Sauvegarde introuvable : {source}")

        filet = self.sauvegarder(motif="avant-restauration")
        self.arreter_sauvegardes_periodiques()
        with self._verrou:
            self.connexion.close()
            if source.name.endswith(".gz"):
                with gzip.open(source, "rb") as gz, open(self.chemin, "wb") as cible:
                    shutil.copyfileobj(gz, cible)
            else:
                shutil.copy2(source, self.chemin)
            # Les fichiers annexes du mode WAL décrivent l'ancienne base : les
            # laisser rendrait la restauration incohérente.
            for suffixe in ("-wal", "-shm"):
                annexe = Path(str(self.chemin) + suffixe)
                annexe.unlink(missing_ok=True)
            self.connexion = sqlite3.connect(
                str(self.chemin), check_same_thread=False, isolation_level=None
            )
            self.connexion.row_factory = _dict_factory
            self.connexion.execute("PRAGMA foreign_keys = ON")
            self.connexion.execute("PRAGMA journal_mode = WAL")
        self._initialiser_schema()
        self.connexion.execute(
            "INSERT INTO journal(id, date_heure, utilisateur_id, table_cible, ligne_id, "
            "action, details) VALUES (?, ?, NULL, 'base', 'base', 'restauration', ?)",
            (nouvel_id(), maintenant(),
             json.dumps({"depuis": str(source), "filet": str(filet)}, ensure_ascii=False)),
        )
        return filet

    # -- journal d'audit consultable (bloc 0) -------------------------------
    def journal(self, limite: int = 200, table: str | None = None) -> list[dict]:
        """Le journal doit être lisible, pas seulement écrit : sans ça,
        « qui a modifié quoi » n'est pas reconstituable (principes ALCOA+)."""
        sql = (
            "SELECT j.*, u.nom AS utilisateur_nom FROM journal j "
            "LEFT JOIN utilisateur u ON u.id = j.utilisateur_id "
        )
        parametres: tuple = ()
        if table:
            sql += "WHERE j.table_cible = ? "
            parametres = (table,)
        sql += "ORDER BY j.date_heure DESC, j.rowid DESC LIMIT ?"
        return self.requete(sql, (*parametres, limite))

    def tables_journalisees(self) -> list[str]:
        """Les tables sur lesquelles le journal porte au moins une trace —
        de quoi peupler le filtre de l'écran d'administration sans que celui-ci
        ait à écrire du SQL (§2.4, invariant 3)."""
        return [
            ligne["table_cible"]
            for ligne in self.requete(
                "SELECT DISTINCT table_cible FROM journal ORDER BY table_cible"
            )
        ]

    def fermer(self) -> None:
        self.arreter_sauvegardes_periodiques()
        self.sauvegarder(motif="fermeture")
        self.connexion.close()


def inspecter_fichier_base(chemin: Path | str) -> dict:
    """Ce qu'il y a dans un fichier de base, avant d'accepter de l'installer.

    Importer une base remplace tout le service. Un fichier qui n'est pas une
    base REA — une photo renommée, l'export d'un autre logiciel, une base
    tronquée par une copie interrompue sur clé USB — laisserait le logiciel
    sans dossier au moment de le rouvrir. On regarde donc avant : est-ce du
    SQLite, porte-t-il les tables du logiciel, et surtout **combien de patients
    contient-il** — c'est ce chiffre qui dit à l'utilisateur ce qu'il
    s'apprête à installer, et qui l'arrête s'il s'est trompé de fichier.

    Rendu : `{"lisible": bool, "erreur": str | None, "patients": int,
    "sejours": int, "date": str | None}`. On n'ouvre jamais qu'en lecture.
    """
    chemin = Path(chemin)
    refus = {"lisible": False, "patients": 0, "sejours": 0, "date": None}
    if not chemin.exists():
        return {**refus, "erreur": "Fichier introuvable."}
    try:
        connexion = sqlite3.connect(f"file:{chemin}?mode=ro", uri=True)
    except sqlite3.Error:
        return {**refus, "erreur": "Ce fichier n'est pas une base de données."}
    try:
        connexion.row_factory = _dict_factory
        presentes = {
            ligne["name"]
            for ligne in connexion.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        }
        attendues = {"patient", "sejour", "prescription_ligne"}
        if not attendues <= presentes:
            manquantes = ", ".join(sorted(attendues - presentes))
            return {**refus, "erreur": f"Ce n'est pas une base du logiciel "
                                       f"(tables manquantes : {manquantes})."}
        patients = connexion.execute(
            "SELECT COUNT(*) AS n FROM patient WHERE supprime = 0").fetchone()["n"]
        sejours = connexion.execute(
            "SELECT COUNT(*) AS n FROM sejour WHERE supprime = 0").fetchone()["n"]
    except sqlite3.DatabaseError:
        # Un fichier tronqué s'ouvre sans broncher et casse à la première
        # lecture : c'est le cas d'une copie interrompue.
        return {**refus, "erreur": "Base illisible ou incomplète."}
    finally:
        connexion.close()
    return {
        "lisible": True,
        "erreur": None,
        "patients": patients,
        "sejours": sejours,
        "date": datetime.fromtimestamp(chemin.stat().st_mtime).isoformat(timespec="minutes"),
    }


# --------------------------------------------------------------------------
# Rétention des sauvegardes (27 septembre)
# --------------------------------------------------------------------------

#: Les sauvegardes que le logiciel écrit tout seul, en série : compressées.
MOTIFS_COMPRESSES = ("periodique", "ouverture", "fermeture")

_NOM_SAUVEGARDE = re.compile(r"^rea-(\d{8}-\d{6})-(.+?)\.db(\.gz)?$")


def fichiers_de_sauvegarde() -> list[Path]:
    """Toutes les sauvegardes du poste, compressées ou non."""
    if not config.DOSSIER_SAUVEGARDES.exists():
        return []
    return [
        f for f in config.DOSSIER_SAUVEGARDES.iterdir()
        if f.is_file() and _NOM_SAUVEGARDE.match(f.name)
    ]


def date_sauvegarde(fichier: Path) -> datetime:
    """L'instant de la sauvegarde, lu dans son nom — la date du fichier change
    quand on le recopie sur un autre disque, pas son nom."""
    trouve = _NOM_SAUVEGARDE.match(fichier.name)
    if trouve:
        try:
            return datetime.strptime(trouve.group(1), "%Y%m%d-%H%M%S")
        except ValueError:
            pass
    return datetime.fromtimestamp(fichier.stat().st_mtime)


def _est_un_gel(fichier: Path) -> bool:
    trouve = _NOM_SAUVEGARDE.match(fichier.name)
    return bool(trouve) and trouve.group(2).startswith("gel")


def sauvegardes_a_supprimer(
    fichiers: list[tuple[Path, datetime]], maintenant: datetime
) -> list[Path]:
    """Les sauvegardes en trop, selon une rétention **étagée**.

    Toutes les récentes, puis une par heure, une par jour, une par mois (la
    plus récente de chaque tranche), et plus rien au-delà d'un an. Jamais un
    gel de base, jamais la toute dernière sauvegarde. Les seuils sont dans
    `config.RETENTION_*`.
    """
    a_supprimer: list[Path] = []
    tranches_vues: set[tuple] = set()
    ordonnes = sorted(fichiers, key=lambda paire: paire[1], reverse=True)
    for rang, (fichier, quand) in enumerate(ordonnes):
        if rang == 0 or _est_un_gel(fichier):
            continue
        age = maintenant - quand
        if age < timedelta(hours=config.RETENTION_TOUTES_HEURES):
            continue
        if age < timedelta(hours=config.RETENTION_HORAIRE_HEURES):
            tranche = ("heure", quand.strftime("%Y%m%d%H"))
        elif age < timedelta(days=config.RETENTION_QUOTIDIENNE_JOURS):
            tranche = ("jour", quand.strftime("%Y%m%d"))
        elif age < timedelta(days=31 * config.RETENTION_MENSUELLE_MOIS):
            tranche = ("mois", quand.strftime("%Y%m"))
        else:
            a_supprimer.append(fichier)
            continue
        if tranche in tranches_vues:
            a_supprimer.append(fichier)
        else:
            tranches_vues.add(tranche)
    return a_supprimer


_BASE: Base | None = None


def obtenir_base() -> Base:
    """Connexion partagée pour tout le processus Streamlit."""
    global _BASE
    if _BASE is None:
        _BASE = Base()
        _BASE.sauvegarder(motif="ouverture")
        _BASE.demarrer_sauvegardes_periodiques()
    return _BASE
