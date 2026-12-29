from __future__ import annotations

from datetime import datetime

import pytest

from app.models import ResumeProfile, ScoredJob
from app.services.storage import MAX_SEARCHES, Storage
from app.services.summary import weekly_summary
from tests.test_storage import _response

NOW = datetime.fromisoformat("2026-12-29T06:30:00+00:00")  # Tue 29 Dec, 12:00 IST; week starts 23 Dec


@pytest.fixture
def store(tmp_path) -> Storage:
    return Storage(tmp_path / "data")


def _job(company, score, n, first_seen, missing=(), title="Backend Engineer"):
    return ScoredJob(id=f"jsearch:{company}:{n}", title=f"{title} {n}", company=company, url=f"https://{company}/{n}",
                     source="jsearch", match_score=score, first_seen=first_seen, missing_skills=list(missing))


def _at(monkeypatch, iso):
    monkeypatch.setattr("app.services.storage.now_iso", lambda: iso)


def _save(store, monkeypatch, iso, jobs):
    _at(monkeypatch, iso)
    store.save_search(_response(jobs), location="Chennai", queries=["Backend"], trigger="scheduled")


def test_weekly_summary(store, monkeypatch):
    store.save_profile(ResumeProfile(skills=["C#", "Docker"], avoid_skills=["Java"]))
    old = "2026-12-10T02:30:00+00:00"
    _save(store, monkeypatch, "2026-12-20T02:30:00+00:00", [_job("Outside", 99, 1, old)])  # before the week
    _save(store, monkeypatch, "2026-12-24T02:30:00+00:00", [
        _job("Zoho", 85, 1, "2026-12-24T02:30:00+00:00", ["AWS", "Java", "docker"]),
        _job("Zoho Corp Pvt Ltd", 70, 2, old, ["AWS", "Kafka"]),
        _job("Acme", 62, 1, old, ["aws"])])
    _save(store, monkeypatch, "2026-12-28T02:30:00+00:00", [
        _job("Zoho", 88, 1, "2026-12-24T02:30:00+00:00", ["AWS", "Java", "docker"]),  # same job again
        _job("Beta", 81, 1, "2026-12-28T02:30:00+00:00", ["Kafka "])])

    # Tracker: an application last week, one this week, a reply, an interview ahead.
    _at(monkeypatch, "2026-12-15T05:00:00+00:00")
    store.track(_job("Old Apply", 70, 1, old), "applied")
    store.track(_job("Iv", 75, 1, old), "applied")
    _at(monkeypatch, "2026-12-24T05:00:00+00:00")
    store.track(_job("Acme", 62, 1, old), "applied")
    store.track(_job("Beta", 81, 1, ""), "saved")
    _at(monkeypatch, "2026-12-26T05:00:00+00:00")
    tracked = store.track(_job("Iv", 75, 1, old), "interviewing")
    store.update_tracked(tracked.key, interview_at="2027-01-05T10:30")
    store.track(_job("Nope", 40, 1, old), "dismissed")

    w = weekly_summary(store, 7, now=NOW)
    assert w.start == "2026-12-23T00:00:00+05:30" and w.searches == 2 and not w.partial
    assert w.jobs == 4 and w.new_jobs == 2 and w.strong_matches == 2  # Zoho 1 (88) and Beta (81)
    assert [(j.company, j.match_score) for j in w.top_new_jobs] == [("Zoho", 88), ("Beta", 81)]

    zoho = w.companies[0]  # "Zoho" and "Zoho Corp Pvt Ltd" are one company
    assert (zoho.company, zoho.jobs, zoho.new, zoho.best_score) == ("Zoho", 2, 1, 88)
    assert {c.company for c in w.companies} == {"Zoho", "Acme", "Beta"}

    # Counted once per job; case and spaces ignored; profile skills and "not my stack" left out.
    assert [(s.skill, s.jobs) for s in w.missing_skills] == [("AWS", 3), ("Kafka", 2)]

    assert [e.company for e in w.applied] == ["Acme"]  # Old Apply / Iv applied before the week
    assert [(e.company, e.status) for e in w.replies] == [("Iv", "interviewing")]
    assert w.saved == 1 and w.dismissed == 1
    assert w.waiting == 2  # Old Apply and Acme still have no reply
    assert w.follow_up_due == 1  # Old Apply: 14 days
    assert [(e.company, e.at) for e in w.interviews] == [("Iv", "2027-01-05T10:30")]

    # A past interview isn't listed as upcoming.
    store.update_tracked(tracked.key, interview_at="2026-12-28T10:00")
    assert weekly_summary(store, 7, now=NOW).interviews == []


def test_weekly_summary_empty(store):
    w = weekly_summary(store, 7, now=NOW)
    assert w.searches == 0 and w.jobs == 0 and w.companies == [] and w.missing_skills == []
    assert w.applied == [] and w.waiting == 0 and not w.partial


def test_weekly_summary_says_when_history_is_cut_short(store, monkeypatch):
    for day in range(MAX_SEARCHES):  # 20 searches in 4 days: the history no longer reaches the 23rd
        _save(store, monkeypatch, f"2026-12-{26 + day // 5}T0{day % 5}:30:00+00:00", [])
    assert weekly_summary(store, 7, now=NOW).partial
    assert not weekly_summary(store, 1, now=NOW).partial  # today is fully covered
