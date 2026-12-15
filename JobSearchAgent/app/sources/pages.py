"""Read a job / careers page found by Google and pull out the job openings on it.

In order of reliability:
  1. Workday, SmartRecruiters and Workable links: their public job APIs (Workday pages are
     built in the browser, so the page itself has no job data).
  2. Any other page: schema.org JobPosting data (JSON-LD). Career sites embed it
     so Google can list their jobs, so it carries title, location, date and the
     full description.
  3. A careers *list* page without that data: follow the links on it whose text
     looks like a matching role (same site, a few at most) and read those.
Returns [] when nothing could be read; the caller then falls back to the Google result.
"""
from __future__ import annotations

import asyncio
import json
import re
from urllib.parse import urljoin, urlsplit

import httpx

from app.models import JobListing
from app.sources.base import format_salary, html_to_text, iso_date, looks_remote, make_job

SOURCE = "google_careers"
MAX_PAGE_BYTES = 2_000_000
MAX_FOLLOWED_LINKS = 4
PAGE_TIMEOUT = 12.0
_HTML = {"Accept": "text/html,application/xhtml+xml"}
_COUNTRIES = {"in": "India", "ind": "India", "us": "United States", "usa": "United States", "gb": "United Kingdom",
              "uk": "United Kingdom", "sg": "Singapore", "ae": "United Arab Emirates", "de": "Germany", "ca": "Canada"}

_LD_JSON = re.compile(r"<script[^>]*type=[\"']application/ld\+json[\"'][^>]*>(.*?)</script>", re.I | re.S)
_ANCHOR = re.compile(r"<a\s[^>]*?href=[\"']([^\"'#]+)[\"'][^>]*>(.*?)</a>", re.I | re.S)
_WORKDAY = re.compile(r"^https?://(?P<host>(?P<tenant>[\w-]+)\.wd\d+\.myworkdayjobs\.com)"
                      r"/(?:[a-z]{2}-[A-Z]{2}/)?(?P<site>[\w-]+)/job/(?P<path>.+?)/?$")
_WORKABLE = re.compile(r"^https?://apply\.workable\.com/(?P<account>[\w-]+)/j/(?P<code>\w+)")
_SMARTRECRUITERS = re.compile(r"^https?://(?:jobs|careers)\.smartrecruiters\.com/(?P<company>[\w-]+)/(?P<id>\d+)")


def _country(value) -> str:
    name = value.get("name", "") if isinstance(value, dict) else str(value or "")
    return _COUNTRIES.get(name.strip().lower(), name.strip())


def tidy_place(text: str) -> str:
    """'Chennai, , India' -> 'Chennai, India'."""
    return ", ".join(p.strip() for p in (text or "").split(",") if p.strip())


def _as_list(value) -> list:
    return value if isinstance(value, list) else [value] if value else []


# --------------------------------------------------------------------------- #
# schema.org JobPosting
# --------------------------------------------------------------------------- #
def _postings(data) -> list[dict]:
    """Every JobPosting node in a JSON-LD blob (top level, lists or @graph)."""
    found: list[dict] = []
    for node in _as_list(data):
        if not isinstance(node, dict):
            continue
        types = _as_list(node.get("@type"))
        if "JobPosting" in types:
            found.append(node)
        found.extend(_postings(node.get("@graph")))
        if "ItemList" in types:
            found.extend(_postings([i.get("item", i) for i in _as_list(node.get("itemListElement"))
                                    if isinstance(i, dict)]))
    return found


def json_ld_postings(page_html: str) -> list[dict]:
    found: list[dict] = []
    for block in _LD_JSON.findall(page_html):
        text = re.sub(r"^\s*(<!\[CDATA\[|<!--)|(\]\]>|-->)\s*$", "", block.strip())
        try:
            found.extend(_postings(json.loads(text, strict=False)))
        except ValueError:
            continue
    return found


def _place(loc) -> str:
    if isinstance(loc, str):
        return loc
    if not isinstance(loc, dict):
        return ""
    addr = loc.get("address") or loc
    if isinstance(addr, str):
        return addr
    parts = [addr.get("addressLocality"), addr.get("addressRegion"), _country(addr.get("addressCountry"))]
    return ", ".join(dict.fromkeys(p.strip() for p in parts if isinstance(p, str) and p.strip()))


def _salary(base) -> str:
    if not isinstance(base, dict):
        return ""
    value = base.get("value")
    if isinstance(value, dict):
        lo, hi = value.get("minValue") or value.get("value"), value.get("maxValue")
        unit = (value.get("unitText") or "").lower()
    else:
        lo, hi, unit = value, None, ""
    try:
        return format_salary(float(lo) if lo else None, float(hi) if hi else None, base.get("currency"), unit)
    except (TypeError, ValueError):
        return ""


def job_from_posting(p: dict, page_url: str) -> JobListing | None:
    title = html_to_text(str(p.get("title") or p.get("name") or ""))
    if not title:
        return None
    org = p.get("hiringOrganization")
    company = org.get("name", "") if isinstance(org, dict) else str(org or "")
    places = [x for x in map(_place, _as_list(p.get("jobLocation"))) if x]
    remote = "TELECOMMUTE" in str(p.get("jobLocationType") or "").upper()
    if remote:
        where = ", ".join(_country(c) for c in _as_list(p.get("applicantLocationRequirements")) if _country(c))
        location = f"Remote ({where})" if where else "Remote"
    else:
        location = " / ".join(dict.fromkeys(places))
    url = p.get("url") if isinstance(p.get("url"), str) and p["url"].startswith("http") else page_url
    types = ", ".join(str(t).replace("_", " ").title() for t in _as_list(p.get("employmentType")))
    return make_job(
        SOURCE, url[:200],
        title=title,
        company=html_to_text(company),
        location=location,
        remote=remote or looks_remote(location),
        url=url,
        posted_at=iso_date(p.get("datePosted")),
        salary=_salary(p.get("baseSalary")),
        employment_type=types,
        tags=[urlsplit(url).hostname or ""],
        description=html_to_text(str(p.get("description") or "")),
    )


# --------------------------------------------------------------------------- #
# Workday / SmartRecruiters public APIs
# --------------------------------------------------------------------------- #
async def _workday(m: re.Match, url: str, client: httpx.AsyncClient) -> list[JobListing]:
    api = f"https://{m['host']}/wday/cxs/{m['tenant']}/{m['site']}/job/{m['path']}"
    response = await client.get(api, timeout=PAGE_TIMEOUT)
    response.raise_for_status()
    data = response.json()
    info = data.get("jobPostingInfo") or {}
    if not info.get("title"):
        return []
    country = (info.get("country") or {}).get("descriptor", "")
    places = [info.get("location") or "", *(info.get("additionalLocations") or [])]
    location = " / ".join(dict.fromkeys(p for p in places if p))
    if country and country.lower() not in location.lower():
        location = f"{location}, {country}" if location else country
    remote = "remote" in (info.get("remoteType") or "").lower() or looks_remote(location)
    return [make_job(
        SOURCE, url[:200],
        title=info["title"],
        company=(data.get("hiringOrganization") or {}).get("name", ""),
        location=location,
        remote=remote,
        url=info.get("externalUrl") or url,
        posted_at=iso_date(info.get("startDate") or info.get("postedOn")),
        employment_type=info.get("timeType") or "",
        tags=[m["host"]],
        description=html_to_text(info.get("jobDescription")),
    )]


async def _smartrecruiters(m: re.Match, url: str, client: httpx.AsyncClient) -> list[JobListing]:
    response = await client.get(f"https://api.smartrecruiters.com/v1/companies/{m['company']}/postings/{m['id']}",
                                timeout=PAGE_TIMEOUT)
    response.raise_for_status()
    d = response.json()
    loc = d.get("location") or {}
    location = tidy_place(loc.get("fullLocation") or ", ".join(
        p for p in (loc.get("city"), loc.get("region"), _country(loc.get("country"))) if p))
    remote = bool(loc.get("remote"))
    sections = (d.get("jobAd") or {}).get("sections") or {}
    description = "\n".join(html_to_text(s.get("text")) for k, s in sections.items()
                            if k != "companyDescription" and isinstance(s, dict))
    return [make_job(
        SOURCE, url[:200],
        title=d.get("name"),
        company=(d.get("company") or {}).get("name", ""),
        location=f"Remote ({location})" if remote and location else location,
        remote=remote,
        url=d.get("postingUrl") or url,
        posted_at=iso_date(d.get("releasedDate")),
        employment_type=(d.get("typeOfEmployment") or {}).get("label", ""),
        tags=["smartrecruiters.com"],
        description=description,
    )]


async def _workable(m: re.Match, url: str, client: httpx.AsyncClient) -> list[JobListing]:
    response = await client.get(f"https://apply.workable.com/api/v2/accounts/{m['account']}/jobs/{m['code']}",
                                timeout=PAGE_TIMEOUT)
    response.raise_for_status()
    d = response.json()
    places = [", ".join(p for p in (loc.get("city"), loc.get("region"), loc.get("country")) if p)
              for loc in d.get("locations") or [d.get("location") or {}] if not loc.get("hidden")]
    location = " / ".join(dict.fromkeys(p for p in places if p))
    remote = bool(d.get("remote")) or d.get("workplace") == "remote"
    return [make_job(
        SOURCE, url[:200],
        title=d.get("title"),
        company="",  # filled in from the Google result / URL by the caller
        location=f"Remote ({location})" if remote and location else location or ("Remote" if remote else ""),
        remote=remote,
        url=url,
        posted_at=iso_date(d.get("published")),
        tags=["workable.com"],
        description="\n".join(html_to_text(d.get(k)) for k in ("description", "requirements") if d.get(k)),
    )]


# --------------------------------------------------------------------------- #
# Any page
# --------------------------------------------------------------------------- #
async def _get_html(url: str, client: httpx.AsyncClient) -> str:
    async with client.stream("GET", url, headers=_HTML, timeout=PAGE_TIMEOUT) as response:
        response.raise_for_status()
        if "html" not in response.headers.get("content-type", "html"):
            return ""
        chunks, size = [], 0
        async for chunk in response.aiter_bytes():
            chunks.append(chunk)
            size += len(chunk)
            if size > MAX_PAGE_BYTES:
                break
        return b"".join(chunks).decode(response.encoding or "utf-8", errors="replace")


def _site(host: str) -> str:
    return ".".join(host.split(".")[-2:])


def role_links(page_html: str, base_url: str, matcher) -> list[str]:
    """Links on a careers list page whose text names a matching role (same site only)."""
    site = _site(urlsplit(base_url).hostname or "")
    links: dict[str, None] = {}
    for href, inner in _ANCHOR.findall(page_html):
        text = html_to_text(inner)
        if not text or len(text) > 120 or not matcher.matches(text):
            continue
        link = urljoin(base_url, href.strip())
        if link.startswith("http") and _site(urlsplit(link).hostname or "") == site and link != base_url:
            links[link] = None
    return list(links)[:MAX_FOLLOWED_LINKS]


async def _from_html(url: str, client: httpx.AsyncClient, matcher, follow: bool) -> list[JobListing]:
    page = await _get_html(url, client)
    jobs = [j for j in (job_from_posting(p, url) for p in json_ld_postings(page)) if j]
    if jobs or not follow:
        return [j for j in jobs if matcher.matches(j.title)]
    results = await asyncio.gather(*(read_page(link, client, matcher, follow=False)
                                     for link in role_links(page, url, matcher)), return_exceptions=True)
    return [j for r in results if not isinstance(r, BaseException) for j in r]


async def read_page(url: str, client: httpx.AsyncClient, matcher, follow: bool = True) -> list[JobListing]:
    """Job openings on this page (matching the search). Raises on network / HTTP errors."""
    if m := _WORKDAY.match(url):
        return await _workday(m, url, client)
    if m := _SMARTRECRUITERS.match(url):
        return await _smartrecruiters(m, url, client)
    if m := _WORKABLE.match(url):
        return await _workable(m, url, client)
    return await _from_html(url, client, matcher, follow)
