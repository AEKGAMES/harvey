"""Ultima SEO AI writing: understand the company, pick an angle, write one email.

Called by harvey.agents.writer.Writer when Ultima SEO AI is the product.
Every first email is written for one prospect from its qualification and
its own site; follow-ups are written per segment x language. Each draft is
checked in code before it is queued (forbidden claims, other products, the
tracked link, length), and every queued email waits for approval when
require_approval is on.
"""

from __future__ import annotations

import json
import logging
import re
from collections import defaultdict
from datetime import datetime, timezone

from harvey.commercial import ULTIMA, mentions_blocked
from harvey.models.campaign import Campaign, EmailStep
from harvey.untrusted import UNTRUSTED_RULE, fence
from harvey.ultima.knowledge import forbidden_claims, load_product_knowledge
from harvey.ultima.links import campaign_slug, tracked_link, is_ultima_link
from harvey.ultima.qualify import ANGLES, choose_angle, qualify

logger = logging.getLogger("harvey.ultima.writer")

LINK_TOKEN = "[LINK]"
MIN_WORDS, MAX_WORDS = 35, 140
LANGUAGE_NAMES = {"en": "English", "fr": "French", "es": "Spanish", "de": "German",
                  "it": "Italian", "pt": "Portuguese", "nl": "Dutch", "ar": "Arabic"}
URL_RE = re.compile(r"https?://\S+", re.I)


def min_score(config) -> int:
    u = getattr(getattr(config, "commercial", None), "ultima", None)
    return int(getattr(u, "min_qualification_score", 45) or 45)


def check_draft(subject: str, body: str, *, link: str, first_touch: bool = True) -> list[str]:
    """Why a draft can't be queued, or []. Deterministic."""
    problems = []
    text = f"{subject}\n{body}"
    if not subject.strip() or not body.strip():
        problems.append("empty subject or body")
    if len(subject) > 70:
        problems.append("subject longer than 70 characters")
    if "!" in subject:
        problems.append("exclamation mark in subject")
    words = len(body.split())
    if first_touch and not (MIN_WORDS <= words <= MAX_WORDS):
        problems.append(f"{words} words (want {MIN_WORDS}-{MAX_WORDS})")
    claims = forbidden_claims(text)
    if claims:
        problems.append(f"claims Ultima can't back: {claims[:3]}")
    other = mentions_blocked(text)
    if other:
        problems.append(f"names another product ({other})")
    links = URL_RE.findall(body)
    if first_touch and links != [link]:
        problems.append("must contain exactly the one tracked Ultima link")
    if any(not is_ultima_link(u.rstrip(".,)")) for u in links):
        problems.append("links somewhere other than ultimaseoai.com")
    if re.search(r"\{\{\s*\w+\s*\}\}", text) and first_touch:
        problems.append("unrendered merge tag")
    return problems


def place_link(body: str, link: str) -> str:
    """Put the tracked link where the model left [LINK]; once, never twice."""
    body = body.replace("[link]", LINK_TOKEN).replace("{{link}}", LINK_TOKEN)
    if LINK_TOKEN in body:
        first = body.index(LINK_TOKEN)
        body = body[:first] + link + body[first + len(LINK_TOKEN):].replace(LINK_TOKEN, "")
    return body.strip()


class UltimaWriter:
    def __init__(self, writer):
        self.w = writer                      # the Writer: brain, state, config
        self.brain, self.state, self.config = writer.brain, writer.state, writer.config
        self.knowledge = load_product_knowledge()
        self.used_angles: dict[str, int] = defaultdict(int)

    # ── 1. Qualification ──
    async def qualification(self, prospect) -> dict:
        company = await self.state.get_company(prospect.company_id) if prospect.company_id else None
        q = await self.state.get_qualification(prospect.company_id) if prospect.company_id else None
        if q is None:
            contacts = await self.state.get_contacts_for_company(prospect.company_id) if company else [prospect]
            q = qualify(
                name=(company.name if company else prospect.company),
                domain=(company.domain or company.website) if company else prospect.email.split("@")[-1],
                description=company.description if company else "",
                location=company.location if company else "",
                industry=(company.industry if company else prospect.industry),
                tech_stack=company.tech_stack if company else (),
                contacts=contacts,
            )
            q["project"] = ULTIMA
            if prospect.company_id:
                await self.state.save_qualification(prospect.company_id, q)
        q.setdefault("angles", [])
        return {"company": company, **q}

    # ── 2. Whole run ──
    async def run(self, prospects: list) -> dict:
        floor = min_score(self.config)
        groups: dict[tuple, list] = defaultdict(list)
        skipped = 0
        for p in prospects:
            # Anti-duplicate: only fresh prospects, and never a second first email.
            if p.status != "new" or await self.state.has_first_email(p.id):
                continue
            q = await self.qualification(p)
            if q.get("disqualified") or int(q.get("score", 0)) < floor:
                await self.state.update_prospect_status(p.id, "disqualified")
                await self.state.log_action(
                    action_type="disqualified", agent="writer",
                    details={"prospect_id": p.id, "score": q.get("score", 0),
                             "reason": q.get("disqualify_reason") or f"score below {floor}"})
                skipped += 1
                continue
            groups[(q.get("segment") or "general", q.get("language") or "en")].append((p, q))

        drafted = 0
        for (segment, language), members in groups.items():
            slug = campaign_slug(segment, language)
            ok = []
            for p, q in members:
                draft = await self.first_email(p, q, slug)
                if draft:
                    ok.append((p, q, draft))
            if not ok:
                continue
            follow = await self.follow_ups(segment, language, slug)
            # Step 1 template is a placeholder: every prospect in this campaign
            # already has its own first email in the outbox (the unique slot
            # wins), and a prospect without one isn't added to the campaign.
            sequence = [EmailStep(step=1, subject="(personal first email)",
                                  body="(personal first email)", delay_days=0), *follow]
            campaign = Campaign(id="", name=slug, channel="email", sequence=sequence,
                                prospect_ids=[p.id for p, _, _ in ok], status="draft",
                                project=ULTIMA)
            campaign_id = await self.state.add_campaign(campaign)
            for p, q, draft in ok:
                item = await self.queue(campaign_id, p, draft)
                if item:
                    drafted += 1
                    await self.state.add_message_meta(item, {
                        "project": ULTIMA, "campaign_slug": slug, "segment": segment,
                        "angle": draft["angle"], "language": language,
                        "score": q.get("score", 0), "link": draft["link"],
                        "analysis": draft.get("analysis", {})})
                await self.state.queue_prospect_if_unsent(p.id)
            await self.state.log_action(
                action_type="write_campaign", agent="writer",
                details={"campaign_id": campaign_id, "campaign_name": slug, "project": ULTIMA,
                         "prospect_count": len(ok), "steps": len(sequence)})
        return {"drafted": drafted, "disqualified": skipped, "campaigns": len(groups)}

    async def queue(self, campaign_id: str, prospect, draft: dict) -> str | None:
        from harvey.sending_mode import sync_sending_mode
        await sync_sending_mode(self.config, self.state)
        require = getattr(self.config.channels.email, "require_approval", True)
        return await self.state.add_outbox_item(
            prospect_id=prospect.id, campaign_id=campaign_id, step=1,
            to_email=prospect.email, subject=draft["subject"], body=draft["body"],
            send_at=datetime.now(timezone.utc).replace(tzinfo=None).isoformat(),
            status="pending_review" if require else "approved",
            provider=self.config.channels.email.provider,
            approved_by="" if require else "autopilot")

    # ── 3. First email: analysis, then the email ──
    def _facts(self, prospect, q: dict) -> list[str]:
        company = q.get("company")
        facts = []
        if prospect.is_company_inbox:
            facts.append(f"- Recipient: the company's general inbox ({prospect.email}); no name known")
        else:
            facts.append(f"- Recipient: {prospect.full_name()}" + (f", {prospect.title}" if prospect.title else ""))
        facts.append(f"- Company: {prospect.company or (company.name if company else '')}")
        if company:
            if company.domain or company.website:
                facts.append(f"- Website: {company.website or company.domain}")
            if company.description:
                facts.append(f"- What the company says about itself: {company.description[:600]}")
            if company.location:
                facts.append(f"- Location: {company.location}")
            if company.tech_stack:
                facts.append(f"- Tools on their site: {', '.join(company.tech_stack[:8])}")
        facts.append(f"- Segment: {(q.get('segment') or '').replace('_', ' ')}")
        if q.get("services"):
            facts.append(f"- Services seen on their site: {', '.join(q['services'])}")
        facts.append(f"- Sells SEO already: {'yes' if q.get('offers_seo') else 'not seen on the site'}")
        for r in q.get("reasons", [])[:5]:
            facts.append(f"- Why they may care: {r}")
        for o in q.get("opportunities", [])[:3]:
            facts.append(f"- Observed on their homepage: {o}")
        if prospect.personalization_notes:
            facts.append(f"- Research notes: {prospect.personalization_notes[:400]}")
        return facts

    async def first_email(self, prospect, q: dict, slug: str) -> dict | None:
        angle = choose_angle(q, self.used_angles)
        language = q.get("language") or "en"
        link = tracked_link(self.config, language=language, campaign=slug, content=angle)
        prompt = (self.brain.load_prompt(
            "writer_ultima",
            persona_name=self.config.persona.name, persona_role=self.config.persona.role,
            persona_company=self.config.persona.company, persona_tone=self.config.persona.tone,
        ) or "") + f"""

PRODUCT KNOWLEDGE (the only source of product facts):
{self.knowledge}

FACTS about the prospect, from their own website:
{fence(chr(10).join(self._facts(prospect, q)), "prospect research")}

{UNTRUSTED_RULE}

Angle to use: {angle} (see "Selling angles" in the product knowledge).
Language of the email: {LANGUAGE_NAMES.get(language, 'English')}.
Sender first name for the signature: {self.config.persona.name.split()[0] if self.config.persona.name else ''}.

Return ONLY JSON:
{{"analysis": {{"what_they_do": "...", "who_they_sell_to": "...", "offers_seo": "yes|no|unknown",
  "need_ultima_meets": "...", "advantage_for_manager": "..."}},
 "angle": "{angle}", "subject": "...", "body": "... [LINK] ..."}}"""
        problems: list[str] = []
        for attempt in range(2):
            ask = prompt if not problems else (
                prompt + "\n\nYour previous draft was refused: " + "; ".join(problems)
                + ". Fix exactly these points.")
            result = await self.brain.think_json(
                ask, session_id="harvey-writer", agent="writer", task="ultima_first_email")
            if not isinstance(result, dict):
                return None
            analysis = result.get("analysis") if isinstance(result.get("analysis"), dict) else {}
            subject = str(result.get("subject") or "").strip()[:120]
            body = place_link(str(result.get("body") or ""), link)
            problems = check_draft(subject, body, link=link)
            if not str(analysis.get("what_they_do") or "").strip():
                problems.append("missing analysis of what the company does")
            if not problems:
                self.used_angles[angle] += 1
                return {"subject": subject, "body": body, "angle": angle,
                        "analysis": analysis, "link": link}
            logger.warning(f"Ultima writer: draft for {prospect.email} refused: {problems}")
        await self.state.log_action(
            action_type="draft_refused", agent="writer",
            details={"prospect_id": prospect.id, "problems": problems[:5]})
        return None

    async def follow_ups(self, segment: str, language: str, slug: str) -> list[EmailStep]:
        """Steps 2 and 3 for one segment x language. Merge tags allowed."""
        link = tracked_link(self.config, language=language, campaign=slug, content="follow_up")
        prompt = f"""{self.knowledge}

Write two short follow-up emails in {LANGUAGE_NAMES.get(language, 'English')} for
{segment.replace('_', ' ')} prospects who received a first email about Ultima SEO AI
and didn't answer.
- Email 2 (4 days later): under 70 words, one different concrete feature from the
  WORKING list that fits this kind of company, the link [LINK] once, one short question.
- Email 3 (5 days later): under 40 words, polite close, no link, no guilt.
- Use {{{{first_name}}}} or {{{{company}}}} merge tags at most once each; subjects start with "Re: ".
- No promises of results, no prices unless quoting the knowledge exactly, no other product.
Return ONLY JSON: [{{"step": 2, "subject": "...", "body": "...", "delay_days": 4}},
{{"step": 3, "subject": "...", "body": "...", "delay_days": 5}}]"""
        result = await self.brain.think_json(
            prompt, session_id="harvey-writer", agent="writer", task="ultima_follow_ups")
        steps = []
        if isinstance(result, list):
            for raw in result[:2]:
                if not isinstance(raw, dict):
                    continue
                subject = str(raw.get("subject") or "").strip()[:120]
                body = place_link(str(raw.get("body") or ""), link)
                if check_draft(subject, body, link=link, first_touch=False):
                    continue
                try:
                    delay = max(1, int(raw.get("delay_days", 4)))
                except (TypeError, ValueError):
                    delay = 4
                steps.append(EmailStep(step=len(steps) + 2, subject=subject, body=body,
                                       delay_days=delay))
        return steps


def describe_angles() -> str:
    return ", ".join(ANGLES)


def dumps(d) -> str:
    return json.dumps(d, ensure_ascii=False)
