"""Company career boards: Greenhouse, Lever, Ashby, Workday and SmartRecruiters (public, no key).

Greenhouse / Lever / Ashby return a company's whole board in one call. Workday and
SmartRecruiters are searched for the role instead (their boards can hold thousands
of jobs), and the best few matches are opened for the full description.
Also turns a careers-page link into a board config (board_from_url / discover_board)."""
from __future__ import annotations

import asyncio
import re
from urllib.parse import urlsplit

import httpx

from app.models import ATSBoardConfig, JobListing
from app.sources.base import (
    SearchContext,
    SourceSkipped,
    format_salary,
    get_json,
    html_to_text,
    iso_date,
    looks_remote,
    make_job,
)
from app.sources.pages import PAGE_TIMEOUT, read_page, tidy_place

BOARD_CACHE_TTL = 3600
MAX_CONCURRENT_BOARDS = 6
DETAILS_PER_BOARD = 8      # Workday / SmartRecruiters: matching jobs opened for the full description


def _company(board: ATSBoardConfig) -> str:
    return board.label or board.slug.replace("-", " ").title()


async def _greenhouse(board: ATSBoardConfig, client: httpx.AsyncClient, ctx: SearchContext | None = None) -> list[JobListing]:
    data = await get_json(client, f"https://boards-api.greenhouse.io/v1/boards/{board.slug}/jobs",
                          params={"content": "true"}, cache_ttl=BOARD_CACHE_TTL)
    jobs = []
    for j in data.get("jobs", []):
        location = (j.get("location") or {}).get("name", "")
        jobs.append(make_job(
            "greenhouse", f"{board.slug}:{j['id']}",
            title=j.get("title"),
            company=j.get("company_name") or _company(board),
            location=location,
            remote=looks_remote(location),
            url=j.get("absolute_url", ""),
            posted_at=iso_date(j.get("first_published") or j.get("updated_at")),
            tags=[d.get("name") for d in j.get("departments") or []],
            description=html_to_text(j.get("content")),
        ))
    return jobs


async def _lever(board: ATSBoardConfig, client: httpx.AsyncClient, ctx: SearchContext | None = None) -> list[JobListing]:
    data = await get_json(client, f"https://api.lever.co/v0/postings/{board.slug}",
                          params={"mode": "json"}, cache_ttl=BOARD_CACHE_TTL)
    jobs = []
    for j in data if isinstance(data, list) else []:
        cats = j.get("categories") or {}
        locations = cats.get("allLocations") or [cats.get("location") or ""]
        location = " / ".join(loc for loc in locations if loc)
        salary = j.get("salaryRange") or {}
        jobs.append(make_job(
            "lever", f"{board.slug}:{j['id']}",
            title=j.get("text"),
            company=_company(board),
            location=location,
            remote=j.get("workplaceType") == "remote" or looks_remote(location),
            url=j.get("hostedUrl", ""),
            posted_at=iso_date(j.get("createdAt")),
            salary=format_salary(salary.get("min"), salary.get("max"), salary.get("currency"), salary.get("interval")),
            employment_type=cats.get("commitment") or "",
            tags=[cats.get("team"), cats.get("department"), j.get("workplaceType")],
            description=(j.get("descriptionPlain") or "") + "\n" + (j.get("additionalPlain") or ""),
        ))
    return jobs


async def _ashby(board: ATSBoardConfig, client: httpx.AsyncClient, ctx: SearchContext | None = None) -> list[JobListing]:
    data = await get_json(client, f"https://api.ashbyhq.com/posting-api/job-board/{board.slug}",
                          params={"includeCompensation": "true"}, cache_ttl=BOARD_CACHE_TTL)
    jobs = []
    for j in data.get("jobs", []):
        if j.get("isListed") is False:
            continue
        locations = [j.get("location") or ""] + [s.get("location", "") for s in j.get("secondaryLocations") or []]
        location = " / ".join(dict.fromkeys(loc for loc in locations if loc))
        workplace = (j.get("workplaceType") or "").lower()
        remote = workplace == "remote" if workplace else bool(j.get("isRemote"))
        comp = j.get("compensation") or {}
        jobs.append(make_job(
            "ashby", f"{board.slug}:{j['id']}",
            title=j.get("title"),
            company=_company(board),
            location=location,
            remote=remote or looks_remote(location),
            url=j.get("jobUrl", ""),
            posted_at=iso_date(j.get("publishedAt")),
            salary=comp.get("scrapeableCompensationSalarySummary") or "",
            employment_type=j.get("employmentType") or "",
            tags=[j.get("department"), j.get("team"), j.get("workplaceType")],
            description=j.get("descriptionPlain") or html_to_text(j.get("descriptionHtml")),
        ))
    return jobs


# --------------------------------------------------------------------------- #
# Searched boards: Workday, SmartRecruiters
# --------------------------------------------------------------------------- #
def _place_priority(location: str, city: str) -> int:
    loc = location.lower()
    if city and city.lower() in loc:
        return 0
    if "india" in loc or "remote" in loc:
        return 1
    return 2 if re.search(r"\d+ locations", loc) else 3  # "2 Locations" may include the city


def _search_terms(ctx: SearchContext) -> list[str]:
    queries = ctx.queries[:2] or [""]
    if ctx.remote_only or not ctx.city:
        return [f"{queries[0]} remote".strip(), f"{queries[0]} India".strip()]
    return [f"{q} {ctx.city}".strip() for q in queries] + [f"{queries[0]} India".strip()]


async def _details(urls: list[str], fallback: dict[str, JobListing], client: httpx.AsyncClient, ctx: SearchContext,
                   source: str) -> list[JobListing]:
    """Open each job for its full description; keep the list entry if that fails."""
    results = await asyncio.gather(*(read_page(u, client, ctx.matcher, follow=False) for u in urls),
                                   return_exceptions=True)
    jobs = []
    for url, result in zip(urls, results):
        read = result[0] if not isinstance(result, BaseException) and result else None
        if read:
            company = re.sub(r"^\d+\s+", "", read.company)  # Workday entity codes: "0659 PayPal India…"
            if not company or company == "Unknown company":
                company = fallback[url].company
            read = read.model_copy(update={"source": source, "id": f"{source}:{url[:200]}", "company": company})
        jobs.append(read or fallback[url])
    return jobs


def _workday_parts(slug: str) -> tuple[str, str, str]:
    """"paypal.wd1/jobs" -> (host, tenant, site)."""
    host_part, _, site = slug.partition("/")
    tenant = host_part.split(".")[0]
    return f"{host_part}.myworkdayjobs.com", tenant, site


async def _workday(board: ATSBoardConfig, client: httpx.AsyncClient, ctx: SearchContext) -> list[JobListing]:
    host, tenant, site = _workday_parts(board.slug)
    api = f"https://{host}/wday/cxs/{tenant}/{site}/jobs"
    found: dict[str, JobListing] = {}
    for term in _search_terms(ctx):
        response = await client.post(api, json={"appliedFacets": {}, "limit": 20, "offset": 0, "searchText": term})
        response.raise_for_status()
        for p in response.json().get("jobPostings") or []:
            path, title = p.get("externalPath") or "", p.get("title") or ""
            url = f"https://{host}/en-US/{site}{path}"
            if not path or url in found or not ctx.matcher.matches(title):
                continue
            found[url] = make_job(
                "workday", url[:200], title=title, company=_company(board), location=p.get("locationsText") or "",
                url=url, posted_at=iso_date(p.get("postedOn")), tags=[_company(board)],
            )
    best = sorted(found, key=lambda u: _place_priority(found[u].location, ctx.city))[:DETAILS_PER_BOARD]
    return await _details(best, found, client, ctx, "workday")


async def _smartrecruiters(board: ATSBoardConfig, client: httpx.AsyncClient, ctx: SearchContext) -> list[JobListing]:
    api = f"https://api.smartrecruiters.com/v1/companies/{board.slug}/postings"
    found: dict[str, JobListing] = {}
    for query in ctx.queries[:2]:
        data = await get_json(client, api, params={"q": query, "limit": 100, "country": "in"}, cache_ttl=BOARD_CACHE_TTL)
        for p in data.get("content") or []:
            loc = p.get("location") or {}
            url = f"https://jobs.smartrecruiters.com/{board.slug}/{p.get('id')}"
            if url in found or not ctx.matcher.matches(p.get("name") or ""):
                continue
            location = tidy_place(loc.get("fullLocation") or ", ".join(x for x in (loc.get("city"), loc.get("country")) if x))
            found[url] = make_job(
                "smartrecruiters", url[:200], title=p.get("name"),
                company=(p.get("company") or {}).get("name") or _company(board),
                location=f"Remote ({location})" if loc.get("remote") else location, remote=bool(loc.get("remote")),
                url=url, posted_at=iso_date(p.get("releasedDate")),
                employment_type=(p.get("typeOfEmployment") or {}).get("label", ""),
            )
    best = sorted(found, key=lambda u: _place_priority(found[u].location, ctx.city))[:DETAILS_PER_BOARD]
    return await _details(best, found, client, ctx, "smartrecruiters")


_PROVIDERS = {"greenhouse": _greenhouse, "lever": _lever, "ashby": _ashby,
              "workday": _workday, "smartrecruiters": _smartrecruiters}


async def fetch_ats_boards(ctx: SearchContext, client: httpx.AsyncClient) -> tuple[list[JobListing], str]:
    boards = [b for b in ctx.ats_boards if b.enabled]
    if not boards:
        raise SourceSkipped("No ATS boards enabled")

    semaphore = asyncio.Semaphore(MAX_CONCURRENT_BOARDS)

    async def one(board: ATSBoardConfig) -> list[JobListing]:
        async with semaphore:
            return await _PROVIDERS[board.provider](board, client, ctx)

    results = await asyncio.gather(*(one(b) for b in boards), return_exceptions=True)

    jobs: list[JobListing] = []
    failures: list[str] = []
    for board, result in zip(boards, results):
        if isinstance(result, BaseException):
            reason = (f"HTTP {result.response.status_code}" if isinstance(result, httpx.HTTPStatusError)
                      else type(result).__name__)
            failures.append(f"{board.label or board.slug} ({reason})")
            continue
        jobs.extend(j for j in result if ctx.matcher.matches(j.title))

    if len(failures) == len(boards):
        raise RuntimeError(f"All {len(boards)} boards failed: {', '.join(failures)}")
    message = f"{len(boards) - len(failures)}/{len(boards)} boards ok"
    if failures:
        message += f"; failed: {', '.join(failures)}"
    # Boards return every opening worldwide; keep local/India/remote roles first
    # so the per-source cap never drops them in favour of e.g. US-only roles.
    city = ctx.city.lower()

    def priority(job: JobListing) -> int:
        loc = job.location.lower()
        if city and city in loc:
            return 0
        if "india" in loc:
            return 1
        return 2 if job.remote else 3

    jobs.sort(key=priority)
    return jobs[: ctx.per_source_limit], message


# --------------------------------------------------------------------------- #
# Adding a company: careers link -> board config
# --------------------------------------------------------------------------- #
_BOARD_URL = re.compile(
    r"https?://(?:"
    r"(?:job-)?boards(?:\.eu)?\.greenhouse\.io/(?:embed/job_board\?for=)?(?P<greenhouse>[\w-]+)"
    r"|jobs(?:\.eu)?\.lever\.co/(?P<lever>[\w.-]+)"
    r"|jobs\.ashbyhq\.com/(?P<ashby>[\w.%-]+)"
    r"|(?P<wd_host>[\w-]+\.wd\d+)\.myworkdayjobs\.com/(?:[a-z]{2}-[A-Z]{2}/)?(?P<wd_site>[\w-]+)"
    r"|(?:jobs|careers)\.smartrecruiters\.com/(?P<smartrecruiters>[\w-]+)"
    r")",
    re.IGNORECASE,
)
_NOT_SLUGS = {"embed", "v1", "wday", "api", "job", "jobs"}


def board_from_url(url: str) -> ATSBoardConfig | None:
    """Board config for a link on a supported careers system, else None."""
    m = _BOARD_URL.search(url.strip())
    if not m:
        return None
    if m["wd_host"]:
        if m["wd_site"].lower() == "wday":  # an API link, not a site (PayPal's site really is "jobs")
            return None
        return ATSBoardConfig(provider="workday", slug=f"{m['wd_host'].lower()}/{m['wd_site']}")
    for provider in ("greenhouse", "lever", "ashby", "smartrecruiters"):
        if (slug := m[provider]) and slug.lower() not in _NOT_SLUGS:
            return ATSBoardConfig(provider=provider, slug=slug)
    return None


async def discover_board(url: str, client: httpx.AsyncClient) -> ATSBoardConfig | None:
    """The board behind a careers link: the link itself, or a board link inside the company's careers page."""
    if board := board_from_url(url):
        return board
    if urlsplit(url).scheme not in ("http", "https"):
        return None
    response = await client.get(url, headers={"Accept": "text/html"}, timeout=PAGE_TIMEOUT)
    response.raise_for_status()
    found = [b for m in _BOARD_URL.finditer(response.text[:2_000_000]) if (b := board_from_url(m.group(0)))]
    return found[0] if found else None


async def count_board_jobs(board: ATSBoardConfig, client: httpx.AsyncClient) -> int:
    """How many jobs the board lists right now (raises if it can't be read)."""
    if board.provider == "workday":
        host, tenant, site = _workday_parts(board.slug)
        response = await client.post(f"https://{host}/wday/cxs/{tenant}/{site}/jobs",
                                     json={"appliedFacets": {}, "limit": 1, "offset": 0, "searchText": ""})
        response.raise_for_status()
        return int(response.json().get("total") or 0)
    if board.provider == "smartrecruiters":
        data = await get_json(client, f"https://api.smartrecruiters.com/v1/companies/{board.slug}/postings",
                              params={"limit": 1})
        return int(data.get("totalFound") or 0)
    return len(await _PROVIDERS[board.provider](board, client))
