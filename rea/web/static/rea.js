// Le seul script de l'application en dehors de HTMX. Cinq rôles, dans
// cet ordre : copier un texte, verrouiller après inactivité, le battement
// (rafraîchissement), la file d'attente hors connexion, les blocs repliables.
//
// Copier dans le presse-papiers (le compte rendu du jour, à coller dans le
// DMI). Deux chemins : l'API du presse-papiers quand le navigateur l'accorde,
// sinon execCommand. Et s'ils échouent tous les deux, le bouton le dit :
// un bouton qui ne copie rien en silence est pire que pas de bouton.
document.addEventListener("click", async (evenement) => {
  const bouton = evenement.target.closest("[data-copier]");
  if (!bouton) return;
  const source = document.querySelector(bouton.dataset.copier);
  if (!source) return;
  const texte = source.value ?? source.textContent;
  const libelle = bouton.textContent;
  const dire = (message) => {
    bouton.textContent = message;
    setTimeout(() => { bouton.textContent = libelle; }, 2000);
  };
  try {
    await navigator.clipboard.writeText(texte);
    dire("Copié");
  } catch (erreur) {
    source.select?.();
    dire(document.execCommand("copy") ? "Copié" : "Copie impossible — sélectionner le texte à la main");
  }
});

// Le verrou après inactivité (rea/web/session.py). Le serveur verrouille une
// session restée sans requête plus de dix minutes ; ce script fait deux choses
// que le serveur ne peut pas faire seul :
// * signaler un geste sans requête (frappe dans un long formulaire, défilement
//   pour lire), au plus une fois par minute, pour que la saisie en cours ne
//   se verrouille pas sous les doigts de celui qui la remplit ;
// * cacher l'écran au bout du délai, même si personne n'y touche : un
//   téléphone posé sur un chariot ne doit pas laisser un dossier affiché.
(() => {
  const delai = Number(document.body.dataset.verrou || 0) * 1000;
  if (!delai) return;
  const entetes = JSON.parse(document.body.getAttribute("hx-headers") || "{}");
  let dernierGeste = Date.now();
  let dernierSignal = Date.now();
  const geste = () => {
    dernierGeste = Date.now();
    if (dernierGeste - dernierSignal < 60000) return;
    dernierSignal = dernierGeste;
    fetch("/activite", { method: "POST", headers: entetes, credentials: "same-origin" })
      .then((reponse) => {
        if (reponse.redirected && new URL(reponse.url).pathname === "/verrou") {
          location.assign("/verrou");
        }
      })
      .catch(() => {});
  };
  for (const type of ["keydown", "pointerdown", "input", "scroll"]) {
    document.addEventListener(type, geste, { passive: true });
  }
  document.body.addEventListener("htmx:afterRequest", () => {
    dernierGeste = dernierSignal = Date.now();
  });
  setInterval(() => {
    if (Date.now() - dernierGeste > delai) location.assign("/verrou");
  }, 15000);
})();

// Le battement : toutes les 20 s, tant que l'onglet est visible, et aussitôt
// qu'il le redevient (Dossier NéoParcours §12). Les zones qui se rafraîchissent
// l'écoutent (`hx-trigger="battement from:body"`) ; le serveur répond 204 si
// rien n'a changé. Pas de `every 20s [condition]` : htmx l'évaluerait avec
// `Function`, ce que la politique de sécurité interdit.
(() => {
  const battre = () => {
    if (document.visibilityState === "visible") {
      document.body.dispatchEvent(new CustomEvent("battement"));
    }
  };
  setInterval(battre, 20000);
  document.addEventListener("visibilitychange", battre);
  // Jamais pendant une saisie : un rafraîchissement effacerait ce qu'on tape.
  // Une zone où l'on a commencé à remplir un champ ne se rafraîchit plus
  // jusqu'à ce qu'on l'envoie (la page qui suit la remplace de toute façon).
  const marquer = (evenement) => {
    const zone = evenement.target.closest && evenement.target.closest("[data-rafraichi]");
    if (zone) zone.dataset.modifie = "1";
  };
  document.addEventListener("input", marquer);
  document.addEventListener("change", marquer);
  document.body.addEventListener("htmx:beforeRequest", (evenement) => {
    const zone = evenement.detail.elt;
    if (!zone.hasAttribute || !zone.hasAttribute("data-rafraichi")) return;
    const actif = document.activeElement;
    const saisie = actif && zone.contains(actif) && actif.matches("input, select, textarea");
    // Un détail ouvert (un motif à choisir…) est une saisie en cours ; un
    // bloc repliable ouvert ne l'est pas : il est ouvert par défaut.
    const deplie = zone.querySelector("details[open]:not([data-repliable])");
    if (saisie || zone.dataset.modifie || deplie) {
      evenement.preventDefault();
    }
  });
})();

// La file d'attente hors connexion (Dossier NéoParcours §13.1, D33).
// Si le Wi-Fi coupe au moment d'un « Donné » ou d'un « Pas donné », la saisie
// attend dans le téléphone (localStorage : quelques saisies, quelques minutes)
// et part au retour du réseau, avec l'heure du geste — de même pour un relevé
// de constantes, qui garde son heure. Seuls ces ajouts
// attendent ; le serveur n'écrase jamais ce que quelqu'un a noté entre-temps,
// et ne compte jamais deux fois une saisie renvoyée. Une saisie ne part que
// sous le compte qui l'a faite.
(() => {
  const CLE = "rea-file-attente";
  const corps = document.body;
  const utilisateur = corps.dataset.utilisateur;
  if (!utilisateur) return;
  const conflits = [];
  const lire = () => {
    try { return JSON.parse(localStorage.getItem(CLE) || "[]"); } catch (e) { return []; }
  };
  const ecrire = (file) => {
    try { localStorage.setItem(CLE, JSON.stringify(file)); } catch (e) { /* plein ou interdit */ }
  };
  const deux = (n) => String(n).padStart(2, "0");
  const horodatage = (d) =>
    `${d.getFullYear()}-${deux(d.getMonth() + 1)}-${deux(d.getDate())}T${deux(d.getHours())}:${deux(d.getMinutes())}`;
  // `crypto.randomUUID` n'existe pas en HTTP ; `getRandomValues`, si.
  const identifiant = () => {
    const octets = new Uint8Array(16);
    crypto.getRandomValues(octets);
    return Array.from(octets, (o) => o.toString(16).padStart(2, "0")).join("");
  };
  const echapper = (texte) => String(texte).replace(/[&<>"]/g,
    (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

  const afficher = () => {
    const zone = document.getElementById("file-attente");
    if (!zone) return;
    const file = lire();
    const miennes = file.filter((s) => s.utilisateur === utilisateur);
    const lignes = [];
    if (miennes.length) {
      lignes.push(`<strong>${miennes.length} saisie(s) en attente d'envoi</strong> — elles partiront au retour du réseau : `
        + miennes.map((s) => echapper(s.libelle)).join(" ; "));
    }
    if (file.length > miennes.length) {
      lignes.push(`${file.length - miennes.length} saisie(s) d'un autre compte attendent qu'il se reconnecte sur cet appareil.`);
    }
    for (const c of conflits) lignes.push(`<span class="alerte-texte">${echapper(c)}</span>`);
    zone.innerHTML = lignes.join("<br>");
    zone.hidden = !lignes.length;
  };

  const mettreEnAttente = (formulaire, donnees) => {
    const champs = Array.from(donnees.entries()).filter(([nom]) => nom !== "csrf");
    const maintenant = new Date();
    const file = lire();
    file.push({ cle: identifiant(), url: formulaire.getAttribute("action"), champs, utilisateur,
                saisi_le: horodatage(maintenant), libelle: formulaire.dataset.horsLigne });
    ecrire(file);
    const ligne = formulaire.closest("li");
    if (ligne) {
      ligne.classList.add("en-attente");
      ligne.querySelectorAll("button").forEach((b) => { b.disabled = true; });
      const etat = ligne.querySelector(".tache-etat");
      if (etat) etat.textContent = `En attente d'envoi — noté à ${horodatage(maintenant).slice(11)}`;
    }
    afficher();
  };

  const donneesDe = (evenement) => {
    const config = evenement.detail.requestConfig || {};
    if (config.formData) return config.formData;
    const donnees = new FormData(evenement.detail.elt);
    const bouton = config.triggeringEvent && config.triggeringEvent.submitter;
    if (bouton && bouton.name) donnees.append(bouton.name, bouton.value);
    return donnees;
  };
  // Hors ligne au moment du geste : on n'essaie même pas.
  corps.addEventListener("htmx:beforeRequest", (evenement) => {
    const formulaire = evenement.detail.elt;
    if (navigator.onLine || !formulaire.matches || !formulaire.matches("form[data-hors-ligne]")) return;
    evenement.preventDefault();
    mettreEnAttente(formulaire, donneesDe(evenement));
  });
  // Le réseau tombe pendant l'envoi.
  corps.addEventListener("htmx:sendError", (evenement) => {
    const formulaire = evenement.detail.elt;
    if (formulaire.matches && formulaire.matches("form[data-hors-ligne]")) {
      mettreEnAttente(formulaire, donneesDe(evenement));
    }
  });

  // Le relevé horaire est un formulaire ordinaire, pas HTMX : on sonde le
  // serveur juste avant de l'envoyer. Injoignable — Wi-Fi coupé, ou téléphone
  // encore accroché à un routeur sans serveur derrière — le relevé attend
  // dans le téléphone au lieu de se perdre sur une page d'erreur du
  // navigateur, avec tout ce qu'on venait de taper.
  const joignable = () => new Promise((resoudre) => {
    if (!navigator.onLine) {
      resoudre(false);
      return;
    }
    const controle = new AbortController();
    const minuterie = setTimeout(() => controle.abort(), 4000);
    fetch(`/static/rea.css?sonde=${Date.now()}`, { method: "HEAD", cache: "no-store", signal: controle.signal })
      .then((reponse) => resoudre(reponse.ok))
      .catch(() => resoudre(false))
      .finally(() => clearTimeout(minuterie));
  });
  corps.addEventListener("submit", async (evenement) => {
    const formulaire = evenement.target;
    if (!formulaire.matches || !formulaire.matches("form[data-releve]")) {
      return;
    }
    evenement.preventDefault();
    const donnees = new FormData(formulaire);
    if (await joignable()) {
      formulaire.submit();
      return;
    }
    mettreEnAttente(formulaire, donnees);
    const bouton = formulaire.querySelector("button[type=submit]");
    if (bouton) {
      bouton.disabled = true;
      bouton.textContent = "Gardé dans le téléphone";
    }
  });

  let enCours = false;
  const envoyer = async () => {
    if (enCours || !navigator.onLine) return;
    enCours = true;
    let envoyees = 0;
    try {
      const jeton = JSON.parse(corps.getAttribute("hx-headers") || "{}")["X-CSRF-Token"];
      for (const saisie of lire()) {
        if (saisie.utilisateur !== utilisateur) continue;
        const donnees = new URLSearchParams(saisie.champs);
        donnees.set("csrf", jeton);
        let reponse;
        try {
          reponse = await fetch(saisie.url, {
            method: "POST", body: donnees, credentials: "same-origin",
            headers: { "X-CSRF-Token": jeton, "X-Rea-Differe": "1", "X-Rea-Saisi-Le": saisie.saisi_le },
          });
        } catch (erreur) {
          break;  // toujours pas de réseau : on réessaiera
        }
        // Verrou ou session fermée : la saisie attend le déverrouillage.
        if (reponse.redirected || reponse.status === 400 || reponse.status >= 500) break;
        if (reponse.status === 409 || reponse.status === 422) conflits.push(await reponse.text());
        ecrire(lire().filter((s) => s.cle !== saisie.cle));
        envoyees += 1;
      }
    } finally {
      enCours = false;
      afficher();
      if (envoyees) corps.dispatchEvent(new CustomEvent("battement"));
    }
  };
  window.addEventListener("online", envoyer);
  setInterval(envoyer, 30000);
  afficher();
  envoyer();

  // L'heure de l'appareil contre celle du serveur : au-delà de dix minutes
  // d'écart, on le dit — une mesure mal datée est une mesure fausse.
  const serveur = Number(corps.dataset.heureServeur || 0);
  const ecart = serveur ? Math.round((Date.now() - serveur) / 60000) : 0;
  if (Math.abs(ecart) > 10) {
    const zone = document.getElementById("horloge");
    if (zone) {
      zone.textContent = `L'heure de cet appareil diffère de ${Math.abs(ecart)} min de celle du serveur : `
        + "la régler. Une mesure mal datée est une mesure fausse.";
      zone.hidden = false;
    }
  }
})();

// « Imprimer » : un bouton plutôt qu'un raccourci clavier qu'on ne connaît pas.
document.addEventListener("click", (evenement) => {
  if (evenement.target.closest("[data-imprimer]")) window.print();
});

// Les blocs repliables (`details[data-repliable]`, la Visite) : un clic sur
// le titre replie le bloc, et le poste s'en souvient — on replie une fois les
// avis qu'on ne relit pas, ils restent repliés le lendemain. Mémorisé dans ce
// navigateur seulement (localStorage) : une commodité du poste, pas une
// donnée du dossier. Replié, le titre reste à l'écran.
(() => {
  const CLE = "rea-blocs-replies";
  const lire = () => {
    try {
      return JSON.parse(localStorage.getItem(CLE) || "{}");
    } catch (erreur) {
      return {};
    }
  };
  const ecrire = (etat) => {
    try {
      localStorage.setItem(CLE, JSON.stringify(etat));
    } catch (erreur) { /* plein ou interdit : le bloc se replie quand même */ }
  };
  const appliquer = (racine) => {
    const etat = lire();
    for (const bloc of racine.querySelectorAll("details[data-repliable]")) {
      if (etat[bloc.dataset.repliable]) {
        bloc.open = false;
      }
    }
  };
  appliquer(document);
  document.body.addEventListener("htmx:afterSettle", (evenement) => {
    appliquer(evenement.detail.elt);
  });
  // `toggle` ne remonte pas : on l'écoute à la descente.
  document.addEventListener("toggle", (evenement) => {
    const bloc = evenement.target;
    if (!bloc.matches || !bloc.matches("details[data-repliable]")) {
      return;
    }
    const etat = lire();
    if (bloc.open) {
      delete etat[bloc.dataset.repliable];
    } else {
      etat[bloc.dataset.repliable] = 1;
    }
    ecrire(etat);
  }, true);
  // Un lien vers un bloc replié (la barre de liens de la Visite) le rouvre :
  // sinon on descendrait jusqu'à un titre seul.
  const ouvrirCible = (cible) => {
    const bloc = cible && cible.closest && cible.closest("details[data-repliable]");
    if (bloc) {
      bloc.open = true;
    }
  };
  document.addEventListener("click", (evenement) => {
    const lien = evenement.target.closest("a[href^='#bloc-']");
    if (lien) {
      ouvrirCible(document.getElementById(lien.getAttribute("href").slice(1)));
    }
  });
  if (location.hash.startsWith("#bloc-")) {
    ouvrirCible(document.getElementById(location.hash.slice(1)));
  }
  document.addEventListener("click", (evenement) => {
    const bouton = evenement.target.closest("[data-replier-tout]");
    if (!bouton) {
      return;
    }
    const ouvrir = bouton.dataset.replierTout === "1";
    for (const bloc of document.querySelectorAll("details[data-repliable]")) {
      bloc.open = ouvrir;
    }
  });
})();
