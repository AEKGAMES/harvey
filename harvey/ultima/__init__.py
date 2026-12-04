"""Ultima SEO AI prospecting: knowledge, qualification, discovery, links, writing, funnel.

Everything here only runs while Ultima SEO AI is the active commercial
project (harvey/commercial.py). Pure functions where possible, so they are
tested without network or model calls.
"""

PRODUCT_NAME = "Ultima SEO AI"


def is_ultima(config) -> bool:
    """Is Harvey configured to sell Ultima SEO AI right now?"""
    from harvey.commercial import ULTIMA, active_project
    product = getattr(getattr(config, "product", None), "name", "") or ""
    return active_project(config) == ULTIMA and "ultima seo" in product.lower()
