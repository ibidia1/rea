# Glossaire

Deux parties : les mots du **génie logiciel** employés dans la documentation
et les revues, alignés sur le vocabulaire de l'ISO/IEC/IEEE 24765:2017
(*Systems and software engineering — Vocabulary*) ; puis les **sigles** que
le logiciel affiche ou écrit dans son code. Les définitions sont des
reformulations courtes, pas des citations de la norme.

Règle pour la suite : un sigle nouveau entre ici **et** dans
`referentiels/sigles.json` **avant** d'apparaître à l'écran — le logiciel
l'explique alors tout seul ; un même objet garde un seul nom (voir
« Incohérences relevées »).

---

## 1. Termes de génie logiciel (ISO/IEC/IEEE 24765)

| Terme employé ici | Terme ISO 24765 | Sens retenu dans ce dépôt |
|---|---|---|
| Erreur | *error* | L'action humaine qui produit un résultat faux (une borne mal recopiée). |
| Défaut | *defect*, *fault* | L'imperfection dans le code ou un document, qui reste là tant qu'on ne la corrige pas (`<` au lieu de `<=`). |
| Défaillance | *failure* | Le moment où le logiciel ne rend pas le service attendu (page 500, alerte qui ne part pas). Un défaut ne produit une défaillance que si on passe dessus. |
| Anomalie | *anomaly* | Tout écart constaté, avant de savoir si c'est un défaut. Ce que liste un rapport de revue. |
| Exigence | *requirement* | Ce que le logiciel doit faire ou respecter. Ici : SPEC.md, numérotée par paragraphe (§). |
| Vérification | *verification* | Montrer que le produit respecte ses exigences écrites (« a-t-on bien construit le produit ? ») : tests, revues, analyse statique. |
| Validation | *validation* | Montrer qu'il convient à l'usage réel (« a-t-on construit le bon produit ? ») : essai dans le service, signature des référentiels par un senior. |
| Revue | *review* | Examen d'un produit de travail par d'autres que son auteur (ISO/IEC 20246 en décrit les types : informelle, relecture guidée, revue technique, inspection). |
| Cas de test | *test case* | Entrées, conditions et résultat attendu pour un comportement. Ici : une fonction `test_…` (ou une ligne d'un `parametrize`). |
| Jeu de tests | *test suite* | L'ensemble des cas de test exécutés ensemble : `python -m pytest`. |
| Couverture | *coverage* | Proportion du code exercée par les tests : par instruction (*statement*) ou par branche (*branch / decision*). |
| Test de régression | *regression testing* | Rejouer les tests après une modification pour vérifier qu'elle n'a rien cassé ailleurs. |
| Robustesse | *robustness* | Capacité à fonctionner correctement face à des entrées invalides. Voir `tests/test_robustesse_web.py`. |
| Valeur limite | *boundary value* | La valeur à la frontière d'une classe d'entrées (38,0 °C, 38,5 °C), là où se cachent les défauts. |
| Traçabilité | *traceability* | Le lien vérifiable entre une exigence, le code qui la réalise et le test qui la prouve. |
| Piste d'audit | *audit trail* | La trace chronologique de qui a fait quoi : la table `journal`. |
| Élément de configuration | *configuration item* | Ce qui est versionné et livré ensemble : code, référentiels, protocoles, règles, gabarits. |
| Référence (de configuration) | *baseline* | Un état figé et identifié du dépôt : un commit de `main`, une version de `VERSION`. |
| Livraison | *release* | Une version mise entre les mains du service (fichier `VERSION`, journal des versions de SPEC.md). |
| Code mort | *dead code* | Du code que rien n'appelle plus. |
| Maintenabilité | *maintainability* | La facilité à modifier le logiciel sans le casser. |
| Partie prenante | *stakeholder* | Qui a un intérêt dans le logiciel : médecins, infirmiers, surveillant, administrateur, patients. |
| Cycle de vie | *life cycle* | Les étapes du logiciel de sa conception à son retrait (ISO/IEC/IEEE 12207). |

### Mots du domaine qui ont un sens précis dans le code

| Mot | Sens |
|---|---|
| Séjour | Une hospitalisation : de l'admission à la sortie. Un patient peut en avoir plusieurs. |
| Jour d'hospitalisation (J1, J2…) | J1 est le jour de l'admission. |
| Journée de pancarte | De **8 h** à 8 h le lendemain : la feuille imprimée. |
| Journée infirmière, vacation | De **7 h** à 7 h ; trois vacations : matin 7–13 h, après-midi 13–19 h, nuit 19–7 h. |
| Relevé | Les constantes notées à une heure donnée de la surveillance horaire. |
| Norme | Les bornes d'alerte d'une constante (`referentiels/normes_surveillance.json`). Ce n'est pas un objectif thérapeutique. |
| Alerte | Une valeur hors norme. *Ouverte* → *signalée* (l'infirmier a prévenu le médecin) → *traitée* (conduite nommée). |
| Conduite | Le geste qui ferme une alerte, choisi dans `conduites_alerte.json`. |
| Prise | Une administration prévue d'une ligne de prescription à une heure ; *donnée* ou *pas donnée* (avec un motif). |
| Forçage | Enregistrer malgré un contrôle de cohérence « impossible », après confirmation ; journalisé. |
| Signé (référentiel, protocole) | `valide` coché **et** `signe_par` rempli. Sinon : brouillon, ignoré ou signalé comme proposé. |
| Essai de rôle | L'administrateur voit l'application avec les droits d'un autre rôle, sans en changer. |
| Apyrétique / subfébrile / fébrile | T < 38,0 °C / 38,0 ≤ T ≤ 38,5 °C / T > 38,5 °C (`referentiels/temperature.json`). |

---

## 2. Sigles

### Cliniques

| Sigle | Développé |
|---|---|
| AI | Aide inspiratoire (ventilation) |
| ALR | Anesthésie locorégionale |
| ATC | Classification anatomique, thérapeutique et chimique (OMS) |
| AVC / AVP | Accident vasculaire cérébral / accident de la voie publique |
| BLSE | Bêta-lactamase à spectre étendu |
| BPCO | Bronchopneumopathie chronique obstructive |
| CGR / CUP / PFC | Concentré de globules rouges / concentré unitaire plaquettaire / plasma frais congelé |
| CIM-10 | Classification internationale des maladies, 10ᵉ révision |
| CRP / PCT | Protéine C réactive / procalcitonine |
| CVVHDF | Hémodiafiltration veino-veineuse continue |
| DCI | Dénomination commune internationale |
| DDD / DOT | Dose définie journalière / jours de traitement (*days of therapy*) |
| DMI | Dossier médical informatisé de l'hôpital |
| DTC | Doppler transcrânien |
| DVE | Dérivation ventriculaire externe |
| ECBU | Examen cytobactériologique des urines |
| ECDC | Centre européen de prévention et de contrôle des maladies |
| ECG / ETT / TDM | Électrocardiogramme / échographie transthoracique / tomodensitométrie |
| EER | Épuration extrarénale |
| FC / FR | Fréquence cardiaque / fréquence respiratoire |
| FEVG | Fraction d'éjection du ventricule gauche |
| FiO₂, PaO₂, PaCO₂, P/F | Fraction inspirée d'O₂, pressions artérielles en O₂ et CO₂, rapport PaO₂/FiO₂ |
| GDS | Gaz du sang |
| HBPM | Héparine de bas poids moléculaire |
| HCO₃⁻ | Bicarbonates |
| IGS II | Indice de gravité simplifié II |
| INR / TP / TCA | Rapport normalisé international / taux de prothrombine / temps de céphaline activée |
| IRA | Insuffisance rénale aiguë |
| IV / SC / PO | Intraveineux / sous-cutané / *per os* |
| JI D, JI G | Jugulaire interne droite, gauche |
| KDIGO | *Kidney Disease: Improving Global Outcomes* (classification de l'IRA) |
| KT central, KTA | Cathéter veineux central, cathéter artériel |
| KTSP | Cathéter sus-pubien |
| LOINC | Codes internationaux des examens de biologie |
| NFS | Numération formule sanguine |
| PA, PAS, PAD, PAM | Pression artérielle ; systolique, diastolique, moyenne (PAM = (PAS + 2 × PAD) / 3) |
| PAVM | Pneumopathie acquise sous ventilation mécanique |
| PDP | Prélèvement distal protégé |
| PEP | Pression expiratoire positive |
| PICC | Cathéter central inséré par voie périphérique |
| PSE | Pousse-seringue électrique (affiché aussi « seringue électrique ») |
| RASS | *Richmond Agitation-Sedation Scale* |
| SDRA | Syndrome de détresse respiratoire aiguë |
| SNG | Sonde nasogastrique |
| SOFA | *Sequential Organ Failure Assessment* |
| SpO₂ / SaO₂ | Saturation pulsée / artérielle en oxygène |
| T° | Température |
| VAC, VS-AI | Ventilation assistée contrôlée, ventilation spontanée avec aide inspiratoire |
| VVP | Voie veineuse périphérique |

### Statistiques (Recherche)

| Sigle | Développé |
|---|---|
| IC95 | Intervalle de confiance à 95 % |
| IQR | Écart interquartile |
| ROC | Courbe *receiver operating characteristic* |
| SMR | Rapport standardisé de mortalité (observés / attendus) |
| STROBE | Recommandations de rédaction des études observationnelles |

### Techniques

| Sigle | Développé |
|---|---|
| CSP | *Content Security Policy* : le navigateur n'exécute que les scripts servis par l'application |
| CSRF | Falsification de requête inter-sites ; parée par le jeton `csrf` de chaque formulaire |
| HTMX | Bibliothèque qui remplace une partie de page sans tout recharger |
| HTTP(S) | Protocole du Web (S : chiffré) |
| PRG | *Post/Redirect/Get* : après un enregistrement, la page se recharge sans renvoyer le formulaire |
| QR | Code-barres carré (adresse du poste pour les téléphones) |
| SQL, SQLite | Langage des bases de données ; le moteur de base, un seul fichier `donnees/rea.db` |
| WAL | *Write-Ahead Logging* : mode de SQLite qui laisse lire pendant qu'on écrit |

---

## 3. Incohérences relevées (décembre 2026)

* **« Fièvre »** a deux définitions : la norme d'alerte (`normes_surveillance.json`,
  38,3 °C, source SCCM/IDSA) et la catégorie du service (`temperature.json`,
  fébrile au-dessus de 38,5 °C). À 38,4 °C le patient est « subfébrile » à la
  Visite et déclenche une alerte au poste infirmier. Les deux peuvent
  coexister, mais il faut le décider et le dire.
* **PSE / seringue électrique** : les deux noms pour le même bloc.
* **Journée** : 8 h → 8 h pour la pancarte, 7 h → 7 h pour la surveillance
  infirmière. L'heure de 7 h appartient à deux journées différentes selon
  l'écran.
* ~~Aucun sigle n'est expliqué à l'écran~~ — corrigé le 8 décembre : les
  sigles de `referentiels/sigles.json` sont soulignés en pointillé, développés
  au survol, et listés dans la page *Sigles* (pied de chaque page).
