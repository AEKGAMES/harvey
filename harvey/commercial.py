"""Commercial project lock — which product Harvey is allowed to sell.

Harvey used to run one product per install, picked by whatever the config
file said. That made it possible for an old product (QRIBLY) to come back
just by restoring an old ``harvey.local.yaml`` or by draining an outbox
that was staged months ago. This module is the single place that answers
"may this be prospected / written / sent?", and every stage asks it:

- ``config_problem(config)``    the config itself sells a blocked product
- ``row_allowed(project)``      a campaign / prospect / company row may be worked on
- ``mentions_blocked(text)``    an email, a skill or a product page names one
- ``neutralize(state)``         cancel pending work of blocked projects, keep the rows

Nothing here deletes anything. Blocked work is *cancelled* (outbox) or
*archived* (campaigns), with the reason recorded, and stays readable.

Rows created before this lock existed are tagged ``legacy`` by migration
v15: Harvey can't prove which product they were for, so they are treated as
blocked (they were written for QRIBLY, the only product sold before).
"""

from __future__ import annotations

import logging
import re

logger = logging.getLogger("harvey.commercial")

ULTIMA = "ultima_seo_ai"
LEGACY = "legacy"
QRIBLY = "qribly"

# The only project Harvey sells when nothing else is configured.
DEFAULT_ACTIVE_PROJECT = ULTIMA

# Projects that can never be sold again, whatever the config file says.
# Their names and domains are what an email, a skill file or a product page
# would contain if it were still selling them.
PERMANENTLY_BLOCKED: dict[str, tuple[str, ...]] = {
    QRIBLY: ("qribly", "qribly.com"),
}

# Outbox statuses that can still turn into a sent email.
LIVE_OUTBOX_STATUSES = ("pending_review", "approved")
# Campaign statuses that can still stage or deploy email.
LIVE_CAMPAIGN_STATUSES = ("draft", "active")

BLOCKED_REASON = "project_blocked"
ARCHIVED_STATUS = "archived"

PROJECT_LABELS = {
    ULTIMA: "Ultima SEO AI",
    QRIBLY: "QRIBLY (archived)",
    LEGACY: "pre-Ultima campaigns (archived)",
}


def _commercial(config):
    return getattr(config, "commercial", None) if config is not None else None


def active_project(config=None) -> str:
    """The one project Harvey may sell. Never a blocked one."""
    value = str(getattr(_commercial(config), "active_project", "") or DEFAULT_ACTIVE_PROJECT)
    value = value.strip().lower()
    if value in blocked_projects(config) or value == LEGACY:
        # A config that asks for QRIBLY gets nothing at all: see config_problem.
        return ""
    return value


def blocked_projects(config=None) -> set[str]:
    extra = getattr(_commercial(config), "blocked_projects", None) or []
    return set(PERMANENTLY_BLOCKED) | {str(p).strip().lower() for p in extra if str(p).strip()}


def blocked_terms(config=None) -> dict[str, tuple[str, ...]]:
    """project -> words that give it away (names, domains)."""
    terms = dict(PERMANENTLY_BLOCKED)
    for project in blocked_projects(config):
        terms.setdefault(project, (project,))
    return terms


def mentions_blocked(text: str, config=None) -> str:
    """The blocked project ``text`` names, or ""."""
    lowered = (text or "").lower()
    if not lowered:
        return ""
    for project, words in blocked_terms(config).items():
        for word in words:
            if re.search(r"(?<![a-z0-9])" + re.escape(word) + r"(?![a-z0-9])", lowered):
                return project
    return ""


def row_allowed(project: str | None, config=None) -> bool:
    """May a row tagged ``project`` be prospected, written to or sent?

    "" means a row written by code that didn't tag it (current code always
    does); it belongs to the active project. ``legacy`` and every blocked
    project are refused, and so is any other project than the active one.
    """
    active = active_project(config)
    if not active:
        return False
    project = (project or "").strip().lower()
    if not project:
        return True
    return project == active


def config_problem(config) -> str:
    """Why this config must not prospect, write or send, or ""."""
    commercial = _commercial(config)
    asked = str(getattr(commercial, "active_project", "") or "").strip().lower()
    if asked and (asked in blocked_projects(config) or asked == LEGACY):
        return (f"commercial.active_project is '{asked}', which is blocked. "
                f"Only {PROJECT_LABELS[ULTIMA]} may be sold.")
    product = getattr(config, "product", None)
    persona = getattr(config, "persona", None)
    fields = [
        getattr(product, "name", ""), getattr(product, "description", ""),
        getattr(product, "pricing", ""),
        " ".join(getattr(product, "key_benefits", None) or []),
        getattr(getattr(product, "offer", None), "booking_url", ""),
        getattr(persona, "company", ""),
    ]
    hit = mentions_blocked(" ".join(str(f or "") for f in fields), config)
    if hit:
        return (f"the product in your config still sells {hit.upper()}, which is "
                "blocked. Run `harvey project activate ultima_seo_ai` to switch to "
                f"{PROJECT_LABELS[ULTIMA]} (your old config is kept as a backup).")
    return ""


def refuse_if_blocked(config, what: str) -> str:
    """A ready-to-print refusal for a CLI command, or ""."""
    problem = config_problem(config)
    return f"Harvey refuses to {what}: {problem}" if problem else ""


async def neutralize(state, config=None, *, provider=None) -> dict:
    """Cancel every live piece of work that belongs to a blocked project.

    - outbox rows pending_review/approved -> cancelled (reason recorded)
    - campaigns draft/active -> archived
    - with Instantly, campaigns it already runs are paused there

    Rows, threads, statistics and history are kept. Safe to call every cycle.
    """
    result = await state.neutralize_blocked_projects(
        allowed=active_project(config), reason_prefix=BLOCKED_REASON,
        archived_status=ARCHIVED_STATUS)
    paused = 0
    if provider is not None and result.get("instantly_ids"):
        for campaign_id in result["instantly_ids"]:
            try:
                if await provider.pause_campaign(campaign_id):
                    paused += 1
            except Exception as e:   # pragma: no cover - network
                logger.warning(f"Commercial: could not pause Instantly campaign {campaign_id}: {e}")
    result["instantly_paused"] = paused
    if result["outbox_cancelled"] or result["campaigns_archived"]:
        logger.warning(
            f"Commercial lock: cancelled {result['outbox_cancelled']} queued email(s) and "
            f"archived {result['campaigns_archived']} campaign(s) of blocked projects "
            "(kept for reference, never sent).")
        await state.log_action(
            action_type="project_neutralized", agent="commercial",
            details={k: v for k, v in result.items() if k != "instantly_ids"})
    return result
