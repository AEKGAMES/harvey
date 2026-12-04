"""The Ultima SEO AI funnel: from companies found to paying customers.

Harvey knows everything up to "sent" (and bounces, replies, opt-outs).
Clicks, visits, sign-ups and paying customers happen on ultimaseoai.com:
they are imported per UTM campaign/content (`harvey funnel --import file.csv`)
and shown as "not available" until then. A click is never counted as a
sign-up, a sign-up never as a customer, and a rate whose base is zero or
unknown is shown as "n/a", not 0 %.
"""

from __future__ import annotations

import csv
from collections import defaultdict

from harvey.commercial import ULTIMA

CSV_COLUMNS = ("utm_campaign", "utm_content", "period", "clicks", "visits", "signups", "paid")


def _rate(num, den):
    if num is None or not den:
        return None
    return round(100.0 * num / den, 1)


def _sum(rows, key):
    vals = [r.get(key) for r in rows if r.get(key) is not None]
    return sum(vals) if vals else None


async def build(state, project: str = ULTIMA) -> dict:
    raw = await state.funnel_rows(project)
    results = raw.pop("results")
    by_message = raw.pop("by_message")
    clicks, visits = _sum(results, "clicks"), _sum(results, "visits")
    signups, paid = _sum(results, "signups"), _sum(results, "paid")
    sent = raw["sent"]
    bounced = raw["bounced_prospects"]
    delivered = max(0, sent - bounced) if sent else 0
    stages = {
        "companies_discovered": raw["companies"],
        "companies_assessed": raw["assessed"],
        "prospects_qualified": raw["qualified"],
        "companies_disqualified": raw["disqualified"],
        "contacts_identified": raw["contacts"],
        "emails_verified": raw["verified"],
        "emails_catch_all": raw["risky"],
        "messages_drafted": raw["drafted"],
        "messages_approved": raw["approved"],
        "emails_sent": sent,
        "emails_delivered_estimate": delivered,
        "bounces_detected": bounced,
        "replies": raw["replied"],
        "opt_outs": raw["opted_out"],
        "clicks": clicks, "visits": visits, "signups": signups, "paying_customers": paid,
    }
    rates = {
        "qualification_rate": _rate(raw["qualified"], raw["assessed"]),
        "deliverability_rate": _rate(delivered, sent),
        "reply_rate": _rate(raw["replied"], delivered),
        "click_rate": _rate(clicks, delivered),
        "signup_rate_per_click": _rate(signups, clicks),
        "signup_rate_per_delivered": _rate(signups, delivered),
        "paid_conversion_rate_per_signup": _rate(paid, signups),
    }
    # Which segments, angles and languages work: join drafts/sends with results.
    res_by_key = defaultdict(list)
    for r in results:
        res_by_key[(r["utm_campaign"], r["utm_content"])].append(r)
    breakdown = []
    for m in by_message:
        rs = res_by_key.get((m["utm_campaign"], m["angle"]), [])
        c, s_, p_ = _sum(rs, "clicks"), _sum(rs, "signups"), _sum(rs, "paid")
        breakdown.append({**m, "clicks": c, "signups": s_, "paid": p_,
                          "click_rate": _rate(c, m["sent"]), "signup_rate": _rate(s_, m["sent"])})
    breakdown.sort(key=lambda b: (-(b["signups"] or 0), -(b["clicks"] or 0), -(b["sent"] or 0)))
    by_segment: dict[str, dict] = {}
    for b in breakdown:
        seg = by_segment.setdefault(b["segment"] or "?", {"sent": 0, "clicks": None, "signups": None})
        seg["sent"] += b["sent"] or 0
        for k in ("clicks", "signups"):
            if b[k] is not None:
                seg[k] = (seg[k] or 0) + b[k]
    return {"stages": stages, "rates": rates, "by_message": breakdown,
            "by_segment": by_segment, "external_data": bool(results)}


async def import_csv(state, path: str, project: str = ULTIMA) -> int:
    """Rows: utm_campaign,utm_content,period,clicks,visits,signups,paid.
    Empty cells stay unknown (not zero). Re-importing a period replaces it."""
    n = 0
    with open(path, newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            row = {k.strip().lower(): (v or "").strip() for k, v in row.items() if k}
            if not row.get("utm_campaign"):
                continue
            await state.upsert_campaign_result({**row, "project": project, "source": path})
            n += 1
    return n


def _fmt(v, pct=False):
    if v is None:
        return "n/a"
    return f"{v}%" if pct else str(v)


def render(report: dict) -> str:
    s, r = report["stages"], report["rates"]
    lines = ["Ultima SEO AI — prospecting funnel", ""]
    labels = [
        ("companies_discovered", "Companies discovered"), ("companies_assessed", "Companies assessed"),
        ("prospects_qualified", "Qualified"), ("companies_disqualified", "Disqualified"),
        ("contacts_identified", "Contacts with an email"), ("emails_verified", "Emails verified"),
        ("emails_catch_all", "Emails catch-all (risky)"), ("messages_drafted", "First emails drafted"),
        ("messages_approved", "First emails approved"), ("emails_sent", "First emails sent"),
        ("emails_delivered_estimate", "Delivered (sent minus detected bounces)"),
        ("bounces_detected", "Bounces detected"), ("replies", "Replies"), ("opt_outs", "Opt-outs"),
        ("clicks", "Clicks (site analytics)"), ("visits", "Visits (site analytics)"),
        ("signups", "Sign-ups (app)"), ("paying_customers", "Paying customers (app)"),
    ]
    for key, label in labels:
        lines.append(f"  {label:<42} {_fmt(s[key])}")
    lines += ["", "Rates"]
    for key, label in (("qualification_rate", "Qualification"), ("deliverability_rate", "Deliverability"),
                       ("reply_rate", "Reply"), ("click_rate", "Click (per delivered)"),
                       ("signup_rate_per_click", "Sign-up (per click)"),
                       ("signup_rate_per_delivered", "Sign-up (per delivered)"),
                       ("paid_conversion_rate_per_signup", "Paying (per sign-up)")):
        lines.append(f"  {label:<42} {_fmt(r[key], pct=True)}")
    if not report["external_data"]:
        lines += ["", "  Clicks, visits, sign-ups and customers: not imported yet.",
                  "  Export them per utm_campaign/utm_content and run `harvey funnel --import FILE.csv`."]
    if report["by_message"]:
        lines += ["", "By campaign x angle (best first)"]
        for b in report["by_message"][:15]:
            lines.append(f"  {b['utm_campaign']:<34} {b['angle']:<20} {b['language']:<3} "
                         f"sent {b['sent'] or 0:<4} clicks {_fmt(b['clicks']):<4} "
                         f"sign-ups {_fmt(b['signups'])}")
    return "\n".join(lines)
