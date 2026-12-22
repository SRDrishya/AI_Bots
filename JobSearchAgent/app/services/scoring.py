"""Job ↔ resume match scoring.

Hybrid strategy (agreed requirement):
  1. Local score for every job (fast, free, deterministic):
        40% title fit   — job title vs target roles / queries
        35% skill fit   — share of the job's skills the candidate has
        25% text fit    — TF-IDF cosine, resume vs description (relative to best job)
     × level fit        — penalty for seniority / required-years mismatch
     × stack fit        — penalty when the title names a stack you don't have ("Java Developer")
     + small bonuses    — local (Chennai) role, posted in the last week
  2. Gemini re-scores the top N (default 25) in batches of 10, adding reasoning
     and matched/missing skills. Final = 75% Gemini + 25% local. Any Gemini
     failure leaves the local scores in place. Jobs the AI didn't see are shifted by
     the median AI-vs-local gap of the jobs it did, so both kinds rank on one scale.
  3. AI scores are saved (storage.AIScoreCache) and reused in later searches for the
     same opening, so only jobs not scored before cost AI calls, and old jobs keep
     their AI score on a day the AI is unavailable.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import math
import re
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Protocol

from pydantic import BaseModel, Field, ValidationError

from app.models import JobListing, ResumeProfile, ScoredJob, years_required
from app.services.ai import ai_available, generate_json
from app.services.gemini import GeminiError
from app.services.skills import COMMON_SKILLS, extract_skills, normalize_skill, title_skills
from app.sources.base import _GENERIC, _words, clean_query  # shared title tokenisation

log = logging.getLogger(__name__)

W_TITLE, W_SKILLS, W_TEXT = 0.40, 0.35, 0.25
LOCAL_BONUS, RECENT_BONUS = 3, 2
# Skills nearly every web job lists: they count for less, so "HTML, CSS, Git" can't make a Java job a match.
COMMON_WEIGHT = 0.4
STACK_NONE, STACK_PARTIAL = 0.6, 0.85  # title's technologies: none of them yours / only some
GEMINI_TOP_N = 25
GEMINI_BATCH = 10
GEMINI_WEIGHT = 0.75
GEMINI_CONCURRENCY = 3
GEMINI_DESC_CHARS = 1800
CALIBRATE_MIN = 5          # AI-scored jobs needed before unchecked jobs are put on the AI's scale
CALIBRATE_MAX_SHIFT = 25

# --------------------------------------------------------------------------- #
# Title fit
# --------------------------------------------------------------------------- #
_SOFTWARE_NOUNS = {"engineer", "architect"}


def title_fit(title: str, roles: list[str]) -> tuple[float, str]:
    """Best fraction of a role's core words present in the title (0..1), and that role."""
    words = set(_words(title))
    best, best_role = 0.0, ""
    for role in roles:
        core = {w for w in _words(role) if w not in _GENERIC}
        if not core:
            continue
        frac = len(core & words) / len(core)
        if core == {"software", "engineer"} and "engineer" in words:
            frac = max(frac, 0.75)  # any engineering title is a decent fit for a generalist
        if frac > best:
            best, best_role = frac, role
    return best, best_role


# --------------------------------------------------------------------------- #
# Seniority / experience fit
# --------------------------------------------------------------------------- #
_LEVELS = [
    (0, re.compile(r"\b(intern|internship|trainee|fresher|graduate|apprentice)\b", re.I)),
    (4, re.compile(r"\b(lead|staff|principal|architect|head|director|manager|vp)\b", re.I)),
    (3, re.compile(r"\b(senior|sr\.?|iii|iv)\b", re.I)),
    (1, re.compile(r"\b(junior|jr\.?|associate|entry)\b", re.I)),
]
_PROFILE_LEVEL = {"entry": 0, "junior": 1, "mid": 2, "senior": 3, "lead": 4}


def job_level(title: str) -> int | None:
    for level, pattern in _LEVELS:
        if pattern.search(title):
            return level
    return None  # unspecified


def candidate_level(profile: ResumeProfile) -> int | None:
    if profile.seniority.lower() in _PROFILE_LEVEL:
        return _PROFILE_LEVEL[profile.seniority.lower()]
    y = profile.years_of_experience
    if y is None:
        return None
    return 0 if y < 1 else 1 if y < 3 else 2 if y < 6 else 3 if y < 10 else 4


def level_fit(job: JobListing, profile: ResumeProfile) -> tuple[float, list[str]]:
    notes: list[str] = []
    factor = 1.0
    cand = candidate_level(profile)
    lvl = job_level(job.title)
    if cand is not None and lvl is not None:
        gap = lvl - cand
        if gap >= 2:
            factor *= 0.55
            notes.append("role is well above your level")
        elif gap == 1:
            factor *= 0.85
        elif gap <= -2:
            factor *= 0.7
            notes.append("role is below your level")
    req = years_required(job.description)
    yrs = profile.years_of_experience
    if req is not None and yrs is not None:
        if req > yrs + 1:
            factor *= max(0.5, 1 - 0.08 * (req - yrs))
            notes.append(f"asks {req}+ yrs (you: {yrs:g})")
        elif req > yrs:
            notes.append(f"asks {req}+ yrs (you: {yrs:g}, close)")
        else:
            notes.append(f"asks {req}+ yrs ✓")
    return factor, notes


# --------------------------------------------------------------------------- #
# TF-IDF (tiny, dependency-free)
# --------------------------------------------------------------------------- #
_STOP = set("""a an and are as at be been but by can for from has have in into is it its of on or our
our that the their them they this to was we will with you your about across all also any who what
when where which while within work working team teams role roles job jobs company experience years
strong ability skills knowledge including using use well new help join etc must should would able""".split())


def _tokens(text: str) -> list[str]:
    return [t for t in re.findall(r"[a-z][a-z0-9+#.]*[a-z0-9+#]|[a-z]", text.lower())
            if t not in _STOP and len(t) > 1]


def tfidf_similarities(query: str, docs: list[str]) -> list[float]:
    tokenised = [Counter(_tokens(d)) for d in docs]
    q = Counter(_tokens(query))
    n = len(docs) + 1
    df = Counter()
    for tf in [*tokenised, q]:
        df.update(tf.keys())
    idf = {t: math.log((n + 1) / (c + 1)) + 1 for t, c in df.items()}

    def vec(tf: Counter) -> dict[str, float]:
        v = {t: (1 + math.log(c)) * idf[t] for t, c in tf.items()}
        norm = math.sqrt(sum(x * x for x in v.values())) or 1.0
        return {t: x / norm for t, x in v.items()}

    qv = vec(q)
    return [sum(qv.get(t, 0.0) * x for t, x in vec(tf).items()) for tf in tokenised]


# --------------------------------------------------------------------------- #
# Local scoring
# --------------------------------------------------------------------------- #
def _profile_document(profile: ResumeProfile) -> str:
    return " ".join([
        " ".join(profile.target_roles) * 2,
        " ".join(profile.skills) * 2,
        profile.summary,
        profile.raw_text_preview,
    ])


def _is_recent(posted_at: str, days: int = 7) -> bool:
    try:
        dt = datetime.fromisoformat(posted_at)
    except ValueError:
        return False
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return datetime.now(timezone.utc) - dt <= timedelta(days=days)


def _sentence(text: str) -> str:
    return (text[:1].upper() + text[1:] + ".") if text else ""


def skill_fit(job_skills: list[str], have: set[str]) -> float:
    """Weighted share of the job's skills you have; common skills count for less."""
    if not job_skills:
        return 0.5  # no detectable skills (very short description) -> neutral
    weights = {s: COMMON_WEIGHT if s.lower() in COMMON_SKILLS else 1.0 for s in job_skills}
    core_first = sorted(job_skills, key=lambda s: -weights[s])[:8]  # the 8 that matter most
    total = sum(weights[s] for s in core_first)
    got = sum(w for s, w in weights.items() if s.lower() in have)
    return min(1.0, got / total)


def stack_fit(title: str, have: set[str]) -> tuple[float, str]:
    """Penalty when the title names technologies you don't have, e.g. 'Java Full Stack Developer'."""
    named = title_skills(title)
    if not named:
        return 1.0, ""
    lacking = [s for s in named if s.lower() not in have]
    if not lacking:
        return 1.0, ""
    listed = ", ".join(lacking)
    if len(lacking) == len(named):
        return STACK_NONE, f"title asks for {listed}, not in your skills"
    return STACK_PARTIAL, f"title also asks for {listed}"


def score_local(jobs: list[JobListing], profile: ResumeProfile) -> list[ScoredJob]:
    if not jobs:
        return []
    roles = list(dict.fromkeys([*profile.target_roles, *map(clean_query, profile.search_queries)]))
    have = {s.lower() for s in profile.skills}

    sims = tfidf_similarities(_profile_document(profile), [f"{j.title} {j.title} {j.description}" for j in jobs])
    top_sim = max(sims) or 1.0

    scored: list[ScoredJob] = []
    for job, sim in zip(jobs, sims):
        t_fit, role = title_fit(job.title, roles)

        job_skills = extract_skills(f"{job.title}\n{job.description}\n{' '.join(job.tags)}")
        matched = [s for s in job_skills if s.lower() in have]
        missing = [s for s in job_skills if s.lower() not in have][:8]
        s_fit = skill_fit(job_skills, have)
        stack, stack_note = stack_fit(job.title, have)

        x_fit = sim / top_sim
        lvl, notes = level_fit(job, profile)

        raw = (W_TITLE * t_fit + W_SKILLS * s_fit + W_TEXT * x_fit) * 100 * lvl * stack
        if job.location_match == "local":
            raw += LOCAL_BONUS
        if _is_recent(job.posted_at):
            raw += RECENT_BONUS
        score = max(0, min(100, round(raw)))

        reasons = []
        if role and t_fit >= 0.99:
            reasons.append(f"title matches '{role}'")
        elif role and t_fit > 0:
            reasons.append(f"title partly matches '{role}'")
        else:
            reasons.append("title differs from your target roles")
        if stack_note:
            reasons.append(stack_note)
        if job_skills:
            reasons.append(f"{len(matched)}/{len(job_skills)} listed skills matched")
        reasons.extend(notes)

        scored.append(ScoredJob(
            **job.model_dump(),
            match_score=score,
            matched_skills=matched,
            missing_skills=missing,
            match_reasoning=_sentence("; ".join(reasons)),
            scoring_engine="local",
        ))
    scored.sort(key=lambda j: j.match_score, reverse=True)
    return scored


# --------------------------------------------------------------------------- #
# Gemini re-ranking
# --------------------------------------------------------------------------- #
class _GeminiJobScore(BaseModel):
    id: str
    score: int = Field(description="0-100 fit of this job for this candidate")
    matched_skills: list[str] = Field(default_factory=list)
    missing_skills: list[str] = Field(default_factory=list, description="Important requirements the candidate lacks")
    reasoning: str = Field(default="", description="1-2 sentences, specific to this job and candidate")


class _GeminiBatch(BaseModel):
    results: list[_GeminiJobScore]


_RANK_PROMPT = """You are an experienced technical recruiter in India. Score how well each job fits this candidate.

CANDIDATE
Target roles: {roles}
Seniority: {seniority}; experience: {years} years
Skills: {skills}
Summary: {summary}
Location preference: {locations}

SCORING GUIDE (0-100)
90+  excellent fit: role, level and core skills all match
75-89 strong fit: minor gaps
60-74 reasonable: some important gaps or level mismatch
40-59 weak: significant gaps
<40  poor fit
Weigh: role/function match > core required skills > seniority & years > nice-to-haves.
Penalise jobs whose required experience clearly exceeds the candidate's.
Return one result per job, using the job's id exactly. missing_skills: at most 5, only real requirements.

JOBS
{jobs}"""


def _job_block(key: str, job: ScoredJob) -> str:
    desc = re.sub(r"\s+", " ", job.description)[:GEMINI_DESC_CHARS]
    return (f"--- id: {key}\nTitle: {job.title}\nCompany: {job.company}\nLocation: {job.location}\n"
            f"Description: {desc}")


def _candidate(profile: ResumeProfile) -> dict[str, str]:
    """The profile fields the AI sees; also what the saved-score fingerprint is built from."""
    return {
        "roles": ", ".join(profile.target_roles) or "not specified",
        "seniority": profile.seniority or "unknown",
        "years": f"{profile.years_of_experience:g}" if profile.years_of_experience is not None else "unknown",
        "skills": ", ".join(profile.skills[:30]) or "not specified",
        "summary": profile.summary[:600] or "n/a",
        "locations": ", ".join(profile.preferred_locations) or "Chennai, Remote",
    }


def score_fingerprint(profile: ResumeProfile) -> str:
    """Changes whenever the profile or the scoring prompt changes, so saved AI scores stay fair."""
    return hashlib.sha1(json.dumps([_RANK_PROMPT, _candidate(profile), GEMINI_DESC_CHARS],
                                   sort_keys=True).encode()).hexdigest()[:16]


async def _rank_batch(batch: list[ScoredJob], profile: ResumeProfile, api_key: str, model: str) -> dict[str, _GeminiJobScore]:
    keys = {f"j{i + 1}": job for i, job in enumerate(batch)}
    prompt = _RANK_PROMPT.format(**_candidate(profile), jobs="\n".join(_job_block(k, j) for k, j in keys.items()))
    result = await generate_json(api_key=api_key, model=model, prompt=prompt, schema=_GeminiBatch, temperature=0.1,
                                 fast=True)
    return {keys[r.id].id: r for r in result.results if r.id in keys}


def _apply_gemini(job: ScoredJob, g: _GeminiJobScore) -> ScoredJob:
    ai_score = max(0, min(100, g.score))
    return job.model_copy(update={
        "match_score": round(GEMINI_WEIGHT * ai_score + (1 - GEMINI_WEIGHT) * job.match_score),
        "matched_skills": [normalize_skill(s) for s in g.matched_skills if s.strip()] or job.matched_skills,
        "missing_skills": [normalize_skill(s) for s in g.missing_skills if s.strip()][:5] or job.missing_skills,
        "match_reasoning": g.reasoning.strip() or job.match_reasoning,
        "scoring_engine": "gemini",
    })


def _calibrate(jobs: list[ScoredJob], local_scores: dict[str, int]) -> list[ScoredJob]:
    """Put jobs the AI didn't see on the AI's scale, so they can't outrank checked jobs on
    a generous local score alone: shift them by the median (final - local) gap of this
    search's AI-scored jobs. Needs CALIBRATE_MIN AI-scored jobs to be a fair estimate."""
    gaps = sorted(j.match_score - local_scores[j.id] for j in jobs if j.scoring_engine == "gemini")
    if len(gaps) < CALIBRATE_MIN:
        return jobs
    mid = len(gaps) // 2
    shift = round(gaps[mid] if len(gaps) % 2 else (gaps[mid - 1] + gaps[mid]) / 2)
    shift = max(-CALIBRATE_MAX_SHIFT, min(CALIBRATE_MAX_SHIFT, shift))
    if shift == 0:
        return jobs
    note = f" Not AI-checked: score moved {shift:+d} to match the AI's scoring in this search."
    return [j if j.scoring_engine == "gemini" else j.model_copy(update={
        "match_score": max(0, min(100, j.match_score + shift)),
        "match_reasoning": (j.match_reasoning + note).strip(),
    }) for j in jobs]


@dataclass
class ScoringResult:
    jobs: list[ScoredJob]
    engine: str  # code: "local" | "gemini" | "gemini_partial" | "local_ai_failed" (details go to the log)


class ScoreCache(Protocol):
    """AI scores kept between searches (storage.AIScoreCache)."""
    def get(self, job: ScoredJob) -> dict | None: ...
    def put(self, job: ScoredJob, score: dict) -> None: ...


def _from_cache(entry: dict, job: ScoredJob) -> _GeminiJobScore | None:
    try:
        return _GeminiJobScore(id=job.id, **{k: entry[k] for k in ("score", "matched_skills", "missing_skills",
                                                                     "reasoning") if k in entry})
    except (ValidationError, TypeError):
        return None


async def score_jobs(
    jobs: list[JobListing],
    profile: ResumeProfile,
    gemini_api_key: str = "",
    gemini_model: str = "",
    top_n: int = GEMINI_TOP_N,
    cache: ScoreCache | None = None,
) -> ScoringResult:
    """Local score for every job; AI score for any job scored before (from cache, free) and
    for the best top_n of the rest (new AI calls, saved to the cache)."""
    local = score_local(jobs, profile)
    ai: dict[str, _GeminiJobScore] = {}
    if cache is not None:
        for job in local:
            if (entry := cache.get(job)) and (hit := _from_cache(entry, job)):
                ai[job.id] = hit
    reused = len(ai)

    errors: list[str] = []
    todo = [j for j in local[:top_n] if j.id not in ai] if top_n > 0 else []
    if todo and ai_available(gemini_api_key):
        batches = [todo[i:i + GEMINI_BATCH] for i in range(0, len(todo), GEMINI_BATCH)]
        semaphore = asyncio.Semaphore(GEMINI_CONCURRENCY)

        async def run(batch: list[ScoredJob]):
            async with semaphore:
                return await _rank_batch(batch, profile, gemini_api_key, gemini_model)

        outcomes = await asyncio.gather(*(run(b) for b in batches), return_exceptions=True)
        by_id = {j.id: j for j in todo}
        for outcome in outcomes:
            if isinstance(outcome, BaseException):
                log.warning("Gemini scoring batch failed: %s", outcome)
                errors.append(str(outcome) if isinstance(outcome, GeminiError) else type(outcome).__name__)
                continue
            ai.update(outcome)
            if cache is not None:
                for job_id, g in outcome.items():
                    cache.put(by_id[job_id], g.model_dump(exclude={"id"}))
    log.info("AI scores: %d reused from earlier searches, %d new", reused, len(ai) - reused)

    if not ai:
        if errors:
            log.warning("AI scoring unavailable, using local scores: %s", errors[0])
            return ScoringResult(local, "local_ai_failed")
        return ScoringResult(local, "local")

    final = _calibrate([_apply_gemini(j, ai[j.id]) if j.id in ai else j for j in local],
                       {j.id: j.match_score for j in local})
    final.sort(key=lambda j: (j.match_score, j.scoring_engine == "gemini"), reverse=True)
    if errors:
        log.warning("AI scored only part of the jobs: %s", errors[0])
    engine = "gemini" if not errors else "gemini_partial"
    return ScoringResult(final, engine)
