# Registre des risques cliniques

Version 2026-12-08.2 · **proposition à revoir et signer par un senior du
service** (référent sécurité clinique). Plan d'action n° 5 de
VERIFICATION.md.

## Méthode

Celle du registre des dangers de NéoParcours, inspirée de la norme anglaise
DCB0129 (gestion du risque clinique des logiciels de santé), qui ne s'impose
pas en Tunisie mais donne une méthode simple et vérifiable :

- chaque risque a un numéro fixe (R-xx), jamais réutilisé ;
- il est coté avant et après ses parades : **gravité** (1 mineure,
  2 significative, 3 sérieuse, 4 majeure, 5 catastrophique) ×
  **probabilité** (1 très rare, 2 rare, 3 possible, 4 probable, 5 très
  fréquente) ;
- risque : **faible** (≤ 4), **moyen** (5 à 9), **élevé** (10 et plus). Un
  risque résiduel élevé interdit l'usage sur de vrais patients ;
- chaque parade renvoie à sa **preuve** : un test automatique (`tests/`), une
  procédure ou une décision ;
- un incident ou un quasi-incident est relié à un risque existant, ou en crée
  un nouveau.

Les cotations sont une première proposition faite pendant le
développement ; c'est au référent de les corriger.

## Risques cliniques

| N° | Risque | Effet possible | Avant | Parades | Preuve | Après |
| --- | --- | --- | --- | --- | --- | --- |
| R-01 | Prise notée chez le mauvais patient au téléphone | Dose donnée deux fois, ou jamais | 4×3 = 12 élevé | Lit, nom et allergie en tête de chaque page du patient ; « Mes malades » choisis à la prise de poste ; page du lit par QR | `test_l_infirmier_arrive_sur_son_poste`, `test_prendre_un_malade_puis_a_faire_avec_les_retards_en_tete` | 4×1 = 4 faible |
| R-02 | Une prise notée deux fois (double appui, saisie renvoyée après une coupure) | Traçabilité fausse, dose redonnée | 4×3 = 12 élevé | Un geste nomme l'état voulu (« Donné », pas une bascule) ; une saisie différée ne compte qu'une fois | `test_noter_deux_fois_ne_cree_pas_deux_lignes`, `test_une_saisie_differee_garde_l_heure_du_geste_et_ne_compte_qu_une_fois` | 4×1 = 4 faible |
| R-03 | Une saisie faite hors connexion écrase ce qu'un collègue a noté | Prise ou constante effacée | 4×2 = 8 moyen | Le serveur n'écrase jamais en différé (409, le téléphone le dit) ; une case vide n'efface rien | `test_une_saisie_differee_n_ecrase_rien`, `test_un_releve_differe_n_ecrase_jamais_ce_qu_un_collegue_a_note` | 4×1 = 4 faible |
| R-04 | Saisie perdue quand le Wi-Fi coupe | Prise ou relevé non tracé, refait ou oublié | 3×4 = 12 élevé | File d'attente du téléphone pour les prises, prélèvements et relevés, envoyés au retour avec leur heure ; bandeau orange | `test_un_releve_garde_hors_connexion_part_au_retour_du_reseau`, vérification Chromium du 8 décembre | 3×1 = 3 faible |
| R-05 | Alertes trop nombreuses, plus personne ne les lit | Hypotension, fièvre, hypoglycémie non traitées | 4×3 = 12 élevé | Une ligne par relevé ; bandeau sur les pages de soin seulement ; fermeture par une conduite nommée seulement ; normes à faire signer | `test_au_poste_les_alertes_tiennent_une_ligne_et_les_doses_restent_en_vue`, `test_le_bandeau_des_alertes_reste_sur_les_pages_cliniques_seulement` | 4×2 = 8 moyen |
| R-06 | Alerte fermée sans geste (valeur corrigée, médecin « prévenu ») | Valeur grave sans conduite | 4×2 = 8 moyen | Corriger la valeur ne ferme pas l'alerte ; « médecin prévenu » la laisse ouverte pour le médecin | `test_une_valeur_corrigee_ne_ferme_pas_l_alerte`, `test_conduite_infirmier_puis_medecin` | 4×1 = 4 faible |
| R-07 | Seuils d'alerte non validés pris pour ceux du service | Surveillance inadaptée | 3×3 = 9 moyen | « Normes proposées, pas encore signées » à l'écran et dans le bandeau ; signature d'un senior avant l'usage réel | `test_le_bandeau_des_alertes_reste_sur_les_pages_cliniques_seulement` ; décision à prendre | 3×2 = 6 moyen |
| R-08 | Borne de la fièvre ambiguë (≥ ou > 38,3 °C ; fébrile > 38,5 °C) | Fièvre non signalée à 38,3 pile ; catégories contradictoires | 2×3 = 6 moyen | Décision du senior attendue (VERIFICATION.md, décision 2) | — | **à décider** |
| R-09 | Relevé de 7 h rangé dans deux journées selon l'écran | Bilan ou tendance du mauvais jour | 2×3 = 6 moyen | Décision attendue : une seule journée (VERIFICATION.md, décision 3) | — | **à décider** |
| R-10 | Dose mal lue : virgule, unité absente | Erreur d'un facteur 10 ou 1 000 | 5×2 = 10 élevé | Virgule française lue ; une dose sans unité connue est refusée | `test_virgule_decimale_dans_les_doses`, `test_une_dose_sans_unite_connue_est_refusee` | 5×1 = 5 moyen |
| R-11 | Durée d'antibiothérapie fausse après un changement de dose | Arrêt trop tôt ou trop tard | 3×3 = 9 moyen | Une ligne est un épisode : changer la dose garde le compteur J | `test_changer_la_dose_garde_le_compteur`, `test_le_compteur_de_jours_ne_repart_pas_apres_un_changement_de_dose` | 3×1 = 3 faible |
| R-12 | Allergie ignorée à la prescription ou à l'administration | Réaction grave | 5×2 = 10 élevé | Allergie en rouge sur la carte du lit, l'en-tête du dossier, la page infirmière et la pancarte imprimée | `test_pancarte_signale_les_allergies` | 5×1 = 5 moyen |
| R-13 | Bilan hydrique faux après un sac vidé | Remplissage ou déplétion inadaptés | 3×3 = 9 moyen | On écrit le niveau lu ; « vidé après ce relevé » fait repartir de zéro sans rien perdre | `test_rien_n_est_perdu_au_changement_de_sac`, `test_le_sac_jete_a_8h_ne_donne_pas_la_nuit_a_la_journee_du_matin` | 3×1 = 3 faible |
| R-14 | Une constante illisible devient 0 (FC 0 = arrêt cardiaque) | Fausse alerte ou fausse valeur | 3×2 = 6 moyen | Une case illisible n'efface rien et renvoie le formulaire | `test_une_case_illisible_n_efface_rien` | 3×1 = 3 faible |
| R-15 | Pancarte imprimée différente de ce qui est prescrit à l'écran | Traitement donné d'après un papier périmé | 4×2 = 8 moyen | Pancarte préparée, validée puis imprimée en copie figée et numérotée ; « à préparer » sur la carte du lit | `test_impression_produit_un_snapshot_versionne`, `test_preparer_valider_imprimer_la_pancarte_du_lendemain` | 4×1 = 4 faible |
| R-16 | Geste signé du nom d'un autre (session laissée ouverte) | Responsabilité et traçabilité fausses | 3×3 = 9 moyen | Verrou après 10 minutes sans geste ; code personnel ; essai de rôle signé du vrai nom | `test_verrou_apres_dix_minutes_sans_geste`, `test_essayer_un_role_retire_des_droits_mais_signe_toujours_du_vrai_nom` | 3×1 = 3 faible |
| R-17 | Codes d'accès lus sur le Wi-Fi | Usurpation d'un compte | 3×3 = 9 moyen | Réseau du service séparé ; HTTPS dès qu'un certificat est posé (INSTALLATION.md §2.8) | `test_un_certificat_pose_passe_en_https_et_le_cookie_ne_part_plus_en_clair` | 3×1 = 3 faible, **une fois le certificat posé** |
| R-18 | Perte de la base (disque, vol, incendie) | Dossiers perdus | 5×2 = 10 élevé | Sauvegarde toutes les 15 min ; copie quotidienne hors du poste, signalée au-delà de 7 jours ; export hebdomadaire ; restauration éprouvée | `test_exporter_sauvegarder_restaurer`, `test_une_copie_par_jour_au_plus_et_quatorze_gardees`, `test_une_copie_vieille_de_huit_jours_se_signale` | 5×1 = 5 moyen, **une fois la clé branchée** |
| R-19 | Deux postes écrivent la même chose en même temps | Écriture perdue | 3×2 = 6 moyen | Lecture et écriture dans une même transaction, vérifié sur tout le code | `test_aucun_service_ne_lit_puis_ecrit_hors_transaction`, `test_deux_internes_ne_s_ecrasent_pas` | 3×1 = 3 faible |
| R-20 | Protocole signé écrasé par une mise à jour du logiciel | Protocole du service remplacé sans que personne le voie | 3×3 = 9 moyen | Règles et protocoles écrits sur place rangés à côté des données ; repris une fois après la mise à jour | `test_un_protocole_modifie_sur_place_remplace_le_livre_sans_toucher_au_programme`, `test_les_modifications_d_avant_la_mise_a_jour_sont_reprises` | 3×1 = 3 faible |
| R-21 | Sortie clôturée sur le mauvais patient | Patient « sorti » encore au lit ; traitements invisibles | 4×2 = 8 moyen | Annulation par un senior, motif obligatoire, lit vérifié, trace au journal | `test_un_senior_annule_une_sortie_et_le_journal_la_garde`, `test_annuler_une_sortie_demande_un_motif_et_un_lit_libre` | 4×1 = 4 faible |
| R-22 | Une erreur du logiciel passe inaperçue | Défaut qui se répète sans qu'on le corrige | 2×3 = 6 moyen | Journal des erreurs lisible dans l'Administration ; page d'erreur qui dit l'heure et la page | `test_une_erreur_du_serveur_est_notee_et_lisible_par_l_administrateur` | 2×1 = 2 faible |
| R-23 | Un infirmier modifie le prescrit | Traitement changé hors décision médicale | 4×2 = 8 moyen | Droits par rôle vérifiés par chaque route, pas seulement par le menu | `test_un_infirmier_ne_prescrit_pas`, `test_chaque_role_a_les_droits_annonces` | 4×1 = 4 faible |
| R-24 | Le logiciel pris pour le dossier officiel | Information manquante dans le DMI | 3×2 = 6 moyen | Compte rendu du jour à copier dans le DMI ; le DMI reste la référence | Procédure (GUIDE_UTILISATION.md) | 3×1 = 3 faible |
| R-25 | Un score gardé en mémoire ne suit pas une correction du dossier | IGS II ou SOFA faux dans la Recherche, la feuille ou l'onglet Évolution, sans aucun symptôme | 3×2 = 6 moyen | Le carnet oublie un séjour à chaque écriture qui le touche, retrouvée par le journal ; tout est oublié sur une écriture non rattachée, une restauration, un barème rechargé ; rien n'est gardé dans une transaction ni pendant l'écriture d'un autre poste | `test_une_ecriture_dans_le_dossier_fait_recalculer_ce_sejour_seulement`, `test_une_ecriture_chez_le_patient_fait_recalculer_ses_sejours`, `test_un_calcul_pendant_lequel_un_autre_poste_ecrit_n_est_pas_garde`, `test_une_restauration_vide_le_carnet` | 3×1 = 3 faible |

## Ce qui reste élevé ou à décider

Aucun risque résiduel n'est élevé dans cette proposition. Trois points
attendent le service :

- **R-07, R-08, R-09** : signer les normes, trancher la borne de la fièvre et
  la journée (VERIFICATION.md, synthèse) ;
- **R-17 et R-18** ne descendent à leur niveau résiduel qu'une fois le
  certificat HTTPS posé et la clé de copie branchée.

## Signature

| Rôle | Nom | Date | Signature |
| --- | --- | --- | --- |
| Référent sécurité clinique (senior) | | | |
