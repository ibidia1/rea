"""Recherche et indicateurs (SPEC §9). Droit « recherche ».

Les filtres vivent dans l'adresse de la page : une vue se recharge, se
partage, et revient telle quelle avec le bouton « précédent ».
"""

from __future__ import annotations

from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Request
from fastapi.responses import RedirectResponse
from starlette.datastructures import FormData

from ....services import export as export_service
from ....services import statistiques as stats
from ... import formulaires as f
from ... import session
from ...gabarits import rendre
from . import vue

routeur = APIRouter()

Chercheur = Depends(session.exiger("recherche"))


@routeur.get("/recherche")
def recherche(request: Request, compte: dict = Chercheur):
    base = session.base(request)
    q = request.query_params
    filtre, valeurs = vue.filtres(q)
    selection = stats.cohorte(base, filtre)
    vue_choisie = q.get("vue") if q.get("vue") in dict(vue.VUES) else "descriptif"
    contexte = {
        "o": vue.options(), "fv": valeurs, "resume": filtre.resume(), "n": len(selection),
        "vue": vue_choisie,
        # Les filtres seuls, pour garder la cohorte d'une vue à l'autre.
        "filtres_url": urlencode([(k, v) for k, v in q.multi_items()
                                  if k not in ("vue", "resultat", "famille", "facteur", "seuils",
                                               "produit")]),
        "filtres_items": [(k, v) for k, v in q.multi_items()
                          if k not in ("vue", "resultat", "famille", "facteur", "seuils", "produit")],
    }
    if selection:
        if vue_choisie == "descriptif":
            contexte["table"] = stats.table_1(base, selection)
        elif vue_choisie == "indicateurs":
            contexte["i"] = vue.indicateurs(base, selection)
        elif vue_choisie == "mois":
            contexte["m"] = vue.mois(base, selection)
        elif vue_choisie == "gravite":
            contexte["g"] = vue.gravite(base, selection)
        elif vue_choisie == "croisements":
            contexte["c"] = vue.croisements(base, selection, q)
        elif vue_choisie == "apyrexie":
            contexte["a"] = vue.apyrexie(base, selection, q.get("produit"))
        elif vue_choisie == "antibiotiques":
            contexte["atb"] = stats.consommation_antibiotiques(base, selection)
        elif vue_choisie == "qualite":
            contexte["qd"] = vue.qualite(base, selection)
    return rendre(request, "recherche/recherche.html", contexte, compte=compte)


@routeur.post("/recherche/export", dependencies=[session.Protege])
def exporter(request: Request, formulaire: FormData = Depends(f.lire), compte: dict = Chercheur):
    """Pseudonymisé : ni matricule, ni nom, ni date de naissance. Le texte
    libre ne part que si on le demande, et l'export le dit."""
    base = session.base(request)
    filtres_url = f.texte(formulaire, "filtres")
    from starlette.datastructures import QueryParams

    filtre, _v = vue.filtres(QueryParams(filtres_url))
    selection = stats.cohorte(base, filtre)
    motif = f.texte(formulaire, "motif")
    if f.texte(formulaire, "action") == "geler":
        gel = export_service.geler(base, motif=motif or "analyse", utilisateur_id=compte["id"])
        session.annoncer(request, f"Base gelée : {gel['fichier']} ({gel['nb_sejours']} séjours). "
                                  "Ce gel garde l'état exact ayant servi à l'analyse.")
    else:
        dossier = export_service.exporter(
            base, sejour_ids=[s["id"] for s in selection],
            avec_texte_libre=f.coche(formulaire, "texte_libre"),
            motif=motif or filtre.resume(), utilisateur_id=compte["id"])
        session.annoncer(request, f"Export écrit dans {dossier}. Un export reste une donnée de "
                                  "santé : il se conserve et se transmet comme telle.")
    return RedirectResponse(f"/recherche?vue=export&{filtres_url}", status_code=303)
