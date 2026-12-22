"""Ranking de fuentes web por confiabilidad.

Define una jerarquía de dominios fiables y provee `rank_source()` que
asigna un score normalizado (0.0–1.0) a cualquier URL según su dominio.
Sin dependencias externas.
"""

from __future__ import annotations

from urllib.parse import urlparse

# Dominios de alta confiabilidad agrupados por tier (1 = más confiable).
# Cada tier tiene un score que decrece exponencialmente.
_DOMAIN_TIERS: list[tuple[float, frozenset[str]]] = [
    (1.0, frozenset({
        # Institucional / oficial
        "gov", "edu", "ac.uk", "go.jp", "gob.ar",
    })),
    (0.9, frozenset({
        # Fuentes primarias y academicas
        "arxiv.org", "doi.org", "pubmed.ncbi.nlm.nih.gov",
        "scholar.google.com", "semanticscholar.org",
        "nature.com", "science.org", "ieee.org", "acm.org",
    })),
    (0.8, frozenset({
        # Repositorios de código y documentación técnica
        "github.com", "gitlab.com", "stackoverflow.com",
        "docs.python.org", "developer.mozilla.org",
        "crates.io", "npmjs.com", "pypi.org",
    })),
    (0.7, frozenset({
        # Medios técnicos de referencia
        "en.wikipedia.org", "es.wikipedia.org",
        "techcrunch.com", "arstechnica.com", "theverge.com",
        "wired.com", "ieee.org", "acm.org",
    })),
    (0.6, frozenset({
        # News / blogs técnicos reconocidos
        "medium.com", "dev.to", "hackernews.com",
        "news.ycombinator.com", "lobste.rs",
        "blog.google", "blog.github.com",
    })),
]

# Score por defecto para dominios no reconocidos.
_DEFAULT_SCORE = 0.4

# Suffixes de TLD que indican dominios institucionales
_INSTITUTIONAL_TLDS = frozenset({".gov", ".edu", ".gob", ".gov.co", ".edu.co"})


def _extract_domain(url: str) -> str:
    """Extrae el dominio raíz (sin www.) de una URL."""
    try:
        parsed = urlparse(url)
        host = (parsed.hostname or "").lower()
        if host.startswith("www."):
            host = host[4:]
        return host
    except Exception:
        return ""


def _matches_tier(domain: str, tier_domains: frozenset[str]) -> bool:
    """Chequea si el dominio coincide con algún patrón del tier."""
    if domain in tier_domains:
        return True
    # Chequear sufijos (ej. "docs.python.org" matchea si domain es
    # "docs.python.org/3.12" o si el tier tiene "python.org")
    for td in tier_domains:
        if domain.endswith("." + td) or td.endswith("." + domain):
            return True
    return False


def rank_source(url: str) -> float:
    """Devuelve un score de confiabilidad (0.0–1.0) para una URL.

    La jerarquía (de más a menos confiable):
    1. Institucional / académico (gov, edu) → 1.0
    2. Fuentes primarias (arxiv, PubMed, DOI) → 0.9
    3. Repositorios de código (GitHub, StackOverflow) → 0.8
    4. Referencias técnicas (Wikipedia, Ars Technica) → 0.7
    5. Blogs / news técnicos (Medium, HN) → 0.6
    6. Resto → 0.4
    """
    domain = _extract_domain(url)
    if not domain:
        return _DEFAULT_SCORE

    # Dominios institucionales por TLD (.gov, .edu, .gob)
    for tld in _INSTITUTIONAL_TLDS:
        if domain.endswith(tld):
            return 1.0

    for score, tier_domains in _DOMAIN_TIERS:
        if _matches_tier(domain, tier_domains):
            return score

    return _DEFAULT_SCORE


def format_source_rank(url: str, title: str = "") -> str:
    """Formatea una fuente con su ranking para mostrar al usuario."""
    score = rank_source(url)
    label = title or url
    if score >= 0.9:
        tier = "alta"
    elif score >= 0.7:
        tier = "media"
    else:
        tier = "baja"
    return f"[{tier} confiabilidad ({score:.1f})] {label} — {url}"
