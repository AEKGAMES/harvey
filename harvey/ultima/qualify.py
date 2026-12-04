"""Who is worth writing to about Ultima SEO AI, and why.

Deterministic and explainable: every point of the score comes from a line of
the prospect's own website (or its tech stack), and every reason says which.
Nothing is guessed: an unknown country stays "", an unknown decision maker
stays "". Pure functions; `qualify_companies` is the only one that fetches.
"""

from __future__ import annotations

import logging
import re
from urllib.parse import urlparse

logger = logging.getLogger("harvey.ultima.qualify")

# ── Segments, most valuable first. Words in the main languages we prospect in.
SEGMENTS: dict[str, dict] = {
    "seo_agency": {
        "priority": 1, "base": 40,
        "words": ("seo agency", "seo company", "seo services agency", "agence seo",
                  "agence de référencement", "agence referencement", "référencement naturel",
                  "agencia seo", "agencia de posicionamiento", "seo-agentur", "seo agentur",
                  "agenzia seo", "agência de seo", "agencia de seo", "seo bureau", "seo-bureau",
                  "وكالة سيو"),
    },
    "digital_marketing_agency": {
        "priority": 1, "base": 35,
        "words": ("digital marketing agency", "online marketing agency", "growth agency",
                  "performance marketing agency", "agence marketing digital",
                  "agence de marketing digital", "agence webmarketing", "agence web marketing",
                  "agencia de marketing digital", "online-marketing-agentur",
                  "online marketing agentur", "agenzia di marketing digitale",
                  "agência de marketing digital", "inbound marketing agency",
                  "وكالة تسويق رقمي"),
    },
    "web_agency": {
        "priority": 1, "base": 30,
        "words": ("web design agency", "web agency", "website design", "web development agency",
                  "wordpress agency", "agence web", "création de site", "creation de site",
                  "agence digitale", "diseño web", "agencia web", "webagentur", "webdesign agentur",
                  "realizzazione siti", "agência web", "criação de sites", "webbureau"),
    },
    "communication_agency": {
        "priority": 2, "base": 25,
        "words": ("communication agency", "creative agency", "branding agency",
                  "agence de communication", "agence de com", "agencia de comunicación",
                  "kommunikationsagentur", "werbeagentur", "agenzia di comunicazione",
                  "agência de comunicação"),
    },
    "seo_freelancer": {
        "priority": 2, "base": 30,
        "words": ("seo consultant", "freelance seo", "seo freelancer", "consultant seo",
                  "consultante seo", "consultor seo", "seo-berater", "seo berater",
                  "consulente seo", "seo specialist", "référenceur"),
    },
    "multi_site_business": {
        "priority": 3, "base": 15,
        "words": ("our brands", "nos marques", "our websites", "nos sites", "online store",
                  "boutique en ligne", "e-shop", "webshop", "tienda online", "woocommerce"),
    },
}

OFFERS_SEO = ("seo", "search engine optimi", "référencement", "referencement", "posicionamiento",
              "suchmaschinenoptimierung", "posizionamento", "otimização de sites")
CONTENT_WORDS = ("content marketing", "blog writing", "copywriting", "content writing",
                 "rédaction web", "redaction web", "rédaction seo", "création de contenu",
                 "redacción", "contenidos", "content-marketing", "texterstellung",
                 "scrittura contenuti", "produção de conteúdo")
CLIENT_WORDS = ("our clients", "our customers", "case studies", "case study", "portfolio",
                "nos clients", "nos références", "références clients", "études de cas",
                "nuestros clientes", "casos de éxito", "unsere kunden", "referenzen",
                "i nostri clienti", "nossos clientes", "clients we", "trusted by")
REPORTING_WORDS = ("reporting", "monthly report", "rapport mensuel", "rapports", "dashboard",
                   "informe", "bericht")
AI_WORDS = ("generative engine", "geo ", "ai search", "chatgpt", "llm", "ai overview",
            "recherche ia", "intelligence artificielle", "ia générative")
DECISION_TITLES = ("founder", "co-founder", "ceo", "owner", "managing director", "director",
                   "head of seo", "seo director", "seo lead", "fondateur", "fondatrice",
                   "gérant", "gérante", "directeur", "directrice", "président", "fundador",
                   "director general", "geschäftsführer", "inhaber", "titolare", "sócio")

# Never prospected: marketplaces, directories, and competing SEO software.
EXCLUDED_DOMAINS = ("clutch.co", "sortlist", "upwork.com", "fiverr.com", "malt.", "goodfirms",
                    "designrush", "agencyspotter", "semrush.com", "ahrefs.com", "moz.com",
                    "surferseo.com", "yoast.com", "rankmath.com", "jasper.ai", "writesonic.com",
                    "linkedin.com", "facebook.com", "instagram.com", "indeed.", "glassdoor.",
                    "pagesjaunes", "yelp.", "wikipedia.org")
COMPETITOR_WORDS = ("seo software", "seo tool for", "seo platform", "ai writer", "ai content tool",
                    "start your free trial", "plans & pricing", "api for seo")
PARKED_WORDS = ("domain is for sale", "domaine est à vendre", "buy this domain",
                "parked free", "coming soon", "under construction", "site en construction")

TLD_COUNTRY = {
    "fr": "FR", "be": "BE", "ch": "CH", "ca": "CA", "ma": "MA", "tn": "TN", "dz": "DZ",
    "sn": "SN", "ci": "CI", "lu": "LU", "uk": "GB", "ie": "IE", "au": "AU", "nz": "NZ",
    "us": "US", "de": "DE", "at": "AT", "nl": "NL", "es": "ES", "mx": "MX", "ar": "AR",
    "co": "CO", "cl": "CL", "it": "IT", "pt": "PT", "br": "BR", "ae": "AE", "sa": "SA",
    "qa": "QA", "za": "ZA", "in": "IN", "sg": "SG", "se": "SE", "dk": "DK", "no": "NO",
    "pl": "PL",
}
COUNTRY_LANGUAGE = {
    "FR": "fr", "BE": "fr", "CH": "fr", "MA": "fr", "TN": "fr", "DZ": "fr", "SN": "fr",
    "CI": "fr", "LU": "fr", "DE": "de", "AT": "de", "NL": "nl", "ES": "es", "MX": "es",
    "AR": "es", "CO": "es", "CL": "es", "IT": "it", "PT": "pt", "BR": "pt",
}
SUPPORTED_LANGUAGES = ("en", "fr", "es", "de", "it", "pt", "nl", "ar")
COUNTRY_NAMES = {
    "united states": "US", "usa": "US", "united kingdom": "GB", "uk": "GB", "england": "GB",
    "canada": "CA", "australia": "AU", "ireland": "IE", "france": "FR", "belgique": "BE",
    "belgium": "BE", "suisse": "CH", "switzerland": "CH", "maroc": "MA", "morocco": "MA",
    "germany": "DE", "deutschland": "DE", "spain": "ES", "españa": "ES", "italy": "IT",
    "italia": "IT", "portugal": "PT", "netherlands": "NL", "uae": "AE",
    "united arab emirates": "AE", "dubai": "AE", "london": "GB", "paris": "FR",
    "new york": "US", "toronto": "CA", "montréal": "CA", "montreal": "CA", "sydney": "AU",
    "casablanca": "MA", "madrid": "ES", "berlin": "DE", "amsterdam": "NL", "milan": "IT",
    "lisbon": "PT", "lyon": "FR", "bruxelles": "BE", "brussels": "BE", "genève": "CH",
}

# Segment -> the angles that fit it, best first (see the knowledge file).
SEGMENT_ANGLES = {
    "seo_agency": ("multi_site_agency", "content_production", "client_reporting", "technical_audit"),
    "digital_marketing_agency": ("content_production", "client_reporting", "multi_site_agency"),
    "web_agency": ("web_agency_upsell", "content_production", "technical_audit"),
    "communication_agency": ("web_agency_upsell", "content_production"),
    "seo_freelancer": ("freelancer_scale", "technical_audit", "content_production"),
    "multi_site_business": ("multi_site_business", "content_production"),
}
ANGLES = ("multi_site_agency", "content_production", "technical_audit", "client_reporting",
          "web_agency_upsell", "freelancer_scale", "multi_site_business", "ai_search_visibility")


def _has(text: str, words) -> list[str]:
    return [w for w in words if w in text]


def _host(url_or_domain: str) -> str:
    raw = (url_or_domain or "").strip().lower()
    if "://" not in raw:
        raw = "http://" + raw
    host = urlparse(raw).hostname or ""
    return host[4:] if host.startswith("www.") else host


def detect_country(domain: str, location: str = "", text: str = "") -> str:
    loc = (location or "").lower()
    for name, code in COUNTRY_NAMES.items():
        if re.search(r"(?<![a-z])" + re.escape(name) + r"(?![a-z])", loc):
            return code
    host = _host(domain)
    tld = host.rsplit(".", 1)[-1] if "." in host else ""
    if tld in TLD_COUNTRY and tld not in ("co",):
        return TLD_COUNTRY[tld]
    if host.endswith(".co.uk"):
        return "GB"
    return ""


def detect_language(html: str, country: str = "", text: str = "") -> str:
    m = re.search(r"<html[^>]*\blang\s*=\s*[\"']?([a-zA-Z]{2})", html or "", re.I)
    if m and m.group(1).lower() in SUPPORTED_LANGUAGES:
        return m.group(1).lower()
    if country in COUNTRY_LANGUAGE:
        return COUNTRY_LANGUAGE[country]
    t = f" {text.lower()} "
    if sum(t.count(w) for w in (" nous ", " notre ", " vos ", " pour ", " avec ")) >= 4:
        return "fr"
    if sum(t.count(w) for w in (" para ", " nuestro ", " con ", " los ")) >= 4:
        return "es"
    return "en" if text else ""


def site_findings(html: str, text: str) -> list[str]:
    """Things a visitor can check on THEIR homepage. Only facts, no guesses."""
    findings = []
    if not html:
        return findings
    title = re.search(r"<title[^>]*>(.*?)</title>", html, re.I | re.S)
    title_text = re.sub(r"\s+", " ", title.group(1)).strip() if title else ""
    if not title_text:
        findings.append("homepage has no <title>")
    elif len(title_text) > 65:
        findings.append(f"homepage title is {len(title_text)} characters (likely truncated in Google)")
    if not re.search(r"<meta[^>]+name\s*=\s*[\"']description[\"'][^>]*content\s*=\s*[\"'][^\"']{20,}",
                     html, re.I):
        findings.append("homepage has no meta description")
    h1 = len(re.findall(r"<h1[\s>]", html, re.I))
    if h1 == 0:
        findings.append("homepage has no H1 heading")
    elif h1 > 1:
        findings.append(f"homepage has {h1} H1 headings")
    if not re.search(r"href\s*=\s*[\"'][^\"']*/(blog|actualites|actualités|news|articles|insights|ressources|resources)\b",
                     html, re.I):
        findings.append("no blog or articles section linked from the homepage")
    if re.search(r"<html[^>]*\blang\s*=", html, re.I) is None:
        findings.append("no lang attribute on the page")
    return findings


def qualify(*, name: str = "", domain: str = "", html: str = "", text: str = "",
            description: str = "", location: str = "", industry: str = "",
            tech_stack=(), contacts=()) -> dict:
    """One company's fit for Ultima SEO AI. Pure: no network, no model."""
    corpus = " ".join([name or "", description or "", industry or "", text or ""]).lower()
    host = _host(domain)
    result = {
        "segment": "", "language": "", "country": "", "score": 0, "offers_seo": False,
        "disqualified": False, "disqualify_reason": "", "services": [], "opportunities": [],
        "reasons": [], "decision_maker": "", "decision_maker_title": "", "angles": [],
    }

    if any(x in host for x in EXCLUDED_DOMAINS):
        result.update(disqualified=True, disqualify_reason="directory, marketplace or SEO software vendor")
        return result
    if _has(corpus, PARKED_WORDS) and len(corpus) < 600:
        result.update(disqualified=True, disqualify_reason="parked or unfinished website")
        return result
    if not corpus.strip():
        result.update(disqualified=True, disqualify_reason="nothing readable on the website")
        return result

    # Segment: the most specific match wins (priority, then number of hits).
    best, best_hits = "", []
    for seg, spec in SEGMENTS.items():
        hits = _has(corpus, spec["words"])
        if hits and (not best or (spec["priority"], -len(hits)) < (SEGMENTS[best]["priority"], -len(best_hits))):
            best, best_hits = seg, hits
    seo_hits = [w for w in OFFERS_SEO if re.search(r"(?<![a-z])" + re.escape(w), corpus)]
    if not best and seo_hits and _has(corpus, ("agency", "agence", "agencia", "agentur", "agenzia")):
        best, best_hits = "seo_agency", seo_hits[:1]
    competitor = _has(corpus, COMPETITOR_WORDS)
    if len(competitor) >= 2 and not best:
        result.update(disqualified=True, disqualify_reason="looks like competing SEO software")
        return result
    if not best:
        result.update(disqualified=True,
                      disqualify_reason="not an agency, SEO professional or multi-site business")
        return result

    score = SEGMENTS[best]["base"]
    reasons = [f"segment {best.replace('_', ' ')} (site says: \"{best_hits[0]}\")"]
    services = []
    offers_seo = bool(seo_hits)
    if offers_seo:
        score += 15
        services.append("SEO")
        reasons.append("already sells SEO, so it understands the work Ultima speeds up")
    content = _has(corpus, CONTENT_WORDS)
    if content:
        score += 10
        services.append("content writing")
        reasons.append(f"sells content (\"{content[0]}\"): article drafts with approval fit")
    stack = {str(t).lower() for t in (tech_stack or ())}
    if "wordpress" in stack or "woocommerce" in stack or "wp-content" in (html or "").lower():
        score += 8
        reasons.append("its own site runs WordPress: publishing integration is available")
        if "woocommerce" in stack:
            services.append("e-commerce")
    clients = _has(corpus, CLIENT_WORDS)
    if clients:
        score += 10
        reasons.append(f"shows client work (\"{clients[0]}\"): manages several sites")
    if _has(corpus, REPORTING_WORDS):
        score += 5
        services.append("reporting")
        reasons.append("mentions client reporting: white-label PDF reports fit")
    if _has(corpus, AI_WORDS):
        score += 3
        reasons.append("talks about AI / AI search")
    if _has(corpus, ("web design", "création de site", "website design", "diseño web", "webdesign")):
        services.append("web design")
    findings = site_findings(html, text)
    if findings:
        score += min(8, 2 * len(findings))

    # Decision maker: only from contacts actually found, never invented.
    for c in contacts or ():
        title = (getattr(c, "title", "") or "").lower()
        name_ = " ".join(x for x in (getattr(c, "first_name", ""), getattr(c, "last_name", "")) if x).strip()
        if name_ and any(t in title for t in DECISION_TITLES):
            result["decision_maker"] = name_
            result["decision_maker_title"] = getattr(c, "title", "")
            score += 5
            reasons.append(f"decision maker identified ({getattr(c, 'title', '')})")
            break

    country = detect_country(domain, location, corpus)
    language = detect_language(html, country, text or description)
    result.update(
        segment=best, language=language, country=country, score=min(100, score),
        offers_seo=offers_seo, services=sorted(set(services)), opportunities=findings,
        reasons=reasons, angles=list(SEGMENT_ANGLES.get(best, ())),
    )
    return result


def choose_angle(q: dict, used: dict[str, int] | None = None) -> str:
    """The angle for this prospect: the first that fits its segment and what
    the site shows; ties broken towards the angle used least so far, so one
    argument isn't sent to everyone."""
    candidates = list(q.get("angles") or SEGMENT_ANGLES.get(q.get("segment", ""), ()) or ANGLES[:1])
    services = set(q.get("services") or ())
    if "content writing" in services and "content_production" in candidates:
        candidates.remove("content_production")
        candidates.insert(0, "content_production")
    if "reporting" in services and "client_reporting" in candidates:
        candidates.remove("client_reporting")
        candidates.insert(0, "client_reporting")
    if not used:
        return candidates[0]
    top = candidates[:2]
    return min(top, key=lambda a: (used.get(a, 0), top.index(a)))


async def qualify_companies(state, config=None, limit: int = 25, fetch=True) -> dict:
    """Qualify active-project companies that have none yet. Fetches each
    homepage once (public-web client) when ``fetch``; stores the result."""
    from harvey.collectors.profile import _text
    companies = await state.companies_to_qualify(limit=limit)
    done = qualified = 0
    client = None
    if fetch and companies:
        from harvey.public_http import public_http_client
        from harvey.collectors.profile import TIMEOUT
        from harvey.collectors.profile import USER_AGENTS
        client = public_http_client(timeout=TIMEOUT, headers={"User-Agent": USER_AGENTS[0]})
    try:
        for company in companies:
            html = ""
            if client is not None and (company.website or company.domain):
                url = company.website or f"https://{company.domain}"
                try:
                    r = await client.get(url)
                    if r.status_code < 400 and "html" in r.headers.get("content-type", "html"):
                        html = r.text[:400_000]
                except Exception as e:
                    logger.info(f"qualify: could not read {url}: {e}")
            contacts = await state.get_contacts_for_company(company.id)
            q = qualify(name=company.name, domain=company.domain or company.website,
                        html=html, text=_text(html) if html else "",
                        description=company.description, location=company.location,
                        industry=company.industry, tech_stack=company.tech_stack,
                        contacts=contacts)
            await state.save_qualification(company.id, q)
            done += 1
            qualified += not q["disqualified"]
    finally:
        if client is not None:
            await client.aclose()
    return {"assessed": done, "qualified": qualified}
