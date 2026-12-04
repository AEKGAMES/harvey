"""Tracked links to ultimaseoai.com — plain UTM parameters, no redirect.

A redirect through another domain would hide where the click goes and hurt
the sending domain's reputation, so the link IS the destination, with
utm_source/medium/campaign/content the site's analytics already read.
"""

import re
from datetime import date
from urllib.parse import urlencode, urlparse, urlunparse, parse_qsl

DEFAULT_URL = "https://www.ultimaseoai.com/en/"
_SLUG = re.compile(r"[^a-z0-9]+")


def slug(*parts: str) -> str:
    return _SLUG.sub("-", "-".join(p for p in parts if p).lower()).strip("-")[:60]


def campaign_slug(segment: str, language: str, when: date | None = None) -> str:
    """ultima-seo-agency-fr-2026-12: one per segment x language x month."""
    when = when or date.today()
    return slug("ultima", segment or "general", language or "en", f"{when:%Y-%m}")


def base_url(config=None, language: str = "") -> str:
    u = getattr(getattr(config, "commercial", None), "ultima", None)
    localized = getattr(u, "localized_urls", None) or {"fr": "https://www.ultimaseoai.com/fr/"}
    if language and language in localized:
        return localized[language]
    return getattr(u, "site_url", "") or DEFAULT_URL


def tracked_link(config=None, *, language: str = "", campaign: str, content: str = "") -> str:
    u = getattr(getattr(config, "commercial", None), "ultima", None)
    url = urlparse(base_url(config, language))
    query = dict(parse_qsl(url.query))
    query.update({
        "utm_source": getattr(u, "utm_source", "") or "harvey",
        "utm_medium": getattr(u, "utm_medium", "") or "email",
        "utm_campaign": campaign,
    })
    if content:
        query["utm_content"] = content
    return urlunparse(url._replace(query=urlencode(query)))


def is_ultima_link(link: str) -> bool:
    host = (urlparse(link).hostname or "").lower()
    return host in ("ultimaseoai.com", "www.ultimaseoai.com", "app.ultimaseoai.com")
