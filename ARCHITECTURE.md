# Architecture — la nouvelle interface web

Décision du 30 novembre 2026 : l'interface Streamlit est remplacée, écran
par écran, par une application **FastAPI + gabarits HTML + HTMX**. Le cœur du
logiciel — calculs, services, impression, référentiels, base — ne change pas.

## Pourquoi quitter Streamlit

Ce qu'on a rencontré, pas ce qu'on suppose :

* **Tout l'écran est recalculé à chaque clic** : la Visite et l'IGS II
  attendent derrière chaque bouton.
* **Le style dépend des noms internes de Streamlit** (`data-testid`) : la
  couleur des voies a fui sur tous les sélecteurs, la flèche de la barre
  latérale a disparu ; chaque version peut en casser d'autres.
* **Un champ qui reçoit une valeur inattendue emporte tout l'écran**
  (`rea/ui/champs.py` existe pour cela).
* **Le téléphone de l'infirmier passe par des contournements** (cibles de
  44 px forcées), et un poste ne voit pas ce qu'un autre vient d'écrire.
* **Les écrans se testent mal** : la logique est restée dans les écrans
  (9 500 lignes, plus que les services), et le simulateur de Streamlit ne sait
  pas cliquer sur tout.

## Pourquoi FastAPI + HTMX, et pas React

* **Une seule langue, Python** : les règles de soin restent à un seul
  endroit, testées par une seule suite. React aurait demandé une API, puis
  une application TypeScript qui la consomme, avec le risque de recopier les
  règles (compteurs J, validations) côté écran.
* **Rien à compiler, rien à télécharger** : HTMX est un fichier de 50 ko livré
  avec le logiciel (`rea/web/static/`), les polices aussi. Le poste n'a besoin
  que de Python, comme aujourd'hui.
* **Le wifi du service est fiable** : la seule raison de préférer React —
  saisir sur un téléphone sans réseau — ne s'applique pas.
* **Les pages se mettent à jour par morceaux** (HTMX) : cocher, enregistrer,
  arrêter une ligne ne recharge que ce qui change.

## Organisation

```text
rea/
├── models/        calculs purs (inchangé)
├── services/      règles et écritures, une transaction par geste (inchangé)
├── printing/      la feuille imprimée (inchangé)
├── database/      la base et son journal (SQLite ; PostgreSQL plus tard)
├── (ui/)          l'ancienne interface Streamlit — retirée le 2 décembre 2026,
│                  conservée sur la branche « streamlit » du dépôt
└── web/           la nouvelle interface
    ├── app.py         montage : sessions, sécurité, modules
    ├── session.py     qui est connecté, ses droits, le jeton anti-falsification
    ├── gabarits.py    les gabarits HTML et leurs filtres (dates, nombres)
    ├── templates/     la page commune (en-tête, menu)
    ├── static/        CSS, HTMX
    └── modules/       UN DOSSIER PAR DOMAINE
        ├── connexion/   ouvrir et fermer une session
        ├── lits/        le tableau des lits
        ├── dossier/     l'en-tête du patient, commun à ses onglets
        └── prescrit/    la pancarte : lecture, préparation, impression
```

Un module = ses routes (`routes.py`), ce qu'il prépare pour l'écran
(`vue.py`, sans HTML), ses gabarits (`templates/`), ses tests
(`tests/web/`). Il appelle les services ; il n'écrit jamais en base lui-même
et ne contient aucune règle de soin. Ajouter un écran, c'est ajouter un
module et l'inscrire dans `app.py`.

## Base de données

SQLite reste la base tant que le logiciel tourne sur le PC du service : elle
tient sans peine douze lits et quelques postes. PostgreSQL deviendra utile en
phase 2, quand plusieurs téléphones écriront en même temps, ou si le logiciel
part sur un serveur de l'hôpital. La bascule se fera dans `rea/database/`
seul : les services passent tous par `Base` et n'écrivent presque aucun SQL
propre à SQLite.

Les calculs longs faits sur un séjour (IGS II, courbe du SOFA) sont rangés
dans un carnet tenu par la base (`Base.memoire`, `Base.ranger`). Toute
écriture laisse une trace au journal : le carnet s'en sert pour oublier les
séjours touchés, et seulement eux. Un calcul qui y est rangé ne doit dépendre
que des lignes de son séjour et de son patient.

## Sécurité

* Session signée dans un cookie (`HttpOnly`, `SameSite=Strict`), clé tirée
  au hasard et gardée dans le dossier du service (`.cle_session_web`), hors de
  `donnees/`.
* Le compte est **relu en base à chaque requête** : un compte désactivé ou
  dont le rôle change perd ses droits tout de suite.
* Tout formulaire porte un jeton anti-falsification, vérifié côté serveur.
* Les droits sont vérifiés par chaque route, pas seulement par le menu.
* En-têtes de sécurité : pas d'intégration dans un cadre, pas de script venu
  d'ailleurs.

## Phases

**Phase 1 — le médecin et la pancarte imprimée** (faite)

1. Fondations : connexion, tableau des lits, pancarte en lecture,
   préparation, validation et impression. *Fait.*
2. Prescrire : ajouter, modifier, arrêter une ligne ; protocoles proposés
   à l'admission et dans l'évolution. *Fait.*
3. Le dossier : admission, identité et antécédents, dispositifs et actes,
   bilans et explorations, avis, transfusions, évolution, sortie. *Fait.*
4. Visite, recherche, administration et comptes ; tableau de bord du
   service (synoptique, traitements à revoir, dispositifs anciens). *Fait.*

**Phase 2 — la surveillance numérique**, avec ce que NéoParcours a appris
(Dossier de construction, §12 et §13) :

1. Poste infirmier sur téléphone : mes malades triés par prochaine tâche,
   « À faire » sur trois heures avec les retards en tête, prises et
   prélèvements notés par des gestes qui nomment l'état voulu (un double
   appui ne défait rien), non-donné avec motif, rattrapage de la vacation
   précédente, page du lit (`/lit/N`), verrouillage après dix minutes sans
   geste. *Fait.*
2. Surveillance horaire : relevé sur téléphone (constantes, recueils,
   drains, pupilles) avec la norme et la dernière valeur à côté de chaque
   case ; grille de lecture du médecin (onglet « Surveillance ») ; une
   valeur hors norme (`referentiels/normes_surveillance.json`, à faire
   signer) ouvre une alerte qui ne se ferme que par la conduite tenue,
   notée pour le relevé entier ; bandeau sur toutes les pages tant qu'il en
   reste. *Fait.*
3. Écran du surveillant (ce qui ne peut pas attendre : malades sans
   infirmier, retards du poste, non-donnés à traiter, relevés hors norme ;
   qui s'occupe de qui, avec le téléphone ; nouveautés du prescrit ;
   médicaments à demander). Écrans rafraîchis toutes les 20 s quand ils
   sont visibles, jamais pendant une saisie, 204 si rien n'a bougé.
   « Donné » et « Pas donné » gardés dans le téléphone quand le Wi-Fi coupe,
   envoyés au retour avec l'heure du geste, sans double compte ni
   écrasement ; écart d'horloge signalé. Planche d'étiquettes QR des lits
   (`segno`). *Fait.*

**Retrait de Streamlit** (2 décembre 2026) : `rea/ui/`, `rea_app.py` et
`.streamlit/` ne sont plus dans `main`. L'état d'avant le retrait — les deux
interfaces côte à côte — est conservé sur la branche `streamlit` du dépôt ;
les docstrings qui disent « repris de `rea/ui/…` » renvoient à cette
branche. Les lanceurs du Bureau démarrent `python -m rea.web` sur le port
8501, celui de l'ancienne interface : raccourcis et marque-pages restent
valables.

**Phase 3 — finitions** (décembre 2026), le plan d'action de
VERIFICATION.md : alertes compactes au poste ; bandeau limité aux pages de
soin ; barre de liens de la Visite ; sigles (`rea/web/sigles.py`, page
`/sigles`) ; relevés hors connexion ; copie des sauvegardes hors du poste
(`services/copie_externe.py`, rappel `Base.apres_sauvegarde`) ; journal des
erreurs (`services/erreurs.py`) ; HTTPS optionnel (`rea/web/https.py`) ;
annulation d'une sortie ; règles et protocoles locaux (`rea/locaux.py`) ;
intégration continue (`.github/workflows/tests.yml`) ; carnet des calculs de
la Recherche (`Base.memoire`). *Fait.*

Reste : PostgreSQL si plusieurs postes écrivent beaucoup en même temps.

Pendant la transition (octobre – décembre 2026), les deux interfaces
tournaient sur la même base : l'ancienne sur le port 8501, la nouvelle sur
le 8502. Depuis le retrait, `python -m rea.web` écoute sur le port de
`REA_PORT` (8501 par défaut), ou de `REA_PORT_WEB` s'il est posé.
