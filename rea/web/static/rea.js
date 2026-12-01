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
