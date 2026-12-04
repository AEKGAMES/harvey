"""The verified Ultima SEO AI facts every prompt is grounded in."""

import logging
from pathlib import Path

logger = logging.getLogger("harvey.ultima")

KNOWLEDGE_FILE = Path(__file__).resolve().parent.parent / "ultima_seo_ai_product_knowledge.md"

# Claims that must never appear in an Ultima email: features that aren't
# built, results nobody can promise, and practices the terms forbid.
# Lower-case substrings; checked deterministically on every draft.
FORBIDDEN_CLAIMS = (
    "shopify", "webflow", "guarantee", "guaranteed", "garanti", "garantie", "garantizado",
    "page 1", "page one", "first page", "première page", "primera página", "#1 on google",
    "rank first", "top of google", "no penalty", "sans pénalité", "plagiarism",
    "source verification", "verified sources", "backlink network", "link building network",
    "buy backlinks", "achat de liens", "24/7", "priority support", "support prioritaire",
    "qr code", "qrcode", "unlimited articles", "articles illimités",
    "10x", "100% automatic", "100% automatique", "fully automatic publishing",
)


def load_product_knowledge() -> str:
    try:
        return KNOWLEDGE_FILE.read_text(encoding="utf-8")
    except OSError as e:
        logger.error(f"Ultima product knowledge missing ({KNOWLEDGE_FILE}): {e}")
        return ""


def forbidden_claims(text: str) -> list[str]:
    lowered = (text or "").lower()
    return [c for c in FORBIDDEN_CLAIMS if c in lowered]
