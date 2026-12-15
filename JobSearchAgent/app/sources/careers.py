"""Google web search (via SerpAPI) for job posts on company career pages.

Google Jobs (paid.fetch_serpapi) only shows what Google has indexed as a job
listing. This source runs an ordinary Google search restricted to career
sites (company /careers and /jobs pages, Greenhouse, Lever, Ashby, Workday,
SmartRecruiters, Workable…) and skips job portals.

  * Greenhouse / Lever / Ashby hits: the company's whole board is fetched with
    the ATS adapters, so jobs come with full descriptions and dates (and this
    discovers companies that aren't in the configured board list).
  * Any other result is opened and read (pages.read_page): Workday /
    SmartRecruiters job APIs, schema.org JobPosting data on the page, or the
    matching role links on a careers list page. Only if a page can't be read
    does the Google result itself become the job (title + snippet).

Shares the SerpAPI key and free quota with Google Jobs, so it makes at most
2 calls per search: the top query in the target city, and remote in India.
"""
from __future__ import annotations

import asyncio
import re
from datetime import datetime
from urllib.parse import urlsplit

import httpx

from app.models import ATSBoardConfig, JobListing
from app.sources.ats import _PROVIDERS as ATS_PROVIDERS
from app.services.filtering import _INDIA_RE as INDIA_PLACES
from app.sources.base import SearchContext, SourceSkipped, get_json, iso_date, looks_remote, make_job
from app.sources.pages import read_page
from app.sources.paid import _sync_serpapi_quota

SOURCE = "google_careers"
QUOTA_KEY = "serpapi"  # same SerpAPI account as Google Jobs
MAX_CALLS = 2
MAX_BOARDS = 8
MAX_PAGES = 16
READ_BUDGET = 25.0  # seconds for reading pages and boards (the whole source is cut off at 45)
MAX_JOBS_PER_BOARD = 10  # a discovered board adds its best few roles, not its whole list
# Recruiters / aggregators that post everyone's jobs on their own ATS board.
_AGGREGATOR_BOARDS = {"jobgether", "turing", "crossover", "toptal", "andela", "braintrust", "mercor"}

_CAREER_SITES = (
    "inurl:careers", "inurl:jobs", "site:greenhouse.io", "site:lever.co", "site:ashbyhq.com",
    "site:myworkdayjobs.com", "site:smartrecruiters.com", "site:workable.com",
)
# Job portals / aggregators: already covered by other sources, or not a company page.
_PORTALS = (
    "linkedin.com", "naukri.com", "indeed.com", "ambitionbox.com", "jobleads.com", "glassdoor.co.in",
    "glassdoor.com", "foundit.in", "monster.com", "shine.com", "instahyre.com", "timesjobs.com", "simplyhired.com",
    "ziprecruiter.com", "apna.co", "cutshort.io", "wellfound.com", "hirist.tech", "iimjobs.com",
)
_EXCLUDE = " ".join(f"-site:{d}" for d in _PORTALS[:6])  # keep the query short; the rest are dropped below

# boards.greenhouse.io/<slug>/jobs/<id>, job-boards.greenhouse.io/<slug>/..., jobs.lever.co/<slug>/...,
# jobs.ashbyhq.com/<slug>/...
_ATS_URL = re.compile(
    r"^https?://(?:(?:job-)?boards(?:\.eu)?\.greenhouse\.io/(?P<gh>[\w-]+)"
    r"|jobs(?:\.eu)?\.lever\.co/(?P<lv>[\w.-]+)"
    r"|jobs\.ashbyhq\.com/(?P<ab>[\w.%-]+))",
    re.IGNORECASE,
)
_TITLE_SPLIT = re.compile(r"\s+(?:[-–—|:·•@]|at)\s+")
_TITLE_FILLER = re.compile(r"^(job details?|job application for|careers?|jobs?|apply|opening)\b[\s:-]*", re.I)
_ATS_HOSTS = ("greenhouse.io", "lever.co", "ashbyhq.com", "myworkdayjobs.com", "smartrecruiters.com", "workable.com")
_HOST_NOISE = {"www", "careers", "career", "jobs", "job", "apply", "hire", "join", "work", "en", "in"}


def _query(query: str, city: str, remote: bool) -> str:
    # No quotes around the role: an exact-phrase match plus the site filters left Google with ~1 result.
    # The title matcher drops unrelated roles afterwards.
    where = "remote India" if remote else city
    return f"{query} {where} ({' OR '.join(_CAREER_SITES)}) {_EXCLUDE}"


def _is_portal(host: str) -> bool:
    return any(host == d or host.endswith("." + d) for d in _PORTALS)


def _ats_board(url: str) -> ATSBoardConfig | None:
    m = _ATS_URL.match(url)
    if not m:
        return None
    if slug := m.group("gh"):
        return None if slug.lower() in {"embed", "v1"} else ATSBoardConfig(provider="greenhouse", slug=slug)
    if slug := m.group("lv"):
        return ATSBoardConfig(provider="lever", slug=slug)
    return ATSBoardConfig(provider="ashby", slug=m.group("ab"))


def _company_from_url(url: str) -> str:
    parts = urlsplit(url)
    host = parts.hostname or ""
    path = [p for p in parts.path.split("/") if p]
    if host.endswith("myworkdayjobs.com"):        # acme.wd3.myworkdayjobs.com
        name = host.split(".")[0]
    elif host.endswith(("smartrecruiters.com", "workable.com")) and path:
        name = path[0]                            # jobs.smartrecruiters.com/Acme/..., apply.workable.com/acme/
    else:
        labels = [x for x in host.split(".") if x not in _HOST_NOISE]
        name = labels[-2] if len(labels) >= 2 else (labels[0] if labels else host)
    name = re.sub(r"[-_]+", " ", name).strip()
    return name.title() if name.islower() else name  # keep "NielsenIQ", fix "relx"


def _company_segment(segment: str) -> str:
    """'Careers at Acme' / 'RELX Jobs' -> the company; '' for places, domains and site names."""
    seg = re.sub(r"^(careers?|jobs?)\s+(at|@)\s+|\s+(careers?|jobs?)$", "", segment, flags=re.I).strip()
    if not seg or "." in seg or re.fullmatch(r"(careers?|jobs?)", seg, re.I):
        return ""
    if looks_remote(seg) or INDIA_PLACES.search(seg):
        return ""
    return seg


def _title_and_company(page_title: str, matcher) -> tuple[str, str] | None:
    """Pick the segment of e.g. 'Data Engineer - Chennai | Careers at Acme' that is the role."""
    segments = [_TITLE_FILLER.sub("", s).strip() for s in _TITLE_SPLIT.split(page_title)]
    segments = [s for s in segments if s]
    for i, seg in enumerate(segments):
        if matcher.matches(seg):
            companies = [c for c in map(_company_segment, segments[i + 1:]) if c]
            return seg, companies[-1] if companies else ""
    return None


def _result_date(value: str | None) -> str:
    if not value:
        return ""
    for fmt in ("%b %d, %Y", "%d %b %Y", "%B %d, %Y"):
        try:
            return iso_date(datetime.strptime(value.strip(), fmt).date().isoformat())
        except ValueError:
            pass
    parsed = iso_date(value)
    return parsed if parsed[:2] in ("19", "20") else ""


def _location(text: str, city: str, remote_search: bool) -> tuple[str, bool]:
    lowered = text.lower()
    if city and city.lower() in lowered:
        return f"{city}, India", looks_remote(text)
    if looks_remote(text):
        return ("Remote (India)" if "india" in lowered else "Remote"), True
    return ("Remote" if remote_search else "Not specified"), remote_search


def _job_from_result(r: dict, ctx: SearchContext, remote_search: bool) -> JobListing | None:
    url = r.get("link") or ""
    parsed = _title_and_company(r.get("title") or "", ctx.matcher)
    if not url or not parsed:
        return None
    title, company = parsed
    snippet = r.get("snippet") or ""
    path = re.sub(r"[-_/+%]+", " ", urlsplit(url).path)  # Workday paths often carry the office: "IND---Chennai-..."
    location, remote = _location(f"{title} {snippet} {path}", ctx.city, remote_search)
    host = (urlsplit(url).hostname or "").lower()
    site_name = r.get("source") or ""
    on_ats = host.endswith(_ATS_HOSTS)
    if on_ats or "." in site_name:  # Google's site name there is "Lever" / "myworkdayjobs.com"
        site_name = ""
    return make_job(
        SOURCE, url[:200],
        title=title,
        company=(company or _company_from_url(url)) if on_ats else (site_name or company or _company_from_url(url)),
        location=location,
        remote=remote,
        url=url,
        posted_at=_result_date(r.get("date")),
        tags=[urlsplit(url).hostname or ""],
        description=snippet,
    )


def _board_priority(job: JobListing, city: str, hit_urls: set[str]) -> int:
    """The posting Google found first, then local, India and remote roles."""
    loc = job.location.lower()
    if job.url.rstrip("/") in hit_urls:
        return 0
    return 1 if city and city in loc else 2 if "india" in loc else 3 if job.remote else 4


async def _expand_boards(boards: dict[str, ATSBoardConfig], ctx: SearchContext, client: httpx.AsyncClient,
                         hit_urls: set[str]) -> tuple[list[JobListing], set[str]]:
    """Fetch each discovered ATS board; returns its best matching jobs and the boards that loaded."""
    async def one(board: ATSBoardConfig) -> list[JobListing]:
        return await ATS_PROVIDERS[board.provider](board, client)

    picked = list(boards.items())[:MAX_BOARDS]
    results = await asyncio.gather(*(one(b) for _, b in picked), return_exceptions=True)
    jobs: list[JobListing] = []
    loaded: set[str] = set()
    for (key, _), result in zip(picked, results):
        if isinstance(result, BaseException):
            continue
        loaded.add(key)
        matching = sorted((j for j in result if ctx.matcher.matches(j.title) or j.url.rstrip("/") in hit_urls),
                          key=lambda j: _board_priority(j, ctx.city.lower(), hit_urls))
        jobs.extend(matching[:MAX_JOBS_PER_BOARD])
    return jobs, loaded


def _tidy_company(job: JobListing, google_job: JobListing | None) -> JobListing:
    """Drop Workday entity codes ("0659 PayPal India…"); fill a missing name from the Google result / URL."""
    company = re.sub(r"^\d+\s+", "", job.company).strip()
    if not company or company == "Unknown company":
        company = google_job.company if google_job else _company_from_url(job.url)
    return job if company == job.company else job.model_copy(update={"company": company})


async def _nothing():
    return [], set()


def _result(task: asyncio.Future):
    """A finished task's result; None if it failed or ran out of time (and cancel it)."""
    if not task.done():
        task.cancel()
        return None
    return None if task.cancelled() or task.exception() else task.result()


async def fetch_google_careers(ctx: SearchContext, client: httpx.AsyncClient) -> tuple[list[JobListing], str]:
    if not ctx.keys.serpapi_key:
        raise SourceSkipped("Set SERPAPI_KEY to enable")
    if not ctx.queries:
        return [], ""
    top = ctx.queries[0]
    plan = [(top, True)] if ctx.remote_only or not ctx.city else [(top, False), (top, True)]
    plan = plan[:MAX_CALLS]
    if ctx.quota is not None:
        await _sync_serpapi_quota(ctx, client)
        allowed = ctx.quota.allow(QUOTA_KEY, len(plan))
        if allowed == 0:
            raise SourceSkipped(ctx.quota.skip_message(QUOTA_KEY))
        plan = plan[:allowed]

    known = {f"{b.provider}:{b.slug.lower()}" for b in ctx.ats_boards if b.enabled}  # already searched
    boards: dict[str, ATSBoardConfig] = {}
    board_hits: dict[str, list[JobListing]] = {}  # fallback if the board can't be loaded
    pages: dict[str, JobListing | None] = {}  # url -> the Google-result job to fall back on
    hit_urls: set[str] = set()

    for query, remote in plan:
        data = await get_json(client, "https://serpapi.com/search.json", params={
            "engine": "google", "q": _query(query, ctx.city, remote),
            "gl": "in", "hl": "en", "tbs": "qdr:m",  # past month
            "api_key": ctx.keys.serpapi_key,
        })
        if ctx.quota is not None:
            ctx.quota.update(QUOTA_KEY, used=1)
        if error := data.get("error"):
            if "hasn't returned any results" in error:
                continue
            raise RuntimeError(f"SerpAPI: {error}")
        for r in data.get("organic_results", []):
            url = r.get("link") or ""
            host = (urlsplit(url).hostname or "").lower()
            if not url or _is_portal(host) or url in pages:
                continue
            job = _job_from_result(r, ctx, remote)
            if job and (board := _ats_board(url)):  # load a board only when Google found a matching role on it
                key = f"{board.provider}:{board.slug.lower()}"
                if key in known or board.slug.lower() in _AGGREGATOR_BOARDS:
                    continue
                boards.setdefault(key, board)
                hit_urls.add(url.rstrip("/"))
                board_hits.setdefault(key, []).append(job)
            elif not _ats_board(url) and len(pages) < MAX_PAGES:
                pages[url] = job  # read it even if the title didn't match: it may be a careers list page

    board_task = asyncio.ensure_future(_expand_boards(boards, ctx, client, hit_urls) if boards else _nothing())
    page_tasks = {url: asyncio.ensure_future(read_page(url, client, ctx.matcher)) for url in pages}
    await asyncio.wait([board_task, *page_tasks.values()], timeout=READ_BUDGET)

    board_jobs, loaded = _result(board_task) or ([], set())
    for key, hits in board_hits.items():
        if key not in loaded:
            board_jobs.extend(hits)
    read_ok = 0
    page_jobs: list[JobListing] = []
    for url, task in page_tasks.items():
        found = [_tidy_company(j, pages[url]) for j in _result(task) or [] if ctx.matcher.matches(j.title)]
        read_ok += bool(found)
        page_jobs.extend(found or ([pages[url]] if pages[url] else []))
    jobs = list({j.url: j for j in [*board_jobs, *page_jobs]}.values())

    city = ctx.city.lower()

    def priority(job: JobListing) -> int:  # boards list worldwide roles: keep local / India first
        loc = job.location.lower()
        return 0 if city and city in loc else 1 if "india" in loc else 2 if job.remote else 3

    jobs.sort(key=priority)
    message = f"read {read_ok}/{len(pages)} career pages, {len(loaded)} company boards"
    return jobs[: ctx.per_source_limit], message
