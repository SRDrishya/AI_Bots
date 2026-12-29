"""The weekly summary: what the searches found and what you did about it.

Built from the saved searches (merged with combine_searches) and the tracker. Returns
data only; the page words it."""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone

from pydantic import BaseModel, Field

from app.models import ScoredJob, TrackingStatus, board_label
from app.services.filtering import normalize_company
from app.services.storage import MAX_SEARCHES, Storage

STRONG_MATCH = 80        # a score worth a look first
TOP_COMPANIES = 10
TOP_SKILLS = 10
TOP_JOBS = 5
REPLY_STATUSES = ("interviewing", "offer", "rejected")


class CompanyCount(BaseModel):
    company: str
    jobs: int                              # different jobs from this company in the period
    new: int                               # of those, first seen in the period
    best_score: int


class SkillCount(BaseModel):
    skill: str
    jobs: int                              # jobs that asked for it and you don't list it


class TrackerEvent(BaseModel):
    key: str
    title: str
    company: str
    status: TrackingStatus
    at: str                                # when it moved to `status` (or the interview time)


class WeeklySummary(BaseModel):
    days: int
    start: str                             # ISO, start of the first calendar day (IST)
    end: str
    searches: int                          # saved searches in the period
    partial: bool                          # older searches from the period were already deleted
    jobs: int                              # different jobs shown (dismissed ones left out)
    new_jobs: int                          # first seen in the period
    strong_matches: int                    # jobs scoring STRONG_MATCH or more
    top_new_jobs: list[ScoredJob] = Field(default_factory=list)
    companies: list[CompanyCount] = Field(default_factory=list)
    missing_skills: list[SkillCount] = Field(default_factory=list)
    applied: list[TrackerEvent] = Field(default_factory=list)      # applications sent in the period
    replies: list[TrackerEvent] = Field(default_factory=list)      # moved to interviewing / offer / rejected
    saved: int = 0                         # jobs saved in the period
    dismissed: int = 0                     # jobs marked "not interested" in the period
    waiting: int = 0                       # applications still without a reply (any age)
    follow_up_due: int = 0
    interviews: list[TrackerEvent] = Field(default_factory=list)   # interviews from now on


def _at(iso: str) -> datetime | None:
    try:
        t = datetime.fromisoformat(iso)
    except (TypeError, ValueError):
        return None
    return t if t.tzinfo else None


def weekly_summary(store: Storage, days: int = 7, now: datetime | None = None) -> WeeklySummary:
    now = now or datetime.now(timezone.utc)
    combined = store.combine_searches(days, now=now)
    start = datetime.fromisoformat(combined.start)
    jobs = combined.response.jobs

    def is_new(job: ScoredJob) -> bool:
        first = _at(job.first_seen)
        return first is not None and first >= start

    # More searches than the history keeps: the oldest kept one may not reach back to `start`.
    kept = store.list_searches()
    partial = len(kept) >= MAX_SEARCHES and datetime.fromisoformat(kept[-1].created_at) > start

    by_company: dict[str, list[ScoredJob]] = {}
    for job in jobs:
        by_company.setdefault(normalize_company(job.company) or job.company.lower(), []).append(job)
    companies = sorted(
        (CompanyCount(company=board_label(group[0].company) or group[0].company, jobs=len(group),
                      new=sum(map(is_new, group)), best_score=max(j.match_score for j in group))
         for group in by_company.values()),
        key=lambda c: (c.jobs, c.new, c.best_score), reverse=True)

    profile = store.load_profile()
    # Skills added to the profile since, or marked "not my stack", no longer count as missing.
    skip = {s.lower() for s in ([*profile.skills, *profile.avoid_skills] if profile else [])}
    skills: Counter[str] = Counter()
    names: dict[str, str] = {}
    for job in jobs:
        for skill in {s.strip() for s in job.missing_skills if s.strip()}:
            low = skill.lower()
            if low not in skip:
                skills[low] += 1
                names.setdefault(low, skill)

    applied, replies, interviews = [], [], []
    saved = dismissed = 0
    tracked = store.list_tracked()
    for item in tracked:
        def event(status: TrackingStatus, at: str) -> TrackerEvent:
            return TrackerEvent(key=item.key, title=item.job.title, company=item.job.company,
                                status=status, at=at)
        for change in item.history:
            when = _at(change.at)
            if when is None or not start <= when <= now:
                continue
            if change.status == "applied":
                applied.append(event("applied", change.at))
            elif change.status in REPLY_STATUSES:
                replies.append(event(change.status, change.at))
            elif change.status == "saved":
                saved += 1
            elif change.status == "dismissed":
                dismissed += 1
        if item.status == "interviewing" and item.interview_at:
            when = datetime.fromisoformat(item.interview_at)
            when = when if when.tzinfo else when.replace(tzinfo=start.tzinfo)
            if when >= now:
                interviews.append(event("interviewing", item.interview_at))

    new_jobs = [j for j in jobs if is_new(j)]
    return WeeklySummary(
        days=days,
        start=combined.start,
        end=combined.end,
        searches=len(combined.searches),
        partial=partial,
        jobs=len(jobs),
        new_jobs=len(new_jobs),
        strong_matches=sum(j.match_score >= STRONG_MATCH for j in jobs),
        top_new_jobs=sorted(new_jobs, key=lambda j: j.match_score, reverse=True)[:TOP_JOBS],
        companies=companies[:TOP_COMPANIES],
        missing_skills=[SkillCount(skill=names[s], jobs=n) for s, n in skills.most_common(TOP_SKILLS)],
        applied=sorted(applied, key=lambda e: e.at, reverse=True),
        replies=sorted(replies, key=lambda e: e.at, reverse=True),
        saved=saved,
        dismissed=dismissed,
        waiting=sum(item.status == "applied" for item in tracked),
        follow_up_due=sum(item.follow_up_state(now) is not None for item in tracked),
        interviews=sorted(interviews, key=lambda e: e.at),
    )
