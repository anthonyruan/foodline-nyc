import sys
import urllib.error
from datetime import time
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))

import agent
import data
from matching import Donation, OfferDesk, OfferError, find_pantries


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    """Tests never call Claude or the live APIs, so they also cover the CSV backup."""
    def no_network(*args, **kwargs):
        raise urllib.error.URLError("offline")
    monkeypatch.setattr(data.urllib.request, "urlopen", no_network)
    monkeypatch.setenv("DEMO_MODE", "true")


@pytest.fixture
def areas():
    return data.load_neighborhoods()[0]


def make_site(**changes):
    site = {"id": "A", "name": "A", "need": 5, "lat": 40.76, "lng": -73.83, "has_refrigeration": True,
            "capacity_lbs": 100, "accepts_until": "20:00", "reply": "accept", "decline_reason": ""}
    return {**site, **changes}


HOME = {"lat": 40.76, "lng": -73.83}


def match(site, donation=Donation("soup", 40, "X", time(20), True), now=time(17), exclude=()):
    return find_pantries(donation, HOME, [site], now, exclude)


def test_filters_and_grouping(areas):
    assert len(data.load_donation_rows()) == 90
    assert len(data.load_sites(areas)) == 79


def test_csv_backup_is_reported():
    assert data.load_neighborhoods()[1] is False
    markets, live = data.load_markets()
    assert markets and live is False


def test_good_site_matches():
    assert len(match(make_site())[0]) == 1


@pytest.mark.parametrize("changes, reason", [
    ({"has_refrigeration": False}, "no refrigeration"),
    ({"capacity_lbs": 39}, "not enough space"),
    ({"accepts_until": "17:29"}, "closed by delivery time"),
])
def test_site_rules(changes, reason):
    assert match(make_site(**changes))[:2] == ([], {reason: 1})


def test_deadline_rule():
    donation = Donation("soup", 40, "X", time(17, 29), True)
    assert match(make_site(), donation)[1] == {"cannot arrive before the deadline": 1}


def test_radius_expands_once():
    ranked, _, radius = match(make_site(lat=40.76 + 4 / 69))
    assert len(ranked) == 1 and radius == 6
    assert match(make_site(lat=40.76 + 7 / 69))[0] == []


def test_offer_needs_approval_of_exact_message():
    desk, site = OfferDesk(), make_site()
    with pytest.raises(OfferError):
        desk.send_offer(site, "Hi")
    desk.approve(site, "Hi")
    with pytest.raises(OfferError):
        desk.send_offer(site, "Changed")
    with pytest.raises(OfferError):
        desk.send_offer(make_site(id="B"), "Hi")
    assert desk.offers == []


def test_no_repeat_and_five_offer_limit():
    desk = OfferDesk()
    for i in range(5):
        desk.approve(make_site(id=str(i)), "Hi")
        desk.send_offer(make_site(id=str(i)), "Hi")
    for site_id in ("0", "new"):
        desk.approve(make_site(id=site_id), "Hi")
        with pytest.raises(OfferError):
            desk.send_offer(make_site(id=site_id), "Hi")
    assert match(make_site(id="0"), exclude=desk.used_ids)[0] == []


def test_refrigeration_is_never_guessed(areas):
    text = "We have 30 lbs of cooked rice in Chinatown. It must be delivered by 7:30pm."
    offline_agent = agent.OfflineAgent()
    assert agent.to_donation(offline_agent.read(text, [], areas), areas) == (None, "needs_refrigeration")
    donation, missing = agent.to_donation(
        offline_agent.read(text, [("needs_refrigeration", "no")], areas), areas)
    assert missing is None and donation.needs_refrigeration is False and donation.deadline == time(19, 30)


def click(app, label):
    next(b for b in app.button if b.label == label).click()
    app.run()
    assert not app.exception


def open_app():
    app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=30).run()
    assert not app.exception
    return app


def test_main_demo():
    app = open_app()
    click(app, "Find a pantry")
    assert app.session_state.site["name"].startswith("Coney Island Lighthouse Mission")
    click(app, "Approve and send (simulated)")
    assert app.session_state.desk.offers[0]["reason"] == "Our fridge is full tonight."
    assert "Shorefront" in app.session_state.site["name"]
    click(app, "Approve and send (simulated)")
    assert app.session_state.stage == "accepted"
    assert [o["reply"] for o in app.session_state.desk.offers] == ["decline", "accept"]


def test_missing_detail_asks_then_continues():
    app = open_app()
    click(app, "Missing detail")
    click(app, "Find a pantry")
    assert app.session_state.stage == "question"
    next(t for t in app.text_input if "refrigerated" in t.label).input("no")
    click(app, "Continue")
    assert app.session_state.stage == "offer"


def test_too_large_stops_plainly():
    app = open_app()
    click(app, "Very large")
    click(app, "Find a pantry")
    assert any("No pantry within 6 miles" in w.value for w in app.warning)


def test_claude_failure_falls_back(monkeypatch):
    def broken(self, *args):
        raise agent.AgentError("Could not connect to Claude.")
    monkeypatch.setattr(agent.ClaudeAgent, "read", broken)
    monkeypatch.setenv("DEMO_MODE", "false")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    app = open_app()
    click(app, "Find a pantry")
    assert any("offline rules" in w.value for w in app.warning)
    assert app.session_state.stage == "offer"
