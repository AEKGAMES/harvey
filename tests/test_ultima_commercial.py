"""Harvey sells Ultima SEO AI only.

QRIBLY (and everything queued before the commercial lock) is archived: kept,
readable, never prospected, written or sent again. Ultima prospects are
qualified, written to one by one with a tracked link, and wait for approval.
All fictional data; no network, no model, no real email.
"""

import os
import sqlite3
import tempfile
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
import pytest_asyncio

from harvey import commercial
from harvey.commercial import config_problem, mentions_blocked, neutralize, row_allowed
from harvey.models.campaign import Campaign, EmailStep
from harvey.models.company import Company
from harvey.models.prospect import Prospect
from harvey.state import MIGRATIONS, StateManager
from harvey.ultima.links import campaign_slug, tracked_link
from harvey.ultima.qualify import choose_angle, qualify
from harvey.ultima.writer import UltimaWriter, check_draft, place_link

from tests.test_outbox_native import Env, FakeProvider


def now():
    return datetime.now(timezone.utc).replace(tzinfo=None).isoformat()


@pytest_asyncio.fixture
async def state():
    with tempfile.TemporaryDirectory() as tmp:
        sm = StateManager(os.path.join(tmp, "t.db"))
        await sm.init_db()
        yield sm


def ultima_config(require_approval=True, product="Ultima SEO AI", active="ultima_seo_ai"):
    return SimpleNamespace(
        persona=SimpleNamespace(name="Sam Example", email="sam@example.com", company="Ultima SEO AI",
                                role="Founder", tone="friendly", linkedin=""),
        product=SimpleNamespace(name=product, description="SEO platform", pricing="$19",
                                key_benefits=[], objection_responses={},
                                offer=SimpleNamespace(booking_url="")),
        channels=SimpleNamespace(email=SimpleNamespace(
            enabled=True, provider="smtp", max_daily_sends=50, send_to_risky=False,
            require_approval=require_approval, max_bounce_rate=0.05, link_domains=["ultimaseoai.com"])),
        commercial=SimpleNamespace(active_project=active, blocked_projects=["qribly"],
                                   ultima=SimpleNamespace(
                                       site_url="https://www.ultimaseoai.com/en/",
                                       localized_urls={"fr": "https://www.ultimaseoai.com/fr/"},
                                       utm_source="harvey", utm_medium="email",
                                       min_qualification_score=45, discovery_phase=1)),
    )


async def legacy_db(path):
    """A database as it was before the lock: QRIBLY campaign + queued emails."""
    db = sqlite3.connect(path)
    for version, script in enumerate(MIGRATIONS[:14], start=1):
        db.executescript(script)
        db.execute(f"PRAGMA user_version = {version}")
    db.execute("INSERT INTO companies (id, name, domain) VALUES ('c1', 'Old Cafe', 'oldcafe.example')")
    db.execute("INSERT INTO prospects (id, company_id, first_name, email, email_status, status) "
               "VALUES ('p1', 'c1', 'Ana', 'ana@oldcafe.example', 'verified', 'new')")
    db.execute("INSERT INTO prospects (id, company_id, first_name, email, email_status, status) "
               "VALUES ('p2', 'c1', 'Bo', 'bo@oldcafe.example', 'verified', 'queued')")
    db.execute("INSERT INTO campaigns (id, name, sequence_json, prospect_ids_json, status) VALUES "
               "('k1', 'restaurants-outreach', '[{\"step\":1,\"subject\":\"menus\",\"body\":\"Try QRIBLY menus\",\"delay_days\":0}]', '[\"p2\"]', 'active')")
    db.execute("INSERT INTO campaigns (id, name, sequence_json, prospect_ids_json, status) VALUES "
               "('k2', 'cafes-outreach', '[{\"step\":1,\"subject\":\"hi\",\"body\":\"hello\",\"delay_days\":0}]', '[]', 'draft')")
    for i, status in enumerate(("pending_review", "approved", "sent")):
        db.execute("INSERT INTO outbox (id, campaign_id, prospect_id, step, to_email, subject, body, status, send_at) "
                   f"VALUES ('o{i}', 'k1', 'p2', {i + 1}, 'bo@oldcafe.example', 's', 'b', '{status}', '{now()}')")
    db.commit()
    db.close()


# ── 1. QRIBLY is blocked everywhere ──

def test_qribly_is_permanently_blocked_whatever_the_config():
    cfg = ultima_config()
    cfg.commercial.blocked_projects = []          # removing it from the list changes nothing
    assert "qribly" in commercial.blocked_projects(cfg)
    assert not row_allowed("qribly", cfg)
    assert not row_allowed("legacy", cfg)
    assert row_allowed("ultima_seo_ai", cfg) and row_allowed("", cfg)
    assert mentions_blocked("Discover QRIBLY menus") == "qribly"
    assert mentions_blocked("see https://qribly.com/x") == "qribly"
    assert mentions_blocked("Ultima SEO AI audits your site") == ""


def test_a_config_that_sells_qribly_is_refused():
    assert config_problem(ultima_config(product="QRIBLY")).startswith("the product")
    assert "blocked" in config_problem(ultima_config(active="qribly"))
    assert commercial.active_project(ultima_config(active="qribly")) == ""
    assert config_problem(ultima_config()) == ""
    assert commercial.refuse_if_blocked(ultima_config(product="Qribly"), "discover prospects")


def test_train_refuses_a_qribly_site(capsys):
    from harvey.cli import cmd_train
    args = SimpleNamespace(url="https://qribly.com", max_pages=5, provider=None, model=None,
                           reasoning_effort=None)
    with pytest.raises(SystemExit) as e:
        cmd_train(args)
    assert e.value.code == 2
    assert "refuses" in capsys.readouterr().out


@pytest.mark.asyncio
async def test_migration_archives_old_data_without_deleting_it():
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "old.db")
        await legacy_db(path)
        sm = StateManager(path)
        await sm.init_db()
        counts = await sm.project_counts()
        assert counts["companies"] == {"legacy": 1}
        assert counts["prospects"] == {"legacy": 2}
        assert counts["campaigns"] == {"qribly": 1, "legacy": 1}

        r = await neutralize(sm, ultima_config())
        assert r["campaigns_archived"] == 2 and r["outbox_cancelled"] == 2
        db = sqlite3.connect(path)
        assert db.execute("SELECT COUNT(*) FROM outbox").fetchone()[0] == 3     # nothing deleted
        assert db.execute("SELECT status FROM outbox WHERE id='o2'").fetchone()[0] == "sent"
        rows = db.execute("SELECT status, error FROM outbox WHERE id IN ('o0','o1')").fetchall()
        assert all(s == "cancelled" and "project_blocked" in e for s, e in rows)
        assert {r[0] for r in db.execute("SELECT status FROM campaigns")} == {"archived"}
        assert db.execute("SELECT COUNT(*) FROM prospects").fetchone()[0] == 2
        # Idempotent: a second pass finds nothing left to do.
        again = await neutralize(sm, ultima_config())
        assert again["outbox_cancelled"] == 0 and again["campaigns_archived"] == 0
        # Archived prospects never count as work for the Writer.
        assert await sm.count_writable_prospects() == 0


@pytest.mark.asyncio
async def test_no_qribly_email_can_be_sent_or_approved(state):
    cfg = ultima_config(require_approval=False)
    pid = await state.add_prospect(Prospect(first_name="Ana", email="ana@cafe.example",
                                            email_status="verified", project="qribly"))
    cid = await state.add_campaign(Campaign(id="", name="old", project="qribly", sequence=[
        EmailStep(step=1, subject="s", body="b")], prospect_ids=[pid]))
    await state.add_outbox_item(prospect_id=pid, campaign_id=cid, to_email="ana@cafe.example",
                                subject="menus", body="hello", send_at=now(), status="pending_review")
    assert await state.approve_outbox() == 0          # cancelled before it could be approved

    # Even an approved row that slipped in (restored backup) is stopped at send time.
    await state.add_outbox_item(prospect_id=pid, campaign_id=cid, step=2, to_email="ana@cafe.example",
                                subject="menus", body="hello", send_at=now(), status="approved")
    from harvey.agents.sender import Sender
    provider = FakeProvider()
    sender = Sender(brain=None, state=state, config=cfg, env=Env())
    sender.provider, sender.send_pacing = provider, False
    await sender._drain_due()
    assert provider.sent == []
    cancelled = await state.get_outbox(status="cancelled")
    assert len(cancelled) == 2 and all("project_blocked" in c["error"] for c in cancelled)


@pytest.mark.asyncio
async def test_an_ultima_email_naming_qribly_is_not_sent(state):
    from harvey.agents.sender import Sender
    pid = await state.add_prospect(Prospect(first_name="Lea", email="lea@agency.example",
                                            email_status="verified"))
    item = {"id": "x", "campaign_id": "", "conversation_id": "", "prospect_id": pid, "kind": "sequence",
            "step": 1, "to_email": "lea@agency.example", "subject": "hi", "body": "also try qribly.com"}
    sender = Sender(brain=None, state=state, config=ultima_config(), env=Env())
    status, reason = await sender._blocked(item, await state.get_prospect(pid), False)
    assert status == "cancelled" and "QRIBLY" in reason


@pytest.mark.asyncio
async def test_draft_qribly_campaigns_are_archived_not_staged(state):
    from harvey.agents.sender import Sender
    pid = await state.add_prospect(Prospect(first_name="Ana", email="ana@cafe.example",
                                            email_status="verified", project="legacy"))
    cid = await state.add_campaign(Campaign(id="", name="old", project="legacy", prospect_ids=[pid],
                                            sequence=[EmailStep(step=1, subject="s", body="b")]))
    sender = Sender(brain=None, state=state, config=ultima_config(), env=Env())
    sender.provider = FakeProvider()
    await sender._run_native()
    assert await state.get_outbox() == []
    assert (await state.get_campaigns_by_status("archived"))[0].id == cid


@pytest.mark.asyncio
async def test_writer_never_writes_for_archived_prospects(state):
    from harvey.agents.writer import Writer

    class NoBrain:
        def load_skills_for_agent(self, *_):
            return ""

        async def think_json(self, *a, **k):
            raise AssertionError("no model call for archived prospects")

    await state.add_prospect(Prospect(first_name="Ana", email="ana@cafe.example",
                                      email_status="verified", project="legacy"))
    await Writer(NoBrain(), state, ultima_config()).run()
    assert await state.get_outbox() == []


def test_handler_gives_no_auto_reply_to_archived_prospects():
    assert not row_allowed(Prospect(project="legacy").project, ultima_config())


def test_a_skill_still_describing_qribly_is_not_used(tmp_path, monkeypatch):
    import harvey.brain as brain_mod
    (tmp_path / "product_knowledge.md").write_text("QRIBLY: QR menus for restaurants", encoding="utf-8")
    (tmp_path / "competitive_intel.md").write_text("QRIBLY vs others", encoding="utf-8")
    monkeypatch.setattr(brain_mod, "SKILLS_DIR", tmp_path)
    b = brain_mod.Brain.__new__(brain_mod.Brain)
    assert brain_mod.Brain.load_skill(b, "competitive_intel") == ""
    knowledge = brain_mod.Brain.load_skill(b, "product_knowledge")
    assert "Ultima SEO AI" in knowledge and "qribly" not in knowledge.lower()


@pytest.mark.asyncio
async def test_heartbeat_refuses_to_start_on_a_qribly_config(monkeypatch, tmp_path):
    import harvey.main as main_mod
    cfg = ultima_config(product="QRIBLY")
    cfg.brain = SimpleNamespace(provider="claude", model="", reasoning_effort="")
    cfg.usage = SimpleNamespace(heartbeat_interval_minutes=15, max_daily_claude_percent=80)
    monkeypatch.setattr(main_mod, "load_config", lambda: cfg)
    monkeypatch.setattr(main_mod, "load_env", lambda: Env())
    monkeypatch.setattr(main_mod, "StateManager", lambda: StateManager(str(tmp_path / "h.db")))

    class B:
        provider_label, model = "Claude", ""

        def __init__(self, *a, **k):
            pass

    monkeypatch.setattr(main_mod, "Brain", B)
    monkeypatch.setattr(main_mod, "sending_notice", lambda c: "")
    monkeypatch.setattr(main_mod, "compliance_notice", lambda c: "")
    import asyncio
    stop = asyncio.Event()
    await asyncio.wait_for(main_mod.heartbeat(stop), timeout=10)   # returns: refused


# ── 2. Ultima prospects: discovery, qualification, links ──

def test_discovery_searches_agencies_in_each_markets_language():
    from harvey.collectors.discover import build_queries, preset_problem
    qs = build_queries(ultima_config(), preset="ultima")
    keywords = {q.keyword() for q in qs}
    assert "agence SEO Paris, France" in keywords
    assert "SEO agency London, United Kingdom" in keywords
    assert not any("freelance" in k.lower() for k in keywords)          # phase 1: agencies only
    assert all(q.preset == "ultima" for q in qs)
    assert preset_problem("ultima", "serper") is None
    assert preset_problem("ultima", "osm") is not None


FR_AGENCY = """<html lang="fr"><head><title>Agence SEO à Lyon</title></head><body>
<h1>Agence SEO et rédaction web</h1><p>Agence de référencement naturel à Lyon. Nous accompagnons
nos clients : audit SEO, rédaction web, reporting mensuel. Nos références : 40 sites suivis.</p>
<a href="/blog/">Blog</a></body></html>"""


def test_qualification_explains_its_score_and_never_invents():
    q = qualify(name="Agence Exemple", domain="agence-exemple.fr", html=FR_AGENCY,
                text="Agence de référencement naturel à Lyon. Nous accompagnons nos clients : audit SEO, "
                     "rédaction web, reporting mensuel. Nos références : 40 sites suivis.",
                tech_stack=["WordPress"])
    assert q["segment"] == "seo_agency" and not q["disqualified"]
    assert q["language"] == "fr" and q["country"] == "FR" and q["offers_seo"]
    assert q["score"] >= 45 and q["reasons"]
    assert "homepage has no meta description" in q["opportunities"]
    assert q["decision_maker"] == ""                     # none found, none invented


def test_qualification_keeps_the_decision_maker_it_actually_found():
    contact = Prospect(first_name="Lea", last_name="Martin", title="Fondatrice")
    q = qualify(name="Agence Exemple", domain="agence-exemple.fr", text="agence SEO à Paris",
                contacts=[contact])
    assert q["decision_maker"] == "Lea Martin" and q["decision_maker_title"] == "Fondatrice"


@pytest.mark.parametrize("kw", [
    dict(name="Sunny Bakery", domain="sunnybakery.example", text="Fresh bread and pastries every morning"),
    dict(name="Clutch", domain="clutch.co", text="top seo agencies"),
    dict(name="", domain="parked.example", text="This domain is for sale"),
])
def test_unrelated_companies_are_disqualified(kw):
    assert qualify(**kw)["disqualified"]


def test_angles_vary_and_fit_the_prospect():
    q = qualify(name="Web Studio", domain="webstudio.example",
                text="web design agency building WordPress sites for our clients")
    first = choose_angle(q, {})
    assert first == "web_agency_upsell"
    used = {first: 3}
    assert choose_angle(q, used) != first


def test_tracked_link_is_the_real_destination_with_utm():
    link = tracked_link(ultima_config(), language="fr", campaign=campaign_slug("seo_agency", "fr"),
                        content="multi_site_agency")
    assert link.startswith("https://www.ultimaseoai.com/fr/?")
    assert "utm_source=harvey" in link and "utm_medium=email" in link
    assert "utm_campaign=ultima-seo-agency-fr-" in link and "utm_content=multi_site_agency" in link


def test_draft_checks_refuse_unbacked_claims_and_other_products():
    link = "https://www.ultimaseoai.com/en/?utm_source=harvey"
    good = place_link("Hi Lea, I saw your agency handles 40 client sites. Ultima SEO AI keeps audits, "
                      "plans and approved drafts for each site in one place, with reports under your "
                      "brand. There's a 3-day free trial: [LINK] Worth a look for your team?\nSam", link)
    assert check_draft("one place for 40 sites", good, link=link) == []
    assert any("claims" in p for p in check_draft("x", good + " Guaranteed page 1.", link=link))
    assert any("another product" in p for p in check_draft("x", good + " Try QRIBLY too.", link=link))
    assert any("tracked" in p for p in check_draft("x", good.replace(link, "https://evil.example"), link=link))


# ── 3. Writing with Claude (stubbed), approval, duplicates, opt-outs ──

class StubBrain:
    """Plays Claude: returns a grounded draft; the first reply breaks a rule."""

    def __init__(self, bad_first=False):
        self.prompts, self.bad_first = [], bad_first

    def load_prompt(self, name, **kw):
        return f"prompt:{name}"

    def load_skills_for_agent(self, *_):
        return ""

    async def think_json(self, prompt, task="", **kw):
        self.prompts.append((task, prompt))
        if task == "ultima_follow_ups":
            return [{"step": 2, "subject": "Re: client reports", "body": "Hi {{first_name}}, one more "
                     "thing: reports under your own brand for each client. [LINK] Useful?", "delay_days": 4},
                    {"step": 3, "subject": "Re: closing the loop", "body": "I'll leave it here. Thanks.",
                     "delay_days": 5}]
        body = ("Bonjour Lea, j'ai vu que votre agence suit une quarantaine de sites clients et propose "
                "de la rédaction web. Ultima SEO AI réunit l'audit, le plan éditorial et des brouillons "
                "d'articles que vous validez avant publication sur WordPress, avec des rapports à votre "
                "marque. L'essai gratuit dure 3 jours : [LINK] Cela vaut-il un coup d'œil ?\nSam")
        if self.bad_first and len(self.prompts) == 1:
            body += " Résultats garantis."
        return {"analysis": {"what_they_do": "agence SEO à Lyon", "who_they_sell_to": "PME",
                             "offers_seo": "yes", "need_ultima_meets": "production de contenu",
                             "advantage_for_manager": "moins de temps par client"},
                "angle": "content_production", "subject": "vos 40 sites clients", "body": body}


async def seed_agency(state, email="lea@agence-exemple.fr", status="new", estatus="verified"):
    cid = await state.add_company(Company(name="Agence Exemple", domain="agence-exemple.fr",
                                          description="Agence de référencement naturel à Lyon : audit SEO, "
                                                      "rédaction web, reporting mensuel pour nos clients.",
                                          tech_stack=["WordPress"]))
    return await state.add_prospect(Prospect(company_id=cid, first_name="Lea", last_name="Martin",
                                             title="Fondatrice", company="Agence Exemple", email=email,
                                             email_status=estatus, status=status))


def make_writer(state, brain, cfg=None):
    from harvey.agents.writer import Writer
    w = Writer(brain, state, cfg or ultima_config())
    w.skills = ""
    return w


@pytest.mark.asyncio
async def test_claude_writes_a_personal_email_that_waits_for_approval(state):
    pid = await seed_agency(state)
    brain = StubBrain(bad_first=True)
    result = await UltimaWriter(make_writer(state, brain)).run([await state.get_prospect(pid)])
    assert result["drafted"] == 1

    # The model was asked to understand the company first, with its facts.
    task, prompt = brain.prompts[0]
    assert task == "ultima_first_email"
    assert "What does this company do" in prompt or "prompt:writer_ultima" in prompt
    assert "Agence Exemple" in prompt and "PRODUCT KNOWLEDGE" in prompt
    # The first draft promised results: refused, rewritten.
    assert "refused" in brain.prompts[1][1]

    pending = await state.get_outbox(status="pending_review")
    assert len(pending) == 1                                       # require_approval: true
    item = pending[0]
    assert "https://www.ultimaseoai.com/fr/?utm_source=harvey" in item["body"]
    assert "[LINK]" not in item["body"] and "garanti" not in item["body"].lower()
    meta = await state.get_message_meta(item["id"])
    assert meta["segment"] == "seo_agency" and meta["language"] == "fr" and meta["angle"]
    assert "utm_content=" + meta["angle"] in meta["link"]
    assert (await state.get_prospect(pid)).status == "queued"

    # Approval works, and only then can it be sent.
    assert await state.approve_outbox(item["id"]) == 1
    from harvey.agents.sender import Sender
    provider = FakeProvider()
    sender = Sender(brain=None, state=state, config=ultima_config(), env=Env())
    sender.provider, sender.send_pacing = provider, False
    await sender._drain_due()
    assert len(provider.sent) == 1 and "ultimaseoai.com" in provider.sent[0]["body"]


@pytest.mark.asyncio
async def test_low_fit_prospects_are_disqualified_without_a_model_call(state):
    cid = await state.add_company(Company(name="Sunny Bakery", domain="sunnybakery.example",
                                          description="Fresh bread every morning"))
    pid = await state.add_prospect(Prospect(company_id=cid, first_name="Ann", email="ann@sunnybakery.example",
                                            email_status="verified"))
    brain = StubBrain()
    await UltimaWriter(make_writer(state, brain)).run([await state.get_prospect(pid)])
    assert brain.prompts == []
    assert (await state.get_prospect(pid)).status == "disqualified"


@pytest.mark.asyncio
async def test_duplicates_are_blocked(state):
    pid = await seed_agency(state)
    again = await state.add_prospect(Prospect(first_name="Lea", email="LEA@agence-exemple.fr"))
    assert again == pid                                             # same person, one record
    c2 = await state.add_company(Company(name="Agence Exemple", domain="agence-exemple.fr"))
    assert c2 == (await state.get_prospect(pid)).company_id         # same company
    w = make_writer(state, StubBrain())
    await UltimaWriter(w).run([await state.get_prospect(pid)])
    # Writing again never queues a second first email to the same person.
    await UltimaWriter(w).run([await state.get_prospect(pid)])
    assert len(await state.get_outbox()) == 1


@pytest.mark.asyncio
async def test_opt_outs_and_do_not_contact_are_respected(state):
    from harvey.agents.sender import Sender
    pid = await seed_agency(state)
    await UltimaWriter(make_writer(state, StubBrain())).run([await state.get_prospect(pid)])
    await state.approve_outbox()
    await state.update_prospect_status(pid, "opted_out")
    provider = FakeProvider()
    sender = Sender(brain=None, state=state, config=ultima_config(), env=Env())
    sender.provider, sender.send_pacing = provider, False
    await sender._drain_due()
    assert provider.sent == []
    assert (await state.get_outbox(status="cancelled"))[0]["error"].startswith("prospect status")


@pytest.mark.asyncio
async def test_the_writer_routes_ultima_prospects_through_the_ultima_writer(state):
    pid = await seed_agency(state)
    brain = StubBrain()
    await make_writer(state, brain).run()
    assert brain.prompts and brain.prompts[0][0] == "ultima_first_email"
    assert len(await state.get_outbox(status="pending_review")) == 1
    assert (await state.get_prospect(pid)).status == "queued"


# ── 4. Funnel ──

@pytest.mark.asyncio
async def test_funnel_never_confuses_clicks_signups_and_customers(state, tmp_path):
    from harvey.ultima import funnel
    pid = await seed_agency(state)
    await UltimaWriter(make_writer(state, StubBrain())).run([await state.get_prospect(pid)])
    report = await funnel.build(state)
    s, r = report["stages"], report["rates"]
    assert s["companies_discovered"] == 1 and s["contacts_identified"] == 1
    assert s["messages_drafted"] == 1 and s["emails_sent"] == 0
    assert s["clicks"] is None and s["signups"] is None and s["paying_customers"] is None
    assert r["click_rate"] is None and r["deliverability_rate"] is None
    assert "not imported yet" in funnel.render(report)

    meta = report["by_message"][0]
    csv_path = tmp_path / "results.csv"
    csv_path.write_text("utm_campaign,utm_content,period,clicks,visits,signups,paid\n"
                        f"{meta['utm_campaign']},{meta['angle']},2026-12,3,3,1,\n", encoding="utf-8")
    assert await funnel.import_csv(state, str(csv_path)) == 1
    report = await funnel.build(state)
    assert report["stages"]["clicks"] == 3 and report["stages"]["signups"] == 1
    assert report["stages"]["paying_customers"] is None          # unknown stays unknown
    assert report["rates"]["signup_rate_per_click"] == 33.3


# ── 5. Activation keeps the mail settings ──

def test_activation_keeps_smtp_and_replaces_the_product(tmp_path, monkeypatch):
    import yaml
    from harvey.ultima import activate as act
    root = tmp_path
    (root / "skills").mkdir()
    (root / "profiles").mkdir()
    (root / "harvey").mkdir()
    (root / "profiles" / "ultima_seo_ai.yaml").write_text(act.PROFILE.read_text(encoding="utf-8"), encoding="utf-8")
    (root / "harvey" / "ultima_seo_ai_product_knowledge.md").write_text("Ultima facts", encoding="utf-8")
    (root / "skills" / "product_knowledge.md").write_text("QRIBLY menus", encoding="utf-8")
    old = {"persona": {"name": "Sam", "email": "sam@example.com", "company": "QRIBLY", "role": "QRIBLY founder",
                       "linkedin": "", "tone": "direct"},
           "product": {"name": "QRIBLY"}, "icp": {"industries": ["restaurants"]},
           "channels": {"email": {"provider": "smtp", "max_daily_sends": 20, "require_approval": True,
                                  "link_domains": ["qribly.com"]}},
           "usage": {"heartbeat_interval_minutes": 30}}
    (root / "harvey.local.yaml").write_text(yaml.safe_dump(old), encoding="utf-8")
    monkeypatch.setattr(act, "PROJECT_ROOT", root)
    monkeypatch.setattr(act, "PROFILE", root / "profiles" / "ultima_seo_ai.yaml")
    monkeypatch.setattr(act, "KNOWLEDGE", root / "harvey" / "ultima_seo_ai_product_knowledge.md")
    report = act.activate()
    new = yaml.safe_load((root / "harvey.local.yaml").read_text(encoding="utf-8"))
    assert new["product"]["name"] == "Ultima SEO AI"
    assert new["channels"]["email"]["provider"] == "smtp" and new["channels"]["email"]["max_daily_sends"] == 20
    assert new["channels"]["email"]["require_approval"] is True
    assert new["channels"]["email"]["link_domains"] == ["ultimaseoai.com", "www.ultimaseoai.com"]
    assert new["persona"]["email"] == "sam@example.com" and new["persona"]["role"] == "Founder"
    assert new["usage"] == {"heartbeat_interval_minutes": 30}
    assert len(report["backups"]) == 1 and "QRIBLY" in open(report["backups"][0]).read()
    assert (root / "skills" / "product_knowledge.md").read_text() == "Ultima facts"
    assert report["skills_archived"]
