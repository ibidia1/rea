# Installation — Logiciel de service, Réanimation polyvalente

Ce guide part d'un PC Windows neuf et va jusqu'aux infirmiers connectés
depuis leur téléphone. Il est écrit pour être suivi ligne par ligne, sans
rien deviner. Chaque étape se termine par une **vérification** : si elle
échoue, ne pas passer à la suivante.

Trois parties, dans l'ordre :

1. [Le PC serveur, seul](#1-le-pc-serveur) — tout fonctionne déjà à ce stade
2. [Le réseau du service](#2-le-réseau-du-service) — routeur, Wi-Fi, téléphones
3. [Les autres postes de l'hôpital](#3-les-autres-postes-de-lhôpital) — accès filaire

---

## Avant de commencer — ce qui protège quoi

Une phrase à lire deux fois : **le dossier des patients est un fichier sur le
disque du PC serveur**. Les codes d'accès de l'application empêchent un
collègue d'entrer sous le nom d'un autre ; ils n'empêchent personne de partir
avec le fichier.

Ce qui protège réellement, dans l'ordre d'efficacité :

| | Contre quoi |
|---|---|
| Session Windows verrouillée par mot de passe | quelqu'un qui s'assoit devant le PC |
| Disque chiffré (BitLocker) | quelqu'un qui repart avec le PC ou le disque |
| Base **hors** de OneDrive ou d'un dossier synchronisé | une copie qui part au cloud en permanence |
| Codes d'accès sur tous les comptes | un collègue qui entre sous le nom d'un autre |
| Réseau privé séparé de celui de l'hôpital | tout l'hôpital qui lit le dossier |

Les quatre premières sont de votre côté et ne coûtent rien. La cinquième est
la partie 2 de ce guide.

---

## 1. Le PC serveur

### 1.1 En un double-clic

Tout ce qui suit est fait par **`installer.bat`**. Le lancer une seule fois,
par un double-clic, depuis le dossier du logiciel :

1. il cherche Python — et **l'installe** s'il manque, sans rien demander ;
2. il copie le programme dans **`C:\ReaService\programme`** ;
3. il installe les composants (cette étape a besoin d'Internet) ;
4. il pose **trois icônes** sur le Bureau :
   - **Réanimation - Local** — le poste pour lui seul (`127.0.0.1`) ;
   - **Réanimation - Serveur** — ce poste sert la réanimation au réseau
     (détection automatique de l'adresse ; voir §2) ;
   - **Réanimation - Démonstration** — des patients fictifs dans une base
     **à part** (`C:\ReaService\demonstration`, port 8502), pour montrer le
     logiciel ou s'entraîner sans toucher aux vrais dossiers ni à la
     Recherche. Deux patients hospitalisés (un polytraumatisé, une patiente
     en post-partum), le service du jour, neuf mois de séjours clos ; un compte
     par rôle (« Démo — Senior », « Démo — Infirmière de jour »…), tous avec
     le code **demo2026**. La base est refaite chaque jour ; un bandeau
     « BASE DE DÉMONSTRATION » reste en tête de chaque écran ;
5. il ouvre le logiciel en mode local.

Ensuite, au quotidien : **l'icône du Bureau**. Un poste isolé se sert de
**Réanimation - Local** ; le poste qui sert le réseau du service se lance par
**Réanimation - Serveur**.

Une fenêtre noire s'ouvre pendant l'installation et affiche ce qu'elle fait.
Si quelque chose manque, elle le dit en clair et s'arrête sans rien abîmer —
on corrige le point signalé et on relance le même fichier : ce qui est déjà
fait n'est pas refait.

**Vérification.** Les icônes *Réanimation - Local* et *Réanimation - Serveur*
sont sur le Bureau, et le navigateur s'ouvre sur `http://127.0.0.1:8501`.

### 1.2 Pourquoi `C:\ReaService` et pas le dossier d'origine

**Ne jamais laisser le logiciel dans OneDrive, ni dans aucun dossier
synchronisé.** La synchronisation recopie les fichiers pendant que la base
écrit dedans : une base SQLite ainsi recopiée se corrompt en silence, et on
ne s'en aperçoit que le jour où elle refuse de s'ouvrir. Une base de patients
recopiée en permanence vers un cloud est par ailleurs une question qu'il vaut
mieux ne pas avoir à se poser.

`installer.bat` copie donc le programme hors de son dossier d'origine :

```
C:\ReaService\
    programme\      le logiciel
    donnees\        rea.db — le dossier des patients
    sauvegardes\
    exports\
    pancartes\
```

Le dossier `donnees` n'est **jamais** écrasé par une réinstallation.

### 1.3 Si l'installation automatique de Python échoue

Cela arrive sur un poste sans Internet, ou dont le compte n'a pas le droit
d'installer un programme. L'installateur le dit et donne la marche à suivre :

1. télécharger Python 3.11 ou plus récent sur
   <https://www.python.org/downloads/> ;
2. à l'écran d'installation, **cocher « Add python.exe to PATH »** — c'est la
   case que tout le monde oublie, et sans elle rien ne fonctionne ;
3. relancer `installer.bat`.

### 1.4 Vérifier que l'installation est saine

Depuis `C:\ReaService\programme`, dans une invite de commandes :

```
.venv\Scripts\python.exe -m pytest -q
```

Doit afficher `1200 passed` ou davantage. Si des tests échouent, **arrêter
ici** et le signaler : l'installation n'est pas saine, et un logiciel de
dossier patient ne se met pas en service sur un doute.

### 1.4 bis Mettre à jour un poste déjà installé

**C'est le même geste que l'installation.** Télécharger la nouvelle version du
dépôt, la décompresser où l'on veut, et double-cliquer `installer.bat`. Le
dossier `donnees` n'est jamais écrasé : les dossiers patients, les comptes et
les codes restent en place.

**Règles et protocoles écrits sur place.** Ce qu'un senior modifie ou crée
dans Administration → Protocoles ou → Règles d'aide est rangé dans
`C:\ReaService\locaux\`, à côté des données : une mise à jour ne le
remplace plus par la version livrée, et la copie quotidienne hors du poste
l'emporte. Pour une installation antérieure à décembre 2026, l'installateur
met d'abord de côté les règles et protocoles du programme
(`locaux\avant-mise-a-jour\`), et le logiciel reprend à sa première
ouverture ceux qui avaient été modifiés sur place.

**Quelle version tourne sur le poste ?** Elle est écrite en bas de chaque
écran (par exemple « Version 2026-12-08.2 · 12 lits »), écran de connexion compris. C'est
la première chose à regarder quand quelque chose manque à l'écran — le 11
septembre, un menu absent a coûté une demi-journée avant qu'on comprenne que
le poste tournait une version d'avant la correction, et rien ne permettait de
le dire.

### 1.5 Premier démarrage

L'icône **Réanimation - Local** du Bureau. À la toute première ouverture, le
logiciel propose le **compte administrateur de départ** :

| | |
|---|---|
| Nom | **Slah** |
| Code de départ | **`rea123`** |

Un clic sur *Créer le compte Slah et entrer*, et vous y êtes. C'est ce compte
qui créera ensuite tous les autres.

### 1.6 Créer les comptes du service

Menu du haut → **Administration** → **Comptes**.

Créer un compte par personne, avec son rôle et **son code d'accès**. Le
téléphone est facultatif mais utile : il s'affiche au médecin dans le
Prescrit, pour appeler directement l'infirmier du patient.

Le code que vous tapez pour quelqu'un d'autre est **provisoire** — la case
est cochée d'avance. Vous le lui dites de vive voix ; à sa première entrée,
la personne en choisit un que personne d'autre ne connaîtra, et elle pourra
le changer quand elle veut en cliquant sur son nom, en haut à droite
(*Mon code d'accès*).
C'est aussi la seule façon d'ouvrir un compte une fois le logiciel sur le
Wi-Fi (§2) : un compte sans code y est refusé à l'entrée, il ne pourrait donc
jamais entrer pour poser le sien.

| Rôle | Ce qu'il peut faire |
|---|---|
| **Administrateur** | tout, plus la gestion des comptes |
| **Senior** | le dossier complet, **et signer les protocoles** |
| **Résident** / **Interne** | le dossier complet, pas les protocoles |
| **Surveillant** | le dossier, la supervision, tout **sauf** les protocoles |
| **Infirmier** | voir le prescrit sans le modifier, cocher les administrations, saisir la surveillance horaire |

Un compte ne se supprime pas, il se **désactive** — sinon des années de
prescriptions deviendraient anonymes.

**Garder au moins deux comptes administrateur.** Le logiciel refuse de retirer
le dernier, mais rien ne le protège d'un code oublié. Si cela arrive quand
même, l'annexe donne la porte de secours (`outils/administrateur.py`, à lancer
sur le PC serveur).

### 1.7 Les sauvegardes

Le logiciel sauvegarde tout seul toutes les 15 minutes, à l'ouverture et à la
fermeture, dans `C:\ReaService\sauvegardes`. **Ces sauvegardes sont sur le
même disque que la base : elles ne protègent pas d'un disque en panne.**

Pour que le disque ne se remplisse pas, ces sauvegardes automatiques sont
**compressées** (`.db.gz`, environ dix fois plus petites), ne sont pas écrites
quand rien n'a changé depuis la précédente, et sont éclaircies à mesure
qu'elles vieillissent : toutes celles des 6 dernières heures, puis une par
heure jusqu'à 48 h, une par jour sur 30 jours, une par mois sur 12 mois. Les
gels de base (écran Recherche) ne sont jamais effacés. Ces seuils se règlent
dans `rea/config.py` (`RETENTION_…`). Rien à faire à la main : les anciennes
sauvegardes en trop disparaissent d'elles-mêmes à la sauvegarde suivante.

**Copie hors du poste, chaque jour.** Brancher une clé USB ou un disque
externe sur le PC serveur (ou désigner un dossier partagé d'un autre PC),
puis Administration → Sauvegardes → *Copie hors du poste* : indiquer son
dossier (par exemple `E:\ReaCopies`) et cliquer **Copier maintenant**.
Ensuite, le logiciel y copie seul la dernière sauvegarde une fois par jour et
garde les 14 dernières ; l'écran dit la date de la dernière copie, et
l'annonce en rouge si elle a plus de sept jours (clé débranchée). Le même
dossier peut être fixé par la variable `REA_COPIE_SAUVEGARDES`.

Une fois par semaine en plus, faire un export : Administration → Sauvegardes →
**Télécharger une copie complète**, et ranger le fichier sur une seconde clé,
ailleurs que dans le service.

**Vérification qui vaut la peine d'être faite une fois** : sur un autre PC,
installer le logiciel, importer ce fichier (Administration → Sauvegardes →
Installer une base venue d'ailleurs), et retrouver les patients. Une
sauvegarde jamais restaurée n'existe pas.

---

## 2. Le réseau du service

À la fin de cette partie, les infirmiers ouvriront le logiciel depuis leur
téléphone.

### 2.1 Le principe, et pourquoi ce montage

L'hôpital n'a pas de Wi-Fi. On crée donc **un réseau privé au service**,
séparé de celui de l'hôpital :

```
Réseau de l'hôpital ─── Ethernet 1 ─┐
                                    ├─ PC serveur REA
Routeur Wi-Fi ────────── Ethernet 2 ─┘
      )))
       │
  Téléphones, tablettes, PC portable
```

**Le PC serveur a deux cartes réseau** : l'une vers l'hôpital, l'autre vers
le routeur du service. Si le PC n'a pas besoin du réseau de l'hôpital,
**débrancher ce câble** : c'est plus simple et plus sûr, et toute la
section 2.5 devient inutile.

### 2.2 Matériel

- un petit routeur Wi-Fi (un « routeur de voyage » suffit) ;
- un câble Ethernet ;
- une prise de courant près du PC serveur.

**À faire avant d'acheter** : poser un téléphone en partage de connexion à
l'emplacement prévu du routeur et vérifier depuis la chambre la plus
éloignée que le signal passe. Les murs d'une réanimation sont en béton.

### 2.3 Configurer le routeur

Brancher le routeur sur le courant, s'y connecter (l'adresse et le mot de
passe d'usine sont sous l'appareil), puis :

- **Nom du réseau (SSID)** : quelque chose de neutre, par exemple `REA-SERVICE` ;
- **Sécurité** : WPA2 ou WPA3, avec un mot de passe **long** (une phrase de
  quatre mots vaut mieux qu'un code de huit caractères) ;
- **Ne rien brancher sur le port WAN** du routeur : ce réseau n'a pas besoin
  d'internet, et lui en donner ouvre une porte sans contrepartie ;
- **Plage d'adresses** : laisser le routeur distribuer les adresses (DHCP),
  par exemple `192.168.50.x`.

Brancher ensuite le câble Ethernet entre un port **LAN** du routeur et la
deuxième carte réseau du PC serveur.

### 2.4 Donner une adresse fixe au PC serveur

Le serveur doit garder la même adresse, sinon le raccourci des téléphones ne
fonctionne plus après un redémarrage.

Windows → Paramètres → Réseau et Internet → Ethernet (la carte reliée au
routeur) → Modifier les paramètres IP → **Manuel**, activer IPv4 :

| Champ | Valeur |
|---|---|
| Adresse IP | `192.168.50.2` |
| Longueur du préfixe / Masque | `24` (soit `255.255.255.0`) |
| **Passerelle** | **laisser vide** |
| DNS | laisser vide |

> **La passerelle vide n'est pas un oubli.** C'est l'erreur la plus fréquente
> de ce montage : avec deux passerelles, Windows en choisit une au hasard et
> l'accès au réseau de l'hôpital tombe par intermittence, sans message.

**Vérification.** Dans l'invite de commandes :

```
ipconfig
```

La carte du routeur doit montrer `192.168.50.2` et **aucune** passerelle par
défaut.

### 2.5 Empêcher les deux réseaux de communiquer

*(à ignorer si le câble de l'hôpital est débranché)*

- ne **pas** créer de pont réseau (« Connexions par pont ») ;
- ne **pas** activer le « Partage de connexion Internet » ;
- dans les propriétés de la carte reliée au routeur, décocher tout ce qui
  n'est pas nécessaire, et laisser le profil réseau sur **Privé**.

### 2.6 Lancer l'application sur le réseau du service

**Le plus simple : l'icône *Réanimation - Serveur* du Bureau.** Elle détecte
toute seule l'adresse réseau du poste, la donne au logiciel, ouvre le
navigateur et **affiche l'adresse** à taper depuis les téléphones et les
autres postes. Aucune adresse à écrire : c'est le mode à préférer.

**Variante à adresse fixe (avancé).** Si le poste a une adresse figée sur le
routeur (§2.4) et qu'on veut la lui imposer explicitement plutôt que la
laisser détecter, on lui donne **l'adresse privée du serveur** — et non
`0.0.0.0`. Créer un fichier `C:\ReaService\programme\lancer_service.bat` :

```bat
@echo off
cd /d C:\ReaService\programme
call .venv\Scripts\activate
set REA_HOTE=192.168.50.2
python -m rea.web
```

Double-cliquer dessus pour démarrer le service.

> **Pourquoi `192.168.50.2` et pas `0.0.0.0` ?** `0.0.0.0` veut dire « écoute
> sur toutes les cartes », donc **aussi sur celle de l'hôpital**. N'importe
> quel poste de l'hôpital ouvrirait alors le dossier. L'adresse privée limite
> l'écoute au réseau du service.

**Ce qui change automatiquement** : dès que l'adresse n'est plus locale, le
logiciel **exige un code d'accès sur tous les comptes**. Un compte sans code
se voit refuser l'entrée, et l'écran d'ouverture le signale. C'est voulu :
un dossier joignable depuis un téléphone sans mot de passe n'est pas un
dossier protégé.

Deux verrous s'activent également : **blocage de dix minutes après cinq
essais ratés**, et **six caractères minimum** pour les codes.

**Vérification.** Sur le PC serveur, ouvrir `http://192.168.50.2:8501` — la
page doit s'afficher.

### 2.7 Connecter les téléphones et le PC portable

Sur chaque appareil :

1. se connecter au Wi-Fi `REA-SERVICE` ;
2. ouvrir le navigateur sur **`http://192.168.50.2:8501`** ;
3. entrer son nom et son code.

**Créer un raccourci sur l'écran d'accueil** — l'application s'ouvre alors
comme une application ordinaire :

- **Android (Chrome)** : menu ⋮ → *Ajouter à l'écran d'accueil* ;
- **iPhone (Safari)** : bouton Partager → *Sur l'écran d'accueil*.

**Vérification.** Depuis un téléphone, entrer avec un compte infirmier :
l'écran « Mon poste » doit s'afficher avec la vacation en cours.

### 2.8 Chiffrer le Wi-Fi du service (HTTPS)

En HTTP, les codes d'accès circulent en clair sur le Wi-Fi : un appareil
branché sur `REA-SERVICE` peut les lire. Le logiciel passe en **HTTPS** dès
qu'il trouve un certificat et sa clé dans `C:\ReaService\https\`
(`certificat.pem` et `cle.pem`) ; sans eux, rien ne change.

1. Sur un PC qui a Internet, télécharger **mkcert** pour Windows
   (`mkcert-…-windows-amd64.exe`, site du projet *FiloSottile/mkcert* sur
   GitHub) et le copier sur le PC serveur, renommé `mkcert.exe`.
2. Sur le PC serveur, dans une invite de commandes :

   ```
   mkdir C:\ReaService\https
   mkcert -install
   mkcert -cert-file C:\ReaService\https\certificat.pem -key-file C:\ReaService\https\cle.pem 192.168.50.2 127.0.0.1 localhost
   ```

   `mkcert -install` crée une **autorité de certification locale**, propre à
   ce poste, et la fait accepter par Windows.
3. Relancer l'icône *Réanimation - Serveur* : l'adresse devient
   **`https://192.168.50.2:8501`** (la fenêtre l'affiche).
4. **Chaque téléphone** doit connaître l'autorité locale, sinon il affiche
   « connexion non sécurisée ». `mkcert -CAROOT` donne le dossier où se trouve
   `rootCA.pem` : copier **ce fichier seul** sur le téléphone, puis
   - Android : Paramètres → Sécurité → Chiffrement et identifiants →
     *Installer un certificat* → *Certificat CA* ;
   - iPhone : ouvrir le fichier (profil), l'installer dans Réglages, puis
     Réglages → Général → Informations → *Réglages des certificats* → activer
     la confiance.
5. Refaire les raccourcis des téléphones et **réimprimer les étiquettes QR**
   (Administration → Étiquettes) : elles portent la nouvelle adresse.

**Ne jamais copier `rootCA-key.pem`** hors du PC serveur : qui le détient
peut fabriquer un faux site que les téléphones du service croiraient.

**Revenir en HTTP** : retirer les deux fichiers de `C:\ReaService\https\`
et relancer l'icône.

**Vérification.** Depuis un téléphone, `https://192.168.50.2:8501` s'ouvre
sans avertissement, avec le cadenas.

---

## 3. Les autres postes de l'hôpital

Les médecins qui travaillent depuis un bureau, sur le réseau filaire de
l'hôpital, ont besoin que le serveur écoute **aussi** de ce côté. C'est un
choix qui se pèse.

### Ce que ça implique

Faire écouter le logiciel sur le réseau de l'hôpital signifie que **tout
poste de l'hôpital peut atteindre la page d'ouverture**. Les codes d'accès
deviennent alors la seule barrière — d'où l'obligation absolue d'un code de
six chiffres sur chaque compte, sans exception.

### Comment faire

Deux façons, par ordre de préférence :

**A. Le poste du bureau rejoint le réseau du service.** Si le bureau est
proche, tirer un câble depuis le routeur du service, ou lui ajouter un
adaptateur Wi-Fi et le connecter à `REA-SERVICE`. Le dossier ne sort pas du
service. **C'est la solution à privilégier.**

**B. Écouter sur les deux réseaux.** Remplacer dans `lancer_service.bat` :

```bat
set REA_HOTE=0.0.0.0
```

Les postes de l'hôpital ouvrent alors `http://172.21.8.228:8501` (l'adresse
du serveur côté hôpital — la remplacer par la vôtre, `ipconfig` la donne).

Si vous choisissez B, faites-le **après** avoir posé un code sur tous les
comptes, et prévenez le service que la page est visible de tout l'hôpital.

---

## Annexe — Que faire quand

**L'application ne démarre pas.** Vérifier que l'invite affiche `(.venv)`.
Sinon : `cd C:\ReaService\programme` puis `.venv\Scripts\activate`.

**Une page affiche « Erreur du logiciel ».** L'erreur est notée, avec
l'heure, la page et le compte, dans Administration → Journal → *Erreurs du
logiciel* (le fichier complet : `C:\ReaService\journaux\erreurs.log`). La
transmettre à celui qui maintient le logiciel.

**Un téléphone n'atteint pas le serveur.** Dans l'ordre : le téléphone est-il
sur `REA-SERVICE` et non sur un autre réseau ? `ipconfig` sur le serveur
donne-t-il bien `192.168.50.2` ? Le pare-feu Windows autorise-t-il le
port 8501 sur le profil Privé ?

**Un compte est bloqué après des essais ratés.** Attendre dix minutes, ou
redémarrer l'application (les compteurs sont en mémoire).

**Un code d'accès est perdu.** Un administrateur en pose un nouveau :
Administration → Comptes → Modifier. Le laisser marqué *provisoire* : la
personne en choisira un autre en entrant, et vous cesserez de le connaître.

**Le bouton Admin n'apparaît pas.** Ce n'est pas une panne : il demande le
droit `comptes`, que seul le rôle **Administrateur** possède — un senior, même
chef de service, ne le voit pas. Un administrateur change votre rôle dans
Administration → Comptes.

**Aucun compte n'a accès à Administration → Comptes.** Trois cas mènent à
l'impasse : une base qui porte des comptes mais aucun administrateur, le seul
administrateur désactivé, ou son code perdu. Le logiciel refuse bien de
*retirer* le dernier administrateur — mais cela ne couvre pas ces trois cas-là.

L'écran d'ouverture propose alors *« Aucun compte administrateur — en désigner
un »* : on y choisit un compte existant et on donne **son** code. Si aucun
compte de la base n'a de code — rien n'y est donc protégé — il propose en plus
de créer le compte **Slah** directement.

Si cela ne suffit pas, la porte de secours se lance **sur le PC serveur**,
jamais depuis un téléphone :

```
cd C:\ReaService\programme
.venv\Scripts\activate
python outils\administrateur.py --lister
python outils\administrateur.py --promouvoir "Dr Karaa"
```

`--lister` montre chaque compte, son rôle, s'il est actif et s'il a un code —
et dit s'il n'y a aucun administrateur. Les autres gestes : `--creer "Nom"`
pour un nouvel administrateur, `--code "Nom"` pour poser un code, `--reactiver
"Nom"` pour un compte désactivé. Le code se tape sans s'afficher : ne jamais
le passer en argument, il resterait dans l'historique du terminal.

Si c'est un programme à part et non un bouton dans l'application, c'est
voulu : un bouton « devenir administrateur » serait atteignable depuis
n'importe quel téléphone du service. Ici il faut un accès aux fichiers du PC
serveur — celui qui permettrait de toute façon de modifier la base
directement. Chaque geste est enregistré dans le journal d'audit.

**Vérifier que la base tient la charge du service.** Avant la mise en service,
et après toute mise à jour importante :

```
cd C:\ReaService\programme
.venv\Scripts\activate
set REA_DIR=C:\ReaService\essai_charge
python outils\test_de_charge.py
```

Seize soignants simulés écrivent pendant une minute. **La seule ligne qui
compte est « erreurs : 0 »** — une écriture qui échoue est une administration
non enregistrée alors que l'infirmière a vu le bouton devenir vert. Regarder
aussi `integrity_check`, qui doit rendre « ok ».

Ce test utilise sa **propre base** (`REA_DIR`) : ne jamais le lancer sur celle
du service. Effacer le dossier d'essai ensuite.

Mesuré le 10 septembre 2026 : 1 231 écritures par seconde, latence médiane
11 ms, aucune erreur — deux ordres de grandeur au-dessus de ce dont un service
de douze lits a besoin.

**Mettre à jour le logiciel.** Fermer l'application, puis :

```
cd C:\ReaService\programme
git pull origin main
.venv\Scripts\activate
python -m pip install -r requirements.txt
python -m pytest -q
```

Les tests doivent passer avant de relancer. La base n'est jamais touchée par
une mise à jour : les colonnes manquantes sont ajoutées automatiquement au
démarrage.
