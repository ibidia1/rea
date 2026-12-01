"""Les graphiques en SVG, écrits à la main — pas de bibliothèque de
graphiques : une version incompatible avec l'environnement du poste pouvait
faire tomber tout l'écran (remarque du service, 6 septembre). Repris de
`rea/ui/theme.py` (courbe, carte de contrôle, courbe en marches).

Chaque fonction rend un `Markup` prêt à insérer dans un gabarit ; tout
texte venu des données est échappé.
"""

from __future__ import annotations

from html import escape

from markupsafe import Markup

from .gabarits import nombre

ACCENT = "#2a5a8c"
ALERTE = "#b8352b"
DISCRET = "#6c6b66"
BORDURE = "#e2e2de"


def courbe(points: list[tuple[str, float]], *, hauteur: int = 160, couleur: str = ACCENT) -> Markup:
    """Une courbe simple ; `points` : (étiquette, valeur) dans l'ordre."""
    valeurs = [v for _e, v in points]
    if len(valeurs) < 2:
        return Markup('<p class="legende">Pas assez de points pour tracer une courbe.</p>')
    minimum, maximum = min(valeurs), max(valeurs)
    etendue = (maximum - minimum) or 1
    largeur, marge = 600, 8
    pas = (largeur - 2 * marge) / (len(points) - 1)
    coords = [(marge + i * pas,
               hauteur - marge - ((v - minimum) / etendue) * (hauteur - 2 * marge))
              for i, v in enumerate(valeurs)]
    poly = " ".join(f"{x:.1f},{y:.1f}" for x, y in coords)
    cercles = "".join(
        f'<circle cx="{x:.1f}" cy="{y:.1f}" r="3" fill="{couleur}">'
        f"<title>{escape(e)} : {escape(nombre(v))}</title></circle>"
        for (x, y), (e, v) in zip(coords, points))
    return Markup(
        f'<svg class="graphique" viewBox="0 0 {largeur} {hauteur}" preserveAspectRatio="none" '
        f'role="img" aria-label="Courbe de {escape(points[0][0])} à {escape(points[-1][0])}">'
        f'<line x1="{marge}" y1="{hauteur - marge}" x2="{largeur - marge}" y2="{hauteur - marge}" '
        f'stroke="{BORDURE}"/>'
        f'<polyline points="{poly}" fill="none" stroke="{couleur}" stroke-width="2" '
        'vector-effect="non-scaling-stroke"/>'
        f"{cercles}</svg>"
        f'<p class="legende">{escape(points[0][0])} → {escape(points[-1][0])} · '
        f"min {escape(nombre(minimum))} · max {escape(nombre(maximum))}</p>")


def carte_controle(points, centre: float, *, hauteur: int = 240) -> Markup:
    """Carte de contrôle p : bande des limites, moyenne en pointillé, série,
    signaux en rouge (avec leur texte en info-bulle)."""
    points = [p for p in points if p.n and p.proportion is not None]
    if len(points) < 2:
        return Markup('<p class="legende">Pas assez de mois pour tracer une carte.</p>')
    largeur, gauche, droite, haut, bas = 720, 40, 12, 10, 36
    plafond = min(1.0, max(max(p.limite_haute for p in points),
                           max(p.proportion for p in points)) * 1.1) or 1.0
    pas = (largeur - gauche - droite) / (len(points) - 1)

    def x(i): return gauche + i * pas
    def y(v): return haut + (1 - v / plafond) * (hauteur - haut - bas)

    bande = " ".join(f"{x(i):.1f},{y(p.limite_haute):.1f}" for i, p in enumerate(points))
    bande += " " + " ".join(f"{x(i):.1f},{y(p.limite_basse):.1f}"
                            for i, p in reversed(list(enumerate(points))))
    serie = " ".join(f"{x(i):.1f},{y(p.proportion):.1f}" for i, p in enumerate(points))
    cercles = "".join(
        f'<circle cx="{x(i):.1f}" cy="{y(p.proportion):.1f}" r="4.5" '
        f'fill="{ALERTE if p.signal else ACCENT}"><title>{escape(p.periode)} : '
        f"{p.evenements}/{p.n} ({p.proportion * 100:.0f} %)"
        f"{' — ' + escape(p.signal) if p.signal else ''}</title></circle>"
        for i, p in enumerate(points))
    graduations = "".join(
        f'<text x="{gauche - 6}" y="{y(v) + 4:.1f}" font-size="11" text-anchor="end" '
        f'fill="{DISCRET}">{v * 100:.0f} %</text>'
        f'<line x1="{gauche}" y1="{y(v):.1f}" x2="{largeur - droite}" y2="{y(v):.1f}" '
        f'stroke="{BORDURE}" stroke-width="0.5"/>' for v in (0, plafond / 2, plafond))
    etiquettes = "".join(
        f'<text x="{x(i):.1f}" y="{hauteur - bas + 16}" font-size="10" text-anchor="middle" '
        f'fill="{DISCRET}">{escape(p.periode[2:])}</text>' for i, p in enumerate(points))
    return Markup(
        f'<svg class="graphique" viewBox="0 0 {largeur} {hauteur}" role="img" '
        'aria-label="Carte de contrôle">'
        f'{graduations}<polygon points="{bande}" fill="{DISCRET}" fill-opacity="0.16"/>'
        f'<line x1="{gauche}" y1="{y(centre):.1f}" x2="{largeur - droite}" y2="{y(centre):.1f}" '
        f'stroke="{DISCRET}" stroke-dasharray="5 4"/>'
        f'<polyline points="{serie}" fill="none" stroke="{ACCENT}" stroke-width="2"/>'
        f"{cercles}{etiquettes}</svg>")


def courbe_escalier(temps: list[float], valeurs: list[float], *, unite_x: str = "j",
                    hauteur: int = 200) -> Markup:
    """Courbe en marches (Kaplan-Meier), l'axe des x proportionnel au temps ;
    `valeurs` en pourcentage."""
    if not temps:
        return Markup('<p class="legende">Pas de point à tracer.</p>')
    largeur, gauche, droite, haut, bas = 720, 40, 12, 10, 28
    t_max = max(temps) or 1

    def x(t): return gauche + t / t_max * (largeur - gauche - droite)
    def y(v): return haut + (1 - v / 100) * (hauteur - haut - bas)

    coords, precedent = [(x(0), y(0))], 0.0
    for t, v in zip(temps, valeurs):
        coords += [(x(t), y(precedent)), (x(t), y(v))]
        precedent = v
    marches = " ".join(f"{a:.1f},{b:.1f}" for a, b in coords)
    graduations = "".join(
        f'<text x="{gauche - 6}" y="{y(v) + 4:.1f}" font-size="11" text-anchor="end" '
        f'fill="{DISCRET}">{v} %</text>'
        f'<line x1="{gauche}" y1="{y(v):.1f}" x2="{largeur - droite}" y2="{y(v):.1f}" '
        f'stroke="{BORDURE}" stroke-width="0.5"/>' for v in (0, 50, 100))
    axe = "".join(
        f'<text x="{x(t):.1f}" y="{hauteur - 8}" font-size="10" text-anchor="middle" '
        f'fill="{DISCRET}">{escape(nombre(t))} {escape(unite_x)}</text>' for t in sorted(set(temps)))
    return Markup(
        f'<svg class="graphique" viewBox="0 0 {largeur} {hauteur}" role="img" '
        'aria-label="Courbe en marches">'
        f'{graduations}<polyline points="{marches}" fill="none" stroke="{ACCENT}" '
        f'stroke-width="2"/>{axe}</svg>')
