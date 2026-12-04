"""`harvey project activate ultima_seo_ai` — switch the config to Ultima SEO AI.

Keeps the person's own settings (mail provider, SMTP/IMAP, limits, warmup,
approval mode, quiet hours, brain, compliance footer, persona name/email)
exactly as they are; replaces what is product-specific (product, ICP) and
adds the commercial lock. The old file is copied first; trained skill files
that still describe a blocked product are moved aside, never deleted.
"""

from __future__ import annotations

import shutil
from datetime import datetime
from pathlib import Path

import yaml

from harvey.commercial import mentions_blocked
from harvey.paths import PROJECT_ROOT

PROFILE = PROJECT_ROOT / "profiles" / "ultima_seo_ai.yaml"
KNOWLEDGE = PROJECT_ROOT / "harvey" / "ultima_seo_ai_product_knowledge.md"


def _target() -> Path:
    for p in (PROJECT_ROOT / "harvey.local.yaml", Path.cwd() / "harvey.local.yaml"):
        if p.exists():
            return p
    # No local file: create one (gitignored) from the tracked template, so
    # the public harvey.yaml stays a template.
    return PROJECT_ROOT / "harvey.local.yaml"


def _backup(path: Path, stamp: str) -> Path | None:
    if not path.exists():
        return None
    dest = path.with_name(f"{path.name}.archive-{stamp}")
    shutil.copy2(path, dest)
    return dest


def merged_config(current: dict, profile: dict) -> dict:
    out = dict(current or {})
    out["product"] = profile["product"]
    out["icp"] = profile["icp"]
    out["commercial"] = profile["commercial"]
    persona = dict(out.get("persona") or {})
    persona["company"] = "Ultima SEO AI"
    for key in ("role", "linkedin", "tone"):
        if mentions_blocked(str(persona.get(key, ""))):
            persona[key] = {"role": "Founder", "linkedin": "", "tone": "friendly, direct, helpful"}[key]
    for key, default in (("name", "Your name"), ("email", "you@yourdomain.com"),
                         ("role", "Founder"), ("linkedin", ""), ("tone", "friendly, direct, helpful")):
        persona.setdefault(key, default)
    out["persona"] = persona
    channels = dict(out.get("channels") or {})
    email = dict(channels.get("email") or {})
    email.setdefault("require_approval", True)
    links = [d for d in (email.get("link_domains") or []) if not mentions_blocked(str(d))]
    for d in profile.get("link_domains", []):
        if d not in links:
            links.append(d)
    email["link_domains"] = links
    channels["email"] = email
    out["channels"] = channels
    return out


def activate(dry_run: bool = False) -> dict:
    profile = yaml.safe_load(PROFILE.read_text(encoding="utf-8"))
    target = _target()
    source = target if target.exists() else PROJECT_ROOT / "harvey.yaml"
    current = yaml.safe_load(source.read_text(encoding="utf-8")) if source.exists() else {}
    new = merged_config(current, profile)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    report = {"config": str(target), "backups": [], "skills_archived": [], "dry_run": dry_run}
    if dry_run:
        return report
    b = _backup(target, stamp)
    if b:
        report["backups"].append(str(b))
    target.write_text(
        "# Harvey — Ultima SEO AI (written by `harvey project activate ultima_seo_ai`).\n"
        + yaml.safe_dump(new, sort_keys=False, allow_unicode=True), encoding="utf-8")
    skills = PROJECT_ROOT / "skills"
    for name in ("product_knowledge.md", "competitive_intel.md"):
        f = skills / name
        if f.exists() and mentions_blocked(f.read_text(encoding="utf-8", errors="replace")):
            dest = f.with_name(f"{name}.archive-{stamp}")
            f.rename(dest)
            report["skills_archived"].append(str(dest))
    pk = skills / "product_knowledge.md"
    if not pk.exists():
        shutil.copy2(KNOWLEDGE, pk)
        report["product_knowledge"] = str(pk)
    return report
