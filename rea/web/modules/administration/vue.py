"""Ce que les pages d'administration affichent, et la lecture de leurs
formulaires — sans Streamlit, repris de `rea/ui/administration.py` et
`rea/ui/comptes.py`.

Les éditeurs de protocoles et de règles réécrivent des **fichiers** (les
dossiers `protocoles/` et `regles/`), jamais la base : le fichier reste la
vérité, l'éditeur ne fait que l'écrire pour qui n'a pas de raison d'ouvrir
un éditeur de texte.
"""

from __future__ import annotations

import json
import re
import unicodedata

from .... import aides, listes, protocoles
from ....models import droits as dom_droits
from ....models import regles as regles_dom

# (code, libellé, droit exigé — None : tout compte qui ouvre l'administration)
SECTIONS = (
    ("comptes", "Comptes", "comptes"),
    ("sauvegardes", "Sauvegardes", None),
    ("journal", "Journal", None),
    ("fiches", "Fiches imprimées", None),
    ("referentiels", "Référentiels", None),
    ("etiquettes", "Étiquettes des lits", None),
    ("molecules", "Molécules", None),
    ("essai", "Essayer un rôle", "comptes"),
    ("protocoles", "Protocoles", "protocoles"),
    ("regles", "Règles d'aide", "protocoles"),
)

DROITS_LISIBLES = {
    "dossier_lire": "voir les dossiers",
    "dossier_ecrire": "modifier les dossiers (prescrit, bilans, évolution)",
    "protocoles": "écrire et signer les protocoles",
    "comptes": "gérer les comptes",
    "administrations": "cocher les traitements donnés",
    "constantes": "saisir la surveillance horaire",
    "supervision": "voir l'écran du surveillant",
    "recherche": "cohortes et indicateurs",
}

ACTIONS_JOURNAL = {
    "creation": ("Création", "ok"), "modification": ("Modification", "info"),
    "suppression": ("Suppression", "alerte"), "restauration": ("Restauration", "attention"),
    "forcage_coherence": ("Enregistré malgré un avertissement", "attention"),
}

LIBELLE_DECLENCHEUR = {
    "region_traumatique": "À l'admission — région traumatique",
    "motif": "À l'admission — motif d'entrée",
    "regle": "Quand une règle d'aide se déclenche (hypokaliémie, fièvre…)",
    "aucun": "Jamais proposé automatiquement",
}

OPERATEURS = ("<", "<=", ">", ">=", "=", "!=", "renseigne", "non_renseigne", "vrai", "faux")
SANS_VALEUR = ("renseigne", "non_renseigne", "vrai", "faux")
NB_CONDITIONS = 4
NB_LIGNES_PROTOCOLE = 6
NB_EXPLORATIONS = 4


def sections(peut) -> list[tuple[str, str]]:
    return [(code, libelle) for code, libelle, droit in SECTIONS if droit is None or peut(droit)]


def taille(octets: int) -> str:
    if octets < 1024 * 1024:
        return f"{octets / 1024:.0f} Ko"
    return f"{octets / (1024 * 1024):.1f} Mo".replace(".", ",")


def quand(iso: str | None) -> str:
    """« 2026-11-30T14:05:12 » → « 30/11/2026 à 14:05 »."""
    if not iso:
        return "—"
    jour, _, heure = iso.partition("T")
    a, m, j = (jour.split("-") + ["", "", ""])[:3]
    return f"{j}/{m}/{a}" + (f" à {heure[:5]}" if heure else "")


def description_du_role(role: str) -> str:
    droits = sorted(dom_droits.droits_du_role(role))
    return ", ".join(DROITS_LISIBLES.get(d, d) for d in droits) or "aucun droit"


def roles() -> list[dict]:
    return [{"code": r, "libelle": dom_droits.libelle(r), "peut": description_du_role(r)}
            for r in dom_droits.roles()]


def etat_du_code(compte: dict) -> tuple[str, str]:
    if not compte["pin"]:
        return "sans code d'accès", "alerte"
    if compte["code_provisoire"]:
        return "code provisoire — pas encore changé", "attention"
    return "code d'accès posé", ""


def journal(lignes: list[dict]) -> list[dict]:
    rendu = []
    for ligne in lignes:
        libelle, sens = ACTIONS_JOURNAL.get(ligne["action"], (ligne["action"], ""))
        details = ligne.get("details") or ""
        try:
            details = ", ".join(f"{k} = {v}" for k, v in json.loads(details).items()
                                if v not in (None, ""))
        except (ValueError, AttributeError):
            pass
        rendu.append({"date": quand(ligne.get("date_heure")),
                      "utilisateur": ligne.get("utilisateur_nom") or "—",
                      "table": ligne["table_cible"], "action": libelle, "sens": sens,
                      "details": details[:160]})
    return rendu


# -- protocoles -------------------------------------------------------------------

#: Longueur maximale d'un identifiant de fichier : un nom plus long que ce que
#: le système de fichiers accepte (255 octets) faisait une erreur 500.
LONGUEUR_SLUG = 60


def slug(texte: str) -> str:
    """Un identifiant de fichier sûr : minuscules, chiffres, soulignés — c'est
    aussi ce qui interdit d'écrire hors du dossier (« ../ » n'y survit pas)."""
    sans_accents = "".join(c for c in unicodedata.normalize("NFD", texte or "")
                           if unicodedata.category(c) != "Mn")
    propre = re.sub(r"[^a-z0-9_]+", "_", sans_accents.lower()).strip("_")
    return propre[:LONGUEUR_SLUG].rstrip("_")


def protocoles_installes() -> list[dict]:
    rendu = []
    for p in protocoles.tous_les_protocoles():
        declencheur = p.declencheur or {}
        rendu.append({
            "code": p.code, "titre": p.titre, "valide": bool(p.valide and p.signe_par),
            "lignes": [
                f"Version {p.version} du {p.date_version}",
                f"Validé — signé par {p.signe_par}" if p.valide and p.signe_par
                else "Brouillon — non proposé à l'écran",
                f"{LIBELLE_DECLENCHEUR.get(declencheur['type'], declencheur['type'])} : "
                f"{declencheur.get('valeur')}" if declencheur.get("type")
                else "Aucun déclencheur — jamais proposé automatiquement",
                f"{len(p.lignes_prescription)} lignes de prescription, "
                f"{len(p.explorations_proposees)} explorations, {len(p.consignes)} consignes",
            ],
        })
    return rendu


def options_protocole() -> dict:
    return {
        "regions": [(c, listes.libelle(listes.REGIONS_TRAUMATIQUES, c))
                    for c in listes.codes(listes.REGIONS_TRAUMATIQUES)],
        "motifs": [(c, listes.libelle_motif(c)) for c, _l, _g in listes.motifs_a_plat()],
        "regles": sorted({r.code for r in aides.toutes_les_regles()}),
        "voies": [(c, listes.VOIES[c]["titre"]) for c in listes.ORDRE_VOIES],
        "unites": list(listes.UNITES),
        "rythmes": [(c, listes.libelle(listes.RYTHMES, c)) for c in listes.codes(listes.RYTHMES)],
        "explorations": [(c, v["libelle"]) for c, v in listes.TYPES_EXPLORATION.items()],
        "declencheurs": list(LIBELLE_DECLENCHEUR.items()),
    }


def protocole_vide() -> dict:
    return {"code": "", "titre": "", "decl_type": "aucun", "decl_valeur": "",
            "lignes": [{} for _ in range(NB_LIGNES_PROTOCOLE)],
            "explorations": [{} for _ in range(NB_EXPLORATIONS)],
            "consignes": "", "valide": False, "signe_par": ""}


def protocole_en_formulaire(code: str) -> dict:
    p = protocoles.lire_fichier(code)
    declencheur = p.get("declencheur") or {}
    lignes = [{k: "" if v is None else str(v) for k, v in ligne.items()}
              for ligne in p.get("lignes_prescription", [])[:NB_LIGNES_PROTOCOLE]]
    explorations = list(p.get("explorations_proposees", [])[:NB_EXPLORATIONS])
    return {
        "code": code, "titre": p.get("titre", ""),
        "decl_type": declencheur.get("type") or "aucun",
        "decl_valeur": declencheur.get("valeur") or "",
        "lignes": lignes + [{} for _ in range(NB_LIGNES_PROTOCOLE - len(lignes))],
        "explorations": explorations + [{} for _ in range(NB_EXPLORATIONS - len(explorations))],
        "consignes": "\n".join(p.get("consignes", [])),
        "valide": bool(p.get("valide")), "signe_par": p.get("signe_par") or "",
    }


def lire_protocole(form) -> dict:
    """Le formulaire tel que saisi (pour le réafficher en cas d'erreur)."""
    decl_type = form.get("decl_type") or "aucun"
    return {
        "code": (form.get("code") or "").strip(), "titre": (form.get("titre") or "").strip(),
        "decl_type": decl_type if decl_type in LIBELLE_DECLENCHEUR else "aucun",
        "decl_valeur": form.get(f"decl_valeur_{decl_type}") or "",
        "lignes": [{cle: (form.get(f"l{i}_{cle}") or "").strip()
                    for cle in ("voie", "produit", "dose", "unite", "rythme", "vitesse", "note")}
                   for i in range(NB_LIGNES_PROTOCOLE)],
        "explorations": [{cle: (form.get(f"e{i}_{cle}") or "").strip()
                          for cle in ("type", "delai", "libelle")}
                         for i in range(NB_EXPLORATIONS)],
        "consignes": form.get("consignes") or "",
        "valide": form.get("valide") == "1", "signe_par": (form.get("signe_par") or "").strip(),
    }


def contenu_protocole(saisi: dict, ancien: dict) -> dict:
    """Le fichier à écrire. Un champ vide reste vide — jamais deviné."""
    lignes = []
    for l in saisi["lignes"]:
        if l["voie"] in listes.VOIES and l["produit"]:
            lignes.append({cle: v for cle, v in l.items() if v})
    explorations = [
        {"type": e["type"], "delai": e["delai"],
         "libelle": e["libelle"] or listes.TYPES_EXPLORATION[e["type"]]["libelle"]}
        for e in saisi["explorations"] if e["type"] in listes.TYPES_EXPLORATION]
    declencheur = ({"type": saisi["decl_type"], "valeur": saisi["decl_valeur"]}
                   if saisi["decl_type"] != "aucun" and saisi["decl_valeur"] else {})
    contenu = {
        "titre": saisi["titre"],
        "signe_par": saisi["signe_par"] or None,
        "valide": bool(saisi["valide"] and saisi["signe_par"]),
        "declencheur": declencheur, "lignes_prescription": lignes,
        "explorations_proposees": explorations,
        "consignes": [c.strip() for c in saisi["consignes"].splitlines() if c.strip()],
        "note": ancien.get("note", "Créé ou modifié depuis l'éditeur de protocoles."),
    }
    # La version d'avant, que `protocoles.enregistrer` incrémente (posée à
    # part : une clé « version » dans un dictionnaire de page masquerait le
    # numéro du logiciel — voir le test qui le garde).
    contenu["version"] = ancien.get("version", "")
    return contenu


# -- règles d'aide ------------------------------------------------------------------

def valeur_typee(texte: str):
    """Nombre si possible, texte sinon : les barèmes comparent aussi bien des
    seuils (100) que des catégories (« aucune »)."""
    texte = (texte or "").strip()
    if not texte:
        return None
    try:
        return int(texte)
    except ValueError:
        pass
    try:
        return float(texte.replace(",", "."))
    except ValueError:
        return texte


def jeux_de_regles() -> list[dict]:
    rendu = []
    for jeu in aides.inventaire():
        lignes = [f"Version {jeu['version']} · {jeu['nb']} règles",
                  f"Validé — signé par {jeu['signe_par']}" if jeu["valide"] and jeu["signe_par"]
                  else "En service mais non signé — à valider par un senior"]
        if jeu["source"]:
            lignes.append(jeu["source"])
        rendu.append({"titre": jeu["titre"], "valide": jeu["valide"], "lignes": lignes})
    return rendu


def regle_vide() -> dict:
    return {"code": "", "libelle": "", "message": "", "gravite": "attention", "source": "",
            "combinaison": "et",
            "conditions": [{"fait": "", "op": "", "valeur": "", "test": ""}
                           for _ in range(NB_CONDITIONS)]}


def regle_en_formulaire(regle: dict) -> dict:
    conditions = [{"fait": c.get("fait", ""), "op": c.get("op", ""),
                   "valeur": "" if "valeur" not in c else str(c["valeur"]), "test": ""}
                  for c in regle.get("conditions", [])[:NB_CONDITIONS]]
    return {"code": regle["code"], "libelle": regle.get("libelle", ""),
            "message": regle.get("message", ""), "gravite": regle.get("gravite", "attention"),
            "source": regle.get("source", ""),
            "combinaison": "ou" if regle.get("combinaison") == "ou" else "et",
            "conditions": conditions + [{"fait": "", "op": "", "valeur": "", "test": ""}
                                        for _ in range(NB_CONDITIONS - len(conditions))]}


def lire_regle(form) -> dict:
    return {
        "code": (form.get("code") or "").strip(), "libelle": (form.get("libelle") or "").strip(),
        "message": (form.get("message") or "").strip(),
        "gravite": form.get("gravite") if form.get("gravite") in ("alerte", "attention", "info")
        else "attention",
        "source": (form.get("source") or "").strip(),
        "combinaison": "ou" if form.get("combinaison") == "ou" else "et",
        "conditions": [{"fait": form.get(f"c{i}_fait") or "", "op": form.get(f"c{i}_op") or "",
                        "valeur": form.get(f"c{i}_valeur") or "",
                        "test": form.get(f"c{i}_test") or ""} for i in range(NB_CONDITIONS)],
    }


def conditions_de(saisie: dict) -> list[dict]:
    faits = {f for f, _l in regles_dom.FAITS_CONNUS}
    conditions = []
    for c in saisie["conditions"]:
        if c["fait"] not in faits or c["op"] not in OPERATEURS:
            continue
        cond = {"fait": c["fait"], "op": c["op"]}
        if c["op"] not in SANS_VALEUR:
            valeur = valeur_typee(c["valeur"])
            if valeur is None:
                continue
            cond["valeur"] = valeur
        conditions.append(cond)
    return conditions


def tester(saisie: dict) -> bool | None:
    """La règle se déclencherait-elle avec les valeurs d'essai ? None si
    aucune condition complète."""
    conditions = conditions_de(saisie)
    if not conditions:
        return None
    faits = {}
    for c in saisie["conditions"]:
        brut = c["test"].strip()
        if not brut or not c["fait"]:
            continue
        minuscule = brut.lower()
        faits[c["fait"]] = (True if minuscule in ("vrai", "oui", "true")
                            else False if minuscule in ("faux", "non", "false")
                            else valeur_typee(brut))
    regle = regles_dom.Regle.depuis_dict({
        "code": "essai", "libelle": "essai", "message": "", "conditions": conditions,
        "combinaison": saisie["combinaison"]})
    return regles_dom.declenchee(regle, faits)


# -- étiquettes des lits -----------------------------------------------------------------

def adresse_valide(adresse: str | None) -> str | None:
    """« http://192.168.1.10:8502 » : un schéma http(s) et un hôte, rien
    d'autre (pas de chemin, pas d'identifiant) — c'est ce qui sera imprimé."""
    from urllib.parse import urlsplit

    if not adresse:
        return None
    morceaux = urlsplit(adresse.strip())
    if morceaux.scheme not in ("http", "https") or not morceaux.hostname or morceaux.username \
            or morceaux.path not in ("", "/") or morceaux.query or morceaux.fragment:
        return None
    return f"{morceaux.scheme}://{morceaux.netloc}"


def etiquettes(adresse: str, nb_lits: int) -> list[dict]:
    """Un QR par lit : il ne contient que l'adresse de la page du lit, aucune
    donnée de patient (Dossier NéoParcours §13.6). Lu par l'appareil photo du
    téléphone, ce qui marche en HTTP ; la page demande la connexion."""
    import segno
    from markupsafe import Markup

    rendu = []
    for lit in range(1, nb_lits + 1):
        url = f"{adresse}/lit/{lit}"
        qr = segno.make(url, error="m", micro=False)
        rendu.append({"lit": lit, "url": url,
                      "svg": Markup(qr.svg_inline(scale=5, border=2, dark="#111", omitsize=True))})
    return rendu
