"""Where to look for Ultima SEO AI customers, in which words.

Markets are ordered by commercial potential for a $19-$249/month SEO tool
sold in English and French first (the site's two main languages): large
agency markets with high SaaS spend, then French-speaking markets the
product and its founder serve natively, then the rest. Each search is
written in the market's own language: "agence SEO Lyon", not "SEO agency Lyon".

Phase 1 = agencies, phase 2 = + SEO freelancers/consultants,
phase 3 = + businesses running several sites. Run with a SERP provider:
`harvey discover --preset ultima --provider serper --estimate`.
"""

from __future__ import annotations

# market -> (language, cities)
MARKETS: dict[str, tuple[str, tuple[str, ...]]] = {
    "US": ("en", ("New York, NY", "Los Angeles, CA", "Chicago, IL", "Austin, TX", "Miami, FL")),
    "GB": ("en", ("London, United Kingdom", "Manchester, United Kingdom", "Bristol, United Kingdom")),
    "CA": ("en", ("Toronto, Canada", "Vancouver, Canada")),
    "AU": ("en", ("Sydney, Australia", "Melbourne, Australia")),
    "FR": ("fr", ("Paris, France", "Lyon, France", "Bordeaux, France", "Lille, France",
                  "Marseille, France", "Nantes, France")),
    "BE": ("fr", ("Bruxelles, Belgique",)),
    "CH": ("fr", ("Genève, Suisse", "Lausanne, Suisse")),
    "CA-QC": ("fr", ("Montréal, Canada",)),
    "MA": ("fr", ("Casablanca, Maroc", "Rabat, Maroc", "Marrakech, Maroc")),
    "AE": ("en", ("Dubai, United Arab Emirates",)),
    "IE": ("en", ("Dublin, Ireland",)),
    "ES": ("es", ("Madrid, España", "Barcelona, España")),
    "DE": ("de", ("Berlin, Deutschland", "München, Deutschland")),
}
DEFAULT_MARKETS = ("US", "GB", "CA", "AU", "FR", "BE", "CH", "CA-QC", "MA")

TERMS: dict[str, dict[int, tuple[str, ...]]] = {
    "en": {1: ("SEO agency", "digital marketing agency", "web design agency"),
           2: ("SEO consultant", "freelance SEO"),
           3: ("ecommerce company multiple websites",)},
    "fr": {1: ("agence SEO", "agence marketing digital", "agence web création site"),
           2: ("consultant SEO freelance",),
           3: ("e-commerce plusieurs sites",)},
    "es": {1: ("agencia SEO", "agencia de marketing digital"), 2: ("consultor SEO",), 3: ()},
    "de": {1: ("SEO Agentur", "Online Marketing Agentur"), 2: ("SEO Berater",), 3: ()},
}


def ultima_terms(language: str, phase: int) -> list[str]:
    by_phase = TERMS.get(language, TERMS["en"])
    out: list[str] = []
    for p in range(1, max(1, min(phase, 3)) + 1):
        out.extend(by_phase.get(p, ()))
    return out


def build_ultima_queries(config, cities=None, depth: int = 30, limit: int = 100,
                         markets=None, phase: int | None = None):
    """One DiscoveryQuery per (term in the market's language x city)."""
    from harvey.collectors.discover import DiscoveryQuery
    u = getattr(getattr(config, "commercial", None), "ultima", None)
    phase = phase or int(getattr(u, "discovery_phase", 1) or 1)
    queries = []
    if cities:
        # Cities given by hand: English and French terms, deduplicated.
        terms = list(dict.fromkeys(ultima_terms("en", phase) + ultima_terms("fr", phase)))
        for city in cities:
            for term in terms:
                queries.append(DiscoveryQuery(term=term, location=city, depth=depth,
                                              limit=limit, preset="ultima"))
        return queries
    for market in markets or DEFAULT_MARKETS:
        language, market_cities = MARKETS[market]
        for city in market_cities:
            for term in ultima_terms(language, phase):
                queries.append(DiscoveryQuery(term=term, location=city, depth=depth,
                                              limit=limit, preset="ultima"))
    return queries
