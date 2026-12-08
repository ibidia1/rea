# Rapport de vérification — décembre 2026

**Objet** : le logiciel de réanimation tel qu'il est dans `main` après le
retrait de Streamlit (version `2026-12-02.1`, PR #102), plus les corrections
de ce rapport.
**Référentiels** : ISO/IEC/IEEE 29119 (tests), ISO/IEC 20246:2017 (revue de
produits de travail), ISO/IEC/IEEE 24765:2017 (vocabulaire), ISO/IEC/IEEE
12207 (cycle de vie), Google Style Guides (Python, HTML/CSS, JavaScript).
**Date** : 2 décembre 2026.

## Limites de ce rapport — à lire d'abord

* **Pas une certification.** Aucune de ces normes ne se « passe » par un
  rapport : elles décrivent des processus. Ce document dit, pour chacune, ce
  que le dépôt montre, ce qui manque et ce qui a été mesuré.
* **Revue non indépendante.** ISO/IEC 20246 attend des relecteurs autres que
  l'auteur. Ici l'outil qui a écrit l'essentiel du code l'a aussi relu,
  avec des analyseurs automatiques pour contrepoids. Une relecture par un
  second développeur (ou par vous, sur les points cliniques) reste à faire.
* **ISO/IEC/IEEE 12207:2026.** La correspondance ci-dessous suit la liste
  des processus de l'édition **2017**, la seule dont le contenu m'est connu
  en détail. Si l'édition 2026 renomme, fusionne ou ajoute des processus, le
  tableau §4 est à reprendre texte en main.
* Les définitions de GLOSSAIRE.md sont des reformulations, pas des
  citations des normes.

---

## Synthèse

| Domaine | Verdict | En une phrase |
|---|---|---|
| Tests (29119) | **Bon** | 1 602 cas automatisés, 90,8 % des instructions et 81,6 % des branches couvertes ; manque une stratégie écrite et l'intégration continue. |
| Revue de code (20246) | **Bon, 1 défaut corrigé** | Aucune faille trouvée (jeton sur 74/74 routes d'écriture, SQL paramétré, redirections bornées) ; une page 500 corrigée ; 30 fonctions mortes. |
| Terminologie (24765) | **À compléter → fait** | Aucun glossaire ni sigle expliqué à l'écran ; GLOSSAIRE.md créé ; 3 incohérences de vocabulaire relevées. |
| Cycle de vie (12207) | **Partiel** | Exigences, architecture, configuration, transition et exploitation documentées ; manquent gestion des risques, assurance qualité indépendante, validation formelle. |
| Conventions Google | **Écarts assumés** | Lignes à 100 colonnes, docstrings en prose française : écarts cohérents et justifiables ; quelques points à corriger dans le JavaScript. |
| Interface | **Sobre et lisible, deux points lourds** | Les alertes écrasent l'écran infirmier ; la Visite fait 4 500 px de haut. |
| Fonctionnement | **Trois décisions cliniques en attente** | Normes d'alerte non signées, borne de la fièvre, journée 7 h ou 8 h. |

**Trois décisions qui vous reviennent** (aucune n'est technique) :

1. **Signer les normes d'alerte** (`referentiels/normes_surveillance.json`).
   Tant qu'elles ne le sont pas, les alertes partent sur des seuils proposés.
2. **La borne de la fièvre** : la source citée dit « fièvre ≥ 38,3 °C »,
   le code alerte **au-dessus** de 38,3 — à 38,3 pile, rien ne part. Et la
   catégorie du service dit « fébrile au-dessus de 38,5 ». Choisir.
3. **La journée** : 8 h → 8 h sur la pancarte, 7 h → 7 h pour la
   surveillance infirmière. Le relevé de 7 h appartient à deux journées
   selon l'écran.

---

## 1. Tests — ISO/IEC/IEEE 29119

### 1.1 Processus et documentation (parties 2 et 3)

| Attendu | Dans le dépôt | Écart |
|---|---|---|
| Politique et stratégie de test écrites | Implicites : « chaque demande arrive avec ses tests » (historique des PR) | **Pas de stratégie écrite** (quoi tester, à quel niveau, critère d'arrêt). |
| Plan de test par projet | Non | Les PR décrivent les tests ajoutés, sans plan d'ensemble. |
| Spécification des cas de test | Les docstrings des tests disent le *pourquoi* (souvent avec la demande datée du service) | Bonne pratique ; pas de lien systématique aux exigences (voir §4, traçabilité). |
| Exécution et compte rendu | `python -m pytest`, résultat cité dans chaque PR | **Pas d'intégration continue** : rien n'empêche de fusionner sans avoir lancé les tests. |
| Rapport de fin de test | Ce document | — |

### 1.2 Techniques employées (partie 4)

| Technique (29119-4) | Où on la trouve |
|---|---|
| Partition d'équivalence | Doses avec / sans unité connue, dates lisibles / illisibles, rôles autorisés / interdits |
| Valeurs limites | Catégories de température (38,0 et 38,5 inclus), bornes des normes, minuit dans les vacations |
| Tables de décision | Droits par rôle (`tests/test_comptes_roles.py`, `test_essai_de_role.py`) |
| Transitions d'état | Alertes ouverte → signalée → traitée ; prise prévue → donnée / pas donnée ; verrou après inactivité |
| Devinette d'erreurs | **Nouveau** : `tests/test_robustesse_web.py` (voir 1.4) |
| Tests de structure | Couverture mesurée (1.3) |
| Tests statiques / d'architecture | Pas de SQL dans l'interface, pas d'écriture hors transaction, pas de Streamlit, installation Windows |
| Tests de sécurité | Jeton anti-falsification, en-têtes, verrouillage du compte, code oublié |
| Tests de bout en bout | **Nouveau** : `tests/test_pages_web.py` — chaque page, chaque rôle, sur la base de démonstration |

### 1.3 Mesures

| Mesure | Valeur |
|---|---|
| Cas de test | **1 602** (93 fichiers, 1 208 fonctions de test + paramétrages) |
| Durée de la suite | ≈ 2 min 40 s |
| Répartition | unitaires ≈ 410 · intégration (services + SQLite) ≈ 610 · système (HTTP) ≈ 128 · statiques ≈ 60 |
| Couverture des instructions | **90,8 %** (10 230 instructions) |
| Couverture des branches | **81,6 %** (3 414 branches) |

Par couche (instructions / branches) :

| Couche | Instructions | Branches |
|---|---|---|
| `rea/models` (règles métier pures) | 94,6 % | 88,5 % |
| `rea/printing` (feuille imprimée) | 96,4 % | 90,6 % |
| `rea/services` | 93,9 % | 84,5 % |
| `rea/database` | 90,7 % | 82,6 % |
| `rea/web` (socle) | 88,5 % | 78,8 % |
| `rea/web/modules` (écrans) | 89,7 % | 76,0 % |

Les moins couverts : `services/croisements.py` (73 %), routes de
`connexion`, `identite`, `evolution` (74 %), `actes` (77 %). `outils/administrateur.py`
affiche 0 % parce que ses tests le lancent dans un processus séparé, que la
mesure ne suit pas — il **est** testé (`tests/test_outil_administrateur.py`).
`outils/test_de_charge.py` n'est pas testé (outil ponctuel).

Pour reproduire :

```bash
python -m pip install coverage
python -m coverage run --branch --source=rea,outils -m pytest -q
python -m coverage report --sort=cover
```

### 1.4 Défauts trouvés par la vérification

Le test de robustesse lit toutes les routes dans les routeurs eux-mêmes et
leur envoie des valeurs invalides (vide, texte, négatif, démesuré, date
impossible, heure hors cadran, balise, 300 caractères), sous trois rôles.
Une route peut refuser ou renvoyer ailleurs ; elle ne doit jamais répondre
500. Une route ajoutée demain sera testée sans qu'on y pense.

| N° | Défaut | Gravité | État |
|---|---|---|---|
| D1 | Un code de protocole ou un nom de fichier de règles de plus de ~250 caractères faisait une **erreur 500** (« nom de fichier trop long ») dans Administration → Protocoles et → Règles. | Mineure (signataires seulement, aucune donnée perdue) | **Corrigé** : identifiant limité à 60 caractères (`vue.slug`). |
| D2 | Borne de la fièvre : la source de la norme dit « ≥ 38,3 °C », le code compare « > 38,3 ». | **À décider** (clinique) | Ouvert — décision 2 de la synthèse. |
| D3 | Les dossiers `protocoles/` et `regles/` sont fixés dans le code, hors de `REA_DIR` : un test qui oublie de les isoler écrit dans le dépôt (c'est arrivé pendant cette vérification, nettoyé). | Mineure | Ouvert — le test de robustesse les isole ; à généraliser dans `conftest.py`. |

Aucune autre réponse 500 sur plus d'un millier de requêtes invalides par rôle.

---

## 2. Revue de code — ISO/IEC 20246

### 2.1 Organisation de la revue

| Étape 20246 | Ici |
|---|---|
| Type | Revue technique outillée, ciblée sur le risque (sécurité, données cliniques, écritures) |
| Planification | Objectifs : sécurité des routes, intégrité des écritures, code mort après le retrait de Streamlit, conformité aux conventions |
| Revue individuelle | Lecture des points sensibles + analyseurs : `ruff`, `pylint` 3.3, `bandit` 1.8 (sécurité), `vulture` 2.14 (code mort), audit dynamique des routes |
| Analyse des anomalies | Chaque alerte d'outil vérifiée à la main : faux positif ou défaut |
| Correction et compte rendu | Corrections dans la même PR que ce rapport ; le reste en §8 |

### 2.2 Sécurité

| Vérification | Résultat |
|---|---|
| Jeton anti-falsification (CSRF) sur les routes d'écriture | **74 / 74** (vérifié en parcourant les dépendances de chaque route) |
| Droit exigé | Toutes les routes cliniques et d'administration ; les exceptions (connexion, verrou, code oublié, fin d'essai, conduite d'alerte) vérifient leurs droits dans le corps de la fonction — relues une à une |
| Injection SQL (`bandit` B608, 14 alertes) | **Faux positifs** : noms de tables et de colonnes tous issus du code, valeurs toujours paramétrées (`?`). Aucun dictionnaire de formulaire n'est passé tel quel à une écriture. |
| Redirection ouverte | Toutes les adresses de retour sont bornées au site (`/…`, jamais `//…`) |
| Chemin de fichier | Identifiants de fichier passés par `slug` (pas de `../`) ; protocoles existants vérifiés contre la liste |
| En-têtes | CSP sans script en ligne, `nosniff`, `Referrer-Policy`, `no-store` sur les pages patient, cookie `SameSite=strict` |
| Code d'accès | Haché (PBKDF2-SHA256, sel), comparé à temps constant ; blocage après essais ratés (en mémoire : remis à zéro au redémarrage du serveur) |
| **Transport** | **HTTP en clair sur le Wi-Fi** : les codes d'accès circulent lisibles. Déjà noté dans FEUILLE_DE_ROUTE.md (souhaitable n° 4) ; toujours ouvert. |
| Hors connexion | La file du téléphone (`localStorage`) garde l'adresse du séjour, le libellé de la prise (« Imipénème 1 g · 14:00 ») et le jeton de session — **pas** de nom de patient. Acceptable. |

### 2.3 Anomalies de la revue

| N° | Anomalie | Classe | Suite |
|---|---|---|---|
| R1 | Import inutile (`Form`) dans `actes/routes.py` | Défaut mineur | **Corrigé** |
| R2 | En-tête de `rea.js` : « le seul script… copier un texte » — il fait aussi verrou, battement et file hors connexion | Documentation | **Corrigé** |
| R3 | **30 fonctions jamais appelées** par le code de production (ex. `temperature.abrege`, `prescriptions.lignes_echues`, `sejours.interventions_du_sejour`, `dispositifs.duree_epuration_jours`). Vérifié : aucune ne servait à l'ancienne interface — ce n'est pas une fonction perdue à la migration, c'est du code écrit d'avance ou orphelin. 14 sont testées sans être utilisées. | Maintenabilité | À trier : supprimer ou brancher (liste : `python -m vulture rea outils --min-confidence 60`) |
| R4 | Docstrings « repris de `rea/ui/…` » | Documentation | Expliqué dans `rea/web/__init__.py` et ARCHITECTURE.md : ces chemins sont sur la branche `streamlit` |
| R5 | `pylint` signale 14 « objet non indiçable » et 3 « dépaquetage déséquilibré » | — | **Faux positifs** (variables déjà contrôlées non nulles, `statistics.quantiles`) |
| R6 | Fonctions à plus de 5 arguments (62), plus de 15 variables locales (39) | Complexité | Surtout les routes FastAPI (un paramètre par champ) : acceptable |
| R7 | `zip()` sans `strict=` (13) | — | Paires consécutives voulues ; aucun cas de longueurs différentes |

---

## 3. Terminologie — ISO/IEC/IEEE 24765

Constat : aucun glossaire, aucun sigle expliqué à l'écran (zéro `<abbr>`),
alors que l'interface en affiche une soixantaine (KTA, EER, PDP, KTSP, DVE,
RASS, IGS II…).

Fait : **GLOSSAIRE.md** — les termes de génie logiciel employés dans la
documentation, alignés sur 24765 (erreur / défaut / défaillance,
vérification / validation, traçabilité, référence de configuration…), les
mots du domaine qui ont un sens précis dans le code (séjour, relevé, alerte,
conduite, journée de pancarte, vacation, forçage, signé), et les sigles
cliniques, statistiques et techniques.

Incohérences relevées (détail dans GLOSSAIRE.md §3) : deux définitions de
la fièvre ; « PSE » et « seringue électrique » pour le même bloc ; deux
journées (7 h et 8 h). Les sigles sont employés de façon constante (« IGS
II » partout, « SpO₂ » partout).

---

## 4. Cycle de vie — ISO/IEC/IEEE 12207

(Liste des processus de l'édition 2017 — voir « Limites ».)

| Groupe / processus | Preuve dans le dépôt | Écart |
|---|---|---|
| **Accord** (acquisition, fourniture) | Demandes du service, datées, dans SPEC.md et les PR | Informel — suffisant pour un logiciel interne |
| **Organisation** — modèle de cycle de vie | Phases et blocs (FEUILLE_DE_ROUTE.md, ARCHITECTURE.md) | — |
| — infrastructure | `installer.bat`, lanceurs, `requirements.txt` épinglé | — |
| — gestion de la qualité | Tests, règles d'architecture testées | **Pas de politique qualité écrite** |
| — connaissances | GUIDE_UTILISATION.md, docstrings explicatives | — |
| **Gestion technique** — planification | FEUILLE_DE_ROUTE.md (priorisation) | — |
| — évaluation et pilotage | Une PR par demande, fusionnée après tests | Pas d'indicateurs suivis dans le temps |
| — décisions | « Décisions prises » dans le journal des versions de SPEC.md | Dispersées dans le journal : pas de liste unique |
| — **risques** | Dispersés (audit de septembre, notes de sécurité) | **Pas de registre des risques**, ni d'analyse du risque clinique (une alerte qui ne part pas, une dose mal lue) |
| — configuration | Git, une branche par demande, `VERSION`, journal des versions, branche `streamlit` | `VERSION` tenu à la main ; **pas d'étiquettes Git** sur les livraisons |
| — information | 7 documents .md tenus à jour | — |
| — mesure | Ce rapport (première mesure de couverture) | À répéter à chaque livraison |
| — **assurance qualité** | — | **Pas de contrôle indépendant** ; pas d'intégration continue |
| **Technique** — analyse de mission, besoins des parties prenantes | SPEC.md §1, demandes datées des médecins et infirmiers | — |
| — exigences | SPEC.md (52 paragraphes numérotés) | Exigences non identifiées une par une |
| — architecture, conception | ARCHITECTURE.md, six couches testées | — |
| — réalisation, intégration | Code, tests d'intégration et de bout en bout | — |
| — **vérification** | 1 602 tests, ce rapport | Traçabilité partielle : 28 fichiers de test citent un § de SPEC, sur 15 paragraphes distincts |
| — transition | INSTALLATION.md, installateur, base de démonstration | QR et téléphone pas encore éprouvés sur un vrai appareil |
| — **validation** | Essais du service (septembre) | **Référentiels non signés** (normes de surveillance, bornes des bilans, IGS II) ; pas de recette écrite par les utilisateurs |
| — exploitation | GUIDE_UTILISATION.md, sauvegardes automatiques | Pas de journal des erreurs consultable par l'administrateur |
| — maintenance | Journal des versions, PR, sauvegarde / restauration | — |
| — retrait | Retrait de Streamlit conservé sur branche | **Pas de règle de conservation / archivage** des données patient |

**Remarque réglementaire.** Un logiciel qui aide à prescrire et qui alerte
sur des constantes peut relever, selon le pays et l'usage, de la
réglementation des **dispositifs médicaux** (logiciel : IEC 62304 ; risques :
ISO 14971). Je ne connais pas la position tunisienne précise : à vérifier
auprès de la direction de l'hôpital avant un usage au-delà du service.

---

## 5. Conventions — Google Style Guides

### Python

| Règle Google | État | Commentaire |
|---|---|---|
| Lignes ≤ 80 colonnes | **Écart assumé** : le dépôt travaille à 100 (1 672 lignes > 80, 115 > 100) | Identifiants français longs ; 100 est cohérent dans tout le dépôt. Corriger les 115 lignes > 100. |
| Docstrings avec sections `Args:` / `Returns:` | **Écart assumé** : prose française qui dit le *pourquoi* | Plus utile ici que des sections ; 288 fonctions sans docstring, surtout des routes et petites aides. |
| Importer des modules, pas des noms | Majoritairement respecté (`from rea.services import alertes`) | Exceptions courantes pour `fastapi` et `typing`, admises par l'usage |
| Nommage `snake_case`, constantes en majuscules | Respecté | Une fonction `_mL` (unité), 71 variables d'une lettre `l` (à renommer `ligne`) |
| Pas de `global` | 1 cas (`database._BASE`, singleton de connexion) | Justifié et commenté |
| Annotations de type | Présentes sur les signatures publiques | — |
| Exceptions précises | 1 `except Exception` (export d'un référentiel illisible) | Acceptable, commenté |
| Note `pylint` (réglages proches de ceux de Google, lignes à 80) | **7,65 / 10** | Dominée par la longueur de ligne et les docstrings manquantes |

### HTML / CSS

| Règle | État |
|---|---|
| Balises et attributs en minuscules, guillemets doubles | Respecté (3 attributs entre guillemets simples) |
| Pas de `type` sur `<script>` / `<style>` | Respecté |
| `alt` sur les images | Respecté |
| Séparer structure et présentation | 2 attributs `style=` seulement |
| CSS : couleurs en variables, hex en minuscules | Variables `:root` ; 3 hex en majuscules |
| CSS : pas d'`!important`, pas de sélecteur d'id | 1 et 1 |
| Indentation 2 espaces | Respecté |

### JavaScript

| Règle | État |
|---|---|
| `const` / `let`, jamais `var` | Respecté (51 `const`, 5 `let`) |
| Égalité stricte | Respectée |
| Guillemets simples | **Écart** : guillemets doubles (cohérent avec Python et le HTML du dépôt) |
| Accolades sur tout bloc de contrôle | **Écart** : `if (!x) return;` sur une ligne |
| JSDoc sur les fonctions | **Absent** |
| Lignes ≤ 80 | 26 lignes au-delà |

---

## 6. Critique de l'interface

Vue sur la base de démonstration, au poste (1 440 px) et au téléphone
(390 px).

**Ce qui marche.** Interface sobre, une seule couleur d'alarme toujours
accompagnée d'un texte, chiffres en police à chasse fixe alignés, dates
explicites (« 08:00 · 02/12 »), norme et tendance à côté de chaque valeur,
retour à la page après chaque enregistrement, téléphone utilisable d'une
main avec de grandes cibles.

**À améliorer, par ordre d'importance :**

1. **Les alertes écrasent l'écran infirmier.** Au téléphone, sur « À
   donner », les 9 alertes ouvertes passent avant les traitements, chacune
   en carte de ≈ 330 px avec sa liste déroulante : trois écrans à faire
   défiler avant la première dose. Proposition : une ligne par alerte
   (valeur, heure, bouton « Traiter » qui déplie), regroupées par
   constante ; l'onglet « À donner » d'abord, avec un compteur rouge sur un
   onglet « Alertes ».
2. **Le bandeau rouge « 9 relevés hors norme » sur toutes les pages**, y
   compris Recherche et Administration, et sur des normes non signées :
   risque de lassitude d'alarme (on finit par ne plus le voir). Le montrer
   sur les pages cliniques seulement, avec un lien vers la liste ; et tant
   que les normes ne sont pas signées, le dire dans le bandeau.
3. **Les alertes de la veille** (12:00 · 01/12) restent dans la liste de
   l'équipe du matin. Décider qui les reprend à la relève : le surveillant,
   le médecin, ou l'infirmier de la vacation suivante.
4. **La Visite fait 4 500 px de haut.** La grille de surveillance est tout
   en bas, la colonne de droite (explorations, avis) est trois fois plus
   longue que celle de gauche. Proposition : une barre d'ancres en haut
   (Traitements · État du jour · Biologie · Surveillance · Évolution),
   explorations et avis repliés au-delà des 3 derniers jours, et la grille
   horaire réduite aux heures renseignées.
5. **Tableau des lits** : les 10 lits libres prennent les deux tiers de la
   place ; les lits occupés n'en disent pas assez. Lits libres en petites
   pastilles ; carte du lit occupé avec amines (oui/non), mode
   ventilatoire, alertes ouvertes, état de la pancarte.
6. **En-tête du patient** : allergies, dispositifs et rappels sur trois
   lignes de pastilles. Allergies seules en première ligne ; « 8
   dispositifs » replié.
7. **Sigles sans explication** (KTA, PDP, KTSP, « int R » pour les
   pupilles…) : un `<abbr title="…">` sur chaque sigle, et « int R » écrit
   « intermédiaire, réactive ».
8. **Au téléphone**, nom de l'utilisateur et deux boutons occupent deux
   lignes d'en-tête, plus deux bandeaux : un quart de l'écran avant le
   patient. Regrouper « Verrouiller » et « Se déconnecter » dans un menu.

## 7. Critique du fonctionnement

1. **Normes non signées** : les alertes tournent sur des seuils proposés.
   Avant un usage réel, un senior signe `normes_surveillance.json` (et les
   bornes des bilans, le barème IGS II, déjà en attente depuis septembre).
2. **Fièvre** : décider la borne (≥ ou > 38,3) et si l'alerte doit suivre
   la catégorie du service (> 38,5).
3. **Journée 7 h / 8 h** : une seule journée pour tout le logiciel, ou dire
   clairement à l'écran laquelle s'applique.
4. **HTTP en clair** : certificat local (uvicorn sait servir en HTTPS) ou
   Wi-Fi du service isolé et chiffré.
5. **Un seul PC serveur** : panne du disque = perte de tout, sauvegardes
   comprises si elles sont sur le même disque. Copie quotidienne sur un
   second support (clé USB, autre poste).
6. **Saisie hors connexion limitée** aux prises et prélèvements : un relevé
   de constantes saisi pendant une coupure Wi-Fi est perdu. L'étendre, ou au
   moins garder le formulaire rempli et l'annoncer.
7. **Erreurs invisibles** : une erreur du serveur ne laisse de trace que
   dans la console du PC. Un journal des erreurs consultable dans
   Administration permettrait de les voir.
8. **Blocage du compte en mémoire** : un redémarrage du serveur remet les
   compteurs d'essais à zéro. Acceptable sur le réseau du service.
9. **Performances** : 8 à 65 ms par page sur la base de démonstration
   (40 séjours) ; la Recherche à trois ans d'historique reste à mesurer
   (`outils/test_de_charge.py`).

---

## 8. Plan d'action

| Priorité | Action | Qui | État au 8 décembre 2026 |
|---|---|---|---|
| 1 | Signer les normes de surveillance ; trancher la fièvre et la journée | Senior | **À faire** |
| 2 | Compacter les alertes au poste infirmier ; bandeau limité aux pages cliniques | Développement | Fait (PR #106) |
| 3 | Intégration continue (GitHub Actions : la suite à chaque PR) | Développement | Fait (PR #113) ; bloquer la fusion si rouge se règle dans GitHub (protection de `main`) |
| 4 | HTTPS local ; copie quotidienne des sauvegardes hors du PC serveur | Développement + informatique de l'hôpital | Fait côté logiciel (PR #108, #109) ; reste à poser le certificat et brancher la clé |
| 5 | Registre des risques cliniques | Senior + développement | Proposition écrite (REGISTRE_DES_RISQUES.md) ; **à signer** |
| 6 | Barre d'ancres de la Visite ; `<abbr>` sur les sigles | Développement | Fait (PR #107) |
| 7 | Trier les fonctions mortes ; renommer les variables `l` ; lignes > 100 | Développement | 14 fonctions retirées (aucun appel, aucun test) ; les 16 autres sont testées et gardées ; variables et lignes : non fait (risque > bénéfice) |
| 8 | Étiquette Git à chaque livraison | Développement | Prêt : `VERSION` à jour à chaque livraison ; l'étiquette `v2026-12-08.2` est à poser depuis un poste qui a le droit de pousser des étiquettes (`git tag v2026-12-08.2 && git push origin v2026-12-08.2`) — la session de développement ne l'a pas |
| 9 | Recette écrite par un infirmier et un médecin sur un vrai téléphone | Service | **À faire** |

Faits aussi, hors du plan : relevés gardés hors connexion (PR #110),
annulation d'une sortie et règles/protocoles hors du programme (PR #111),
tableau des lits compact (PR #112), journal des erreurs (PR #108).

## Annexe — reproduire les mesures

```bash
python -m pytest -q                                   # la suite
python -m coverage run --branch --source=rea,outils -m pytest -q && python -m coverage report
ruff check rea outils --select E,W,F,B,N,UP,SIM --line-length 100
python -m pylint rea --max-line-length=80             # lignes à 80, comme Google
python -m bandit -r rea outils                        # sécurité
python -m vulture rea outils --min-confidence 60      # code mort
```
