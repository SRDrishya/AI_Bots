"""End-to-end search pipeline used by the API and the scheduler.

fetch (all sources, concurrent) -> refine (location filter + de-dup)
-> drop jobs matching your "Not interested" rules
-> score (local + Gemini top-N, reusing saved AI scores) -> annotate (new / tracked, hide dismissed)
-> drop scores below min_score -> cap to max_results -> mark seen -> save to history
-> email the new jobs
"""
from __future__ import annotations

import logging
from typing import Literal

from app.models import SearchRequest, SearchResponse
from app.services.filtering import refine_jobs
from app.services.notify import notify_new_jobs
from app.services.preferences import apply_avoid
from app.services.scoring import score_fingerprint, score_jobs
from app.services.storage import Storage, get_storage
from app.sources import build_context, fetch_all
from app.sources.quota import QuotaTracker

log = logging.getLogger(__name__)


async def run_search(
    request: SearchRequest,
    storage: Storage | None = None,
    trigger: Literal["manual", "scheduled"] = "manual",
) -> SearchResponse:
    """Run a full search. Raises ValueError if there's nothing to search for."""
    storage = storage or get_storage()
    if request.ats_boards is None:  # the companies watched on the Schedule & sources page
        request = request.model_copy(update={"ats_boards": storage.load_companies()})
    # Validates queries, resolves keys (request overrides .env), attaches the quota guard.
    ctx = build_context(request, quota=QuotaTracker(storage))

    raw_jobs, statuses = await fetch_all(request, ctx=ctx)
    refined = refine_jobs(raw_jobs, city=ctx.city, remote_only=request.remote_only)
    wanted, avoided = apply_avoid(refined.jobs, request.profile)
    ai_cache = storage.ai_score_cache(score_fingerprint(request.profile))
    scored = await score_jobs(wanted, request.profile, ctx.keys.gemini_api_key, ctx.keys.gemini_model,
                              cache=ai_cache)
    ai_cache.save()
    annotated = storage.annotate(scored.jobs)

    good = [j for j in annotated.jobs if j.match_score >= request.min_score]
    shown = good[: request.max_results]
    storage.mark_seen(shown)

    excluded = dict(refined.excluded) | dict(avoided)
    if len(good) < len(annotated.jobs):
        excluded["below_min_score"] = len(annotated.jobs) - len(good)
    if annotated.hidden_count:
        excluded["dismissed"] = annotated.hidden_count

    response = SearchResponse(
        total_fetched=len(raw_jobs),
        total_returned=len(shown),
        scoring_engine=scored.engine,
        sources=statuses,
        excluded=excluded,
        duplicates_merged=refined.duplicates_merged,
        jobs=shown,
        new_count=sum(j.is_new for j in shown),
    )
    summary = storage.save_search(response, location=request.location, queries=ctx.queries, trigger=trigger)
    log.info("Search %s: %d fetched -> %d shown (%d new), engine=%s",
             summary.id, len(raw_jobs), len(shown), response.new_count, scored.engine)
    response = response.model_copy(update={"search_id": summary.id})
    notice = await notify_new_jobs(response, trigger=trigger, location=request.location)
    return response.model_copy(update={"email_notice": notice})
