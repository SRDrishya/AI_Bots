from __future__ import annotations

import pytest

from app.models import JobListing, ResumeProfile, ScoredJob
from app.services.preferences import apply_avoid, avoid_reason, update_rules

ME = ResumeProfile(skills=["C#", ".NET", "React", "SQL Server"], avoid_skills=["Java"], avoid_companies=["RELX"])


def job(title="Software Engineer", company="Acme") -> JobListing:
    return JobListing(id=f"x:{title}:{company}", title=title, company=company, location="Chennai", url="u", source="jsearch")


@pytest.mark.parametrize("title, company, reason", [
    ("Java Full Stack Developer", "Acme", "avoided_skill"),
    ("Senior Java Developer (Spring Boot)", "Acme", "avoided_skill"),   # Spring Boot isn't yours either
    ("Java + React Developer", "Acme", None),                          # React is yours: kept
    ("JavaScript Developer", "Acme", None),                            # Java != JavaScript
    ("Software Engineer", "Acme", None),                               # no technology named
    (".NET Developer", "RELX India (Pvt) Ltd Risk div", "avoided_company"),
    (".NET Developer", "relx", "avoided_company"),
    (".NET Developer", "Relxy Labs", None),                            # whole words only
])
def test_avoid_reason(title, company, reason):
    assert avoid_reason(job(title, company), ME) == reason


def test_no_rules_keeps_everything():
    jobs = [job("Java Developer"), job(company="RELX")]
    kept, dropped = apply_avoid(jobs, ResumeProfile(skills=["C#"]))
    assert kept == jobs and not dropped


def test_apply_avoid_counts():
    kept, dropped = apply_avoid([job("Java Developer"), job(company="RELX Group"), job(".NET Developer")], ME)
    assert [j.title for j in kept] == [".NET Developer"]
    assert dropped == {"avoided_skill": 1, "avoided_company": 1}


def test_update_rules_dedupes_and_removes():
    p = update_rules(ME, add_skills=["java", "Angular"], add_companies=["RELX Pvt Ltd", "Jobgether"],
                     remove_skills=[], remove_companies=[])
    assert p.avoid_skills == ["Java", "Angular"]          # alias/case duplicates ignored
    assert p.avoid_companies == ["RELX", "Jobgether"]     # suffix-only difference is a duplicate
    p = update_rules(p, [], [], remove_skills=["JAVA"], remove_companies=["relx"])
    assert p.avoid_skills == ["Angular"] and p.avoid_companies == ["Jobgether"]


def test_scored_job_exposes_title_skills():
    j = ScoredJob(**job("Lead Java Full Stack Developer - Angular").model_dump(), match_score=50)
    assert j.title_skills == ["Java", "Angular"]
    assert "title_skills" in j.model_dump()
