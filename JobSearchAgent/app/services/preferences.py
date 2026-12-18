"""Rules from "Not interested": skills and companies the user never wants to see.

Rules live on the profile (avoid_skills / avoid_companies) and are applied to
every search before scoring, so dropped jobs cost no AI calls.

  * company rule  - the company name contains the avoided name as whole words,
                    ignoring case, punctuation and legal suffixes
                    ("RELX" matches "RELX India (Pvt) Ltd").
  * skill rule    - the title names an avoided technology and none of the
                    user's own skills ("Java Developer" is dropped; "Java + React
                    Developer" is kept when React is one of yours).
"""
from __future__ import annotations

import re
from collections import Counter

from app.models import JobListing, ResumeProfile
from app.services.skills import normalize_skill, title_skills

_SUFFIXES = {"inc", "llc", "ltd", "limited", "pvt", "private", "plc", "corp", "corporation",
             "co", "company", "gmbh", "llp", "the"}


def company_words(name: str) -> list[str]:
    return [w for w in re.findall(r"[a-z0-9&]+", name.lower()) if w not in _SUFFIXES]


def _contains(words: list[str], part: list[str]) -> bool:
    n = len(part)
    return n > 0 and any(words[i:i + n] == part for i in range(len(words) - n + 1))


def avoid_reason(job: JobListing, profile: ResumeProfile) -> str | None:
    """'avoided_company' / 'avoided_skill' when a rule drops the job, else None."""
    words = company_words(job.company)
    if any(_contains(words, company_words(c)) for c in profile.avoid_companies):
        return "avoided_company"
    if profile.avoid_skills:
        named = {s.lower() for s in title_skills(job.title)}
        avoided = {normalize_skill(s).lower() for s in profile.avoid_skills}
        mine = {normalize_skill(s).lower() for s in profile.skills}
        if named & avoided and not named & mine:
            return "avoided_skill"
    return None


def apply_avoid(jobs: list[JobListing], profile: ResumeProfile) -> tuple[list[JobListing], Counter[str]]:
    kept: list[JobListing] = []
    dropped: Counter[str] = Counter()
    for job in jobs:
        reason = avoid_reason(job, profile)
        if reason:
            dropped[reason] += 1
        else:
            kept.append(job)
    return kept, dropped


def _merge(current: list[str], add: list[str], remove: list[str], key) -> list[str]:
    gone = {key(r) for r in remove}
    out: dict[str, str] = {key(c): c for c in current if key(c) not in gone}
    for a in add:
        a = a.strip()
        if a and key(a) not in out and key(a) not in gone:
            out[key(a)] = a
    return list(out.values())


def update_rules(profile: ResumeProfile, add_skills: list[str], add_companies: list[str],
                 remove_skills: list[str], remove_companies: list[str]) -> ResumeProfile:
    skill_key = lambda s: normalize_skill(s).lower()  # noqa: E731
    company_key = lambda c: " ".join(company_words(c))  # noqa: E731
    return profile.model_copy(update={
        "avoid_skills": _merge(profile.avoid_skills, [normalize_skill(s) for s in add_skills],
                               remove_skills, skill_key),
        "avoid_companies": _merge(profile.avoid_companies, add_companies, remove_companies, company_key),
    })
