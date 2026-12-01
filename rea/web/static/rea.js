// Le seul script de l'application en dehors de HTMX : copier un texte dans
// le presse-papiers (le compte rendu du jour, à coller dans le DMI).
// Deux chemins : l'API du presse-papiers quand le navigateur l'accorde,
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
