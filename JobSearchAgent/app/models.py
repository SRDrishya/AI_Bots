from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Literal
from pydantic import BaseModel, Field, computed_field, field_validator

from app.services.skills import title_skills

_YEARS_REQUIRED = re.compile(
    r"(?<![\d.])(\d{1,2})\s*\+?(?:\s*(?:-|–|to)\s*\d{1,2})?\s*\+?\s*(?:years?|yrs?)\b",
    re.I,
)


def years_required(description: str) -> int | None:
    """Smallest plausible 'N years' requirement in the first part of the description."""
    found = [int(m.group(1)) for m in _YEARS_REQUIRED.finditer(description[:5000])]
    found = [y for y in found if 0 < y <= 20]
    return min(found) if found else None


class ResumeProfile(BaseModel):
    candidate_name: str = ""
    summary: str = ""
    target_roles: list[str] = Field(default_factory=list)
    skills: list[str] = Field(default_factory=list)
    years_of_experience: float | None = None
    seniority: str = ""
    preferred_locations: list[str] = Field(default_factory=list)
    search_queries: list[str] = Field(default_factory=list)
    raw_text_preview: str = ""
    analysis_engine: str = "local"
    # Rules from "Not interested": searches drop jobs whose title names only these
    # technologies, and jobs from these companies.
    avoid_skills: list[str] = Field(default_factory=list)
    avoid_companies: list[str] = Field(default_factory=list)


class AvoidUpdate(BaseModel):
    """Add / remove "Not interested" rules."""
    add_skills: list[str] = Field(default_factory=list)
    add_companies: list[str] = Field(default_factory=list)
    remove_skills: list[str] = Field(default_factory=list)
    remove_companies: list[str] = Field(default_factory=list)


class ResumeFileInfo(BaseModel):
    """The original resume file kept in data/resume/."""
    filename: str
    size: int
    sha256: str
    uploaded_at: str


class ResumeUploadResult(BaseModel):
    profile: ResumeProfile
    file: ResumeFileInfo | None = None
    reused: bool = False  # True = same file as before; saved profile kept, no AI analysis


BoardProvider = Literal["greenhouse", "lever", "ashby", "workday", "smartrecruiters"]


class ATSBoardConfig(BaseModel):
    """A company careers board to watch. slug is the board id on that system;
    for Workday it is "<tenant>.wd<N>/<site>", e.g. "paypal.wd1/jobs"."""
    provider: BoardProvider
    slug: str = Field(min_length=1, max_length=120)
    label: str = ""
    enabled: bool = True


class CompanyCheckRequest(BaseModel):
    url: str = Field(min_length=4, max_length=500)


class CompanyCheckResult(BaseModel):
    board: ATSBoardConfig
    job_count: int


class CompanyWatchResult(BaseModel):
    added: bool                       # False: the board was already on the list (job_count then 0)
    job_count: int
    companies: list[ATSBoardConfig]   # the whole watch list after the change


class ApiKeysInput(BaseModel):
    gemini_api_key: str = ""
    gemini_model: str = ""
    adzuna_app_id: str = ""
    adzuna_app_key: str = ""
    rapidapi_key: str = ""
    serpapi_key: str = ""


class JobLink(BaseModel):
    source: str
    url: str


class JobListing(BaseModel):
    id: str
    title: str
    company: str
    location: str = "Remote"
    remote: bool = False
    url: str
    source: str
    posted_at: str = ""
    salary: str = ""
    employment_type: str = ""
    tags: list[str] = Field(default_factory=list)
    description: str = ""
    # Set by the location filter: "local" (in the target city) or "remote" (remote, open to India).
    location_match: Literal["", "local", "remote"] = ""
    # Same job found on other sources (filled in by de-duplication).
    alt_links: list[JobLink] = Field(default_factory=list)


TrackingStatus = Literal["saved", "applied", "interviewing", "offer", "rejected", "dismissed"]


_LEGAL_WORD = re.compile(r"\b(private|pvt|ltd|limited|inc|llc|llp|corp|corporation|gmbh|plc)\b\.?", re.I)


def board_label(company: str) -> str:
    """Short company name for the watch list: "IND002 Thomson Reuters ... Private Limited"
    -> "Thomson Reuters ...", "RELX India (Pvt) Ltd RX div" -> "RELX India"."""
    name = re.sub(r"\([^)]*\)", " ", company)
    name = re.sub(r"^\s*[A-Za-z]{0,4}\d{3,}\s+", "", name)  # Workday entity code, e.g. "IND002", "5100" (not "3M")
    if (m := _LEGAL_WORD.search(name)) and name[:m.start()].strip():
        name = name[:m.start()]
    return re.sub(r"\s{2,}", " ", name).strip(" ,.-")[:120] or company.strip()[:120]


class ScoredJob(JobListing):
    match_score: int = Field(ge=0, le=100)
    matched_skills: list[str] = Field(default_factory=list)
    missing_skills: list[str] = Field(default_factory=list)
    match_reasoning: str = ""
    scoring_engine: str = "local"
    # Filled in from storage when results are returned:
    key: str = ""                          # stable identity across sources (company + title)
    is_new: bool = False                   # not seen in any earlier search
    first_seen: str = ""                   # ISO timestamp of first sighting
    tracking_status: TrackingStatus | Literal[""] = ""
    appearances: int = 0                   # combined view only: number of saved searches it appeared in

    @computed_field  # derived from the description, so older saved searches get it too
    @property
    def years_required(self) -> int | None:
        return years_required(self.description)

    @computed_field  # offered as "not my stack" choices when dismissing
    @property
    def title_skills(self) -> list[str]:
        return title_skills(self.title)

    @computed_field  # the company's careers board this job links to, for "Watch company"
    @property
    def company_board(self) -> ATSBoardConfig | None:
        from app.sources.ats import board_from_url  # sources import models: avoid a cycle
        for url in [self.url, *(link.url for link in self.alt_links)]:
            if url and (board := board_from_url(url)):
                return board.model_copy(update={"label": board_label(self.company)})
        return None


class StatusChange(BaseModel):
    status: TrackingStatus
    at: str


FOLLOW_UP_AFTER_APPLYING = 10   # days with no change before an application needs a nudge
FOLLOW_UP_AFTER_INTERVIEW = 7
_IST = timezone(timedelta(hours=5, minutes=30))


class FollowUp(BaseModel):
    """An application waiting long enough for a follow-up. The page words it from these."""
    reason: Literal["applied", "interviewing", "interviewed", "followed_up"]  # what `since` is
    since: str                             # ISO time of that event
    days: int                              # whole days since then


def _when(iso: str) -> datetime | None:
    """ISO time; one without a zone (the page's interview date) is India time."""
    if not iso:
        return None
    try:
        t = datetime.fromisoformat(iso)
    except ValueError:
        return None
    return t if t.tzinfo else t.replace(tzinfo=_IST)


class TrackedJob(BaseModel):
    key: str
    job: ScoredJob                         # snapshot when first tracked (kept even if the posting disappears)
    status: TrackingStatus
    notes: str = ""
    created_at: str
    updated_at: str
    history: list[StatusChange] = Field(default_factory=list)
    interview_at: str = ""                 # "YYYY-MM-DDTHH:MM", India time
    followed_up_at: str = ""               # last time you chased this application

    def follow_up_state(self, now: datetime | None = None) -> FollowUp | None:
        """Due when an application has had no change for FOLLOW_UP_AFTER_APPLYING days, or
        an interview (or the move to interviewing) was FOLLOW_UP_AFTER_INTERVIEW days ago.
        Following up restarts the wait; an interview still ahead is never due."""
        if self.status not in ("applied", "interviewing"):
            return None
        now = now or datetime.now(timezone.utc)
        began = next((c.at for c in reversed(self.history) if c.status == self.status), self.updated_at)
        events = {self.status: _when(began), "followed_up": _when(self.followed_up_at)}
        wait = FOLLOW_UP_AFTER_APPLYING
        if self.status == "interviewing":
            wait = FOLLOW_UP_AFTER_INTERVIEW
            interview = _when(self.interview_at)
            if interview and interview > now:
                return None
            events["interviewed"] = interview
        reason, since = max(((r, t) for r, t in events.items() if t), key=lambda e: e[1], default=(None, None))
        if since is None or (now - since).days < wait:
            return None
        return FollowUp(reason=reason, since=since.isoformat(timespec="minutes"), days=(now - since).days)

    @computed_field
    @property
    def follow_up(self) -> FollowUp | None:
        return self.follow_up_state()


class TrackJobRequest(BaseModel):
    job: ScoredJob
    status: TrackingStatus = "saved"
    notes: str = ""


class TrackUpdateRequest(BaseModel):
    status: TrackingStatus | None = None
    notes: str | None = None
    interview_at: str | None = None        # "YYYY-MM-DDTHH:MM" (India time); "" clears it
    followed_up: bool = False              # True: you followed up today

    @field_validator("interview_at")
    @classmethod
    def _interview_time(cls, v: str | None) -> str | None:
        if v:
            try:
                datetime.fromisoformat(v)
            except ValueError as exc:
                raise ValueError("interview_at must be a date and time like 2027-01-05T10:30") from exc
        return v


class SearchSummary(BaseModel):
    id: str
    created_at: str
    trigger: Literal["manual", "scheduled"] = "manual"
    location: str
    queries: list[str]
    total_fetched: int
    total_returned: int
    new_count: int
    top_score: int
    scoring_engine: str


class SourceStatus(BaseModel):
    source: str
    status: Literal["ok", "skipped", "error"]
    count: int = 0
    message: str = ""


class SearchRequest(BaseModel):
    profile: ResumeProfile
    location: str = "Chennai"
    remote_only: bool = False
    max_results: int = Field(default=50, ge=5, le=200)
    min_score: int = Field(default=60, ge=0, le=100)  # weaker matches are left out
    # Key-based sources (adzuna, jsearch, serpapi, google_careers) report "skipped" when no key is set.
    sources: list[str] = Field(
        default_factory=lambda: [
            "remotive",
            "arbeitnow",
            "himalayas",
            "jobicy",
            "ats_boards",
            "adzuna",
            "jsearch",
            "serpapi",
            "google_careers",
        ]
    )
    ats_boards: list[ATSBoardConfig] | None = None  # None = the starter list in config.py
    custom_query: str = ""
    api_keys: ApiKeysInput = Field(default_factory=ApiKeysInput)


class SearchOptions(BaseModel):
    """What the web UI sends: the saved profile and .env keys are used server-side."""
    location: str = "Chennai"
    remote_only: bool = False
    max_results: int = Field(default=50, ge=5, le=200)
    min_score: int = Field(default=60, ge=0, le=100)  # weaker matches are left out
    custom_query: str = ""
    sources: list[str] | None = None  # None = all default sources


class SearchResponse(BaseModel):
    total_fetched: int
    total_returned: int
    scoring_engine: str
    sources: list[SourceStatus]
    # Why fetched jobs were dropped, e.g. {"remote_restricted": 41, "other_city": 49}.
    excluded: dict[str, int] = Field(default_factory=dict)
    duplicates_merged: int = 0
    jobs: list[ScoredJob]
    search_id: str = ""                    # set once the search is saved
    new_count: int = 0
    email_notice: str = ""                 # result of the new-jobs email ("" = email not configured)


class StoredSearch(BaseModel):
    summary: SearchSummary
    response: SearchResponse


class CombinedSearch(BaseModel):
    """Several saved searches merged into one de-duplicated list."""
    days: int
    start: str                             # ISO, start of the first calendar day (IST)
    end: str                               # ISO, when it was combined
    searches: list[SearchSummary]          # the searches included, newest first
    total_listings: int                    # jobs across all included searches, before de-dup
    duplicates_removed: int
    response: SearchResponse               # merged jobs, best score first


class CompanyLink(BaseModel):
    label: str
    url: str


class CompanyInsight(BaseModel):
    """AI summary of an employer. `grounded` = based on live Google Search (with sources);
    otherwise it's the model's own knowledge and may be outdated."""
    company: str
    role: str
    grounded: bool
    known: bool = True                     # False = the AI doesn't know this company well
    overview: str = ""
    rating: float | None = None            # out of 5
    rating_source: str = ""                # e.g. "AmbitionBox", "Glassdoor"
    review_count: str = ""
    pros: list[str] = Field(default_factory=list)
    cons: list[str] = Field(default_factory=list)
    salary_range: str = ""                 # e.g. "INR 8-15 LPA"
    salary_note: str = ""
    questions_to_ask: list[str] = Field(default_factory=list)
    caveats: str = ""
    sources: list[CompanyLink] = Field(default_factory=list)
    generated_at: str = ""


class CompanyInsightsRequest(BaseModel):
    company: str = Field(min_length=1, max_length=200)
    role: str = Field(default="", max_length=200)
    location: str = "Chennai"
    regenerate: bool = False


class CompanyInsightsResponse(BaseModel):
    company: str
    links: list[CompanyLink]
    insight: CompanyInsight | None = None
    ai_error: str = ""                     # code (ai_unavailable / ai_not_configured): no AI insight, links still work


class EmailAccount(BaseModel):
    provider: Literal["google", "microsoft"]
    email: str = ""
    configured: bool
    connected: bool


class EmailAccountsResponse(BaseModel):
    accounts: list[EmailAccount]


class EmailJobLink(BaseModel):
    label: str
    url: str


class EmailJobOpportunity(BaseModel):
    id: str
    provider: Literal["google", "microsoft"]
    account: str
    portal: str
    subject: str
    sender: str
    received_at: str = ""
    preview: str = ""
    links: list[EmailJobLink] = Field(default_factory=list)
    message_url: str = ""
    first_seen_at: str = ""
    is_new: bool = False                   # found by the scan that produced this response


class EmailSearchError(BaseModel):
    provider: Literal["google", "microsoft"]
    account: str = ""
    message: str


class EmailJobsResponse(BaseModel):
    jobs: list[EmailJobOpportunity] = Field(default_factory=list)
    errors: list[EmailSearchError] = Field(default_factory=list)  # accounts that couldn't be searched
    new_count: int = 0
    last_scan_at: str = ""
    scanned_since: dict[str, str] = Field(default_factory=dict)   # provider -> start of the window searched


KitTone = Literal["professional", "warm", "concise"]


class ApplicationKit(BaseModel):
    """Gemini-written help for applying to one job."""
    job_key: str
    tone: KitTone
    cover_letter: str
    resume_tips: list[str] = Field(default_factory=list)     # edits to emphasise relevant experience
    keywords: list[str] = Field(default_factory=list)        # JD terms the candidate genuinely has (for ATS)
    talking_points: list[str] = Field(default_factory=list)  # interview prep, incl. how to address gaps
    created_at: str = ""


class ApplicationKitRequest(BaseModel):
    job: ScoredJob
    tone: KitTone = "professional"
    regenerate: bool = False


# --------------------------------------------------------------------------- tailored resume
class ResumeContact(BaseModel):
    name: str = ""
    headline: str = Field(default="", description="Short professional title under the name, e.g. 'Python Developer'")
    email: str = ""
    phone: str = ""
    location: str = Field(default="", description="City, State/Country only")
    links: list[str] = Field(default_factory=list, description="LinkedIn / GitHub / portfolio URLs from the resume")


class ResumeSkillGroup(BaseModel):
    category: str = Field(default="", description="e.g. 'Languages', 'Frameworks', 'Cloud & DevOps'")
    items: list[str] = Field(default_factory=list)


class ResumeRole(BaseModel):
    title: str = ""
    company: str = ""
    location: str = ""
    dates: str = Field(default="", description="Exactly as in the resume, e.g. 'Jan 2021 – Present'")
    bullets: list[str] = Field(default_factory=list)


class ResumeProject(BaseModel):
    name: str = ""
    tech: str = Field(default="", description="Comma-separated technologies used")
    dates: str = ""
    bullets: list[str] = Field(default_factory=list)


class ResumeEducation(BaseModel):
    degree: str = ""
    institution: str = ""
    location: str = ""
    dates: str = ""
    details: str = Field(default="", description="CGPA / percentage / honours, only if in the resume")


class ResumeDocument(BaseModel):
    """A resume as structured content; rendered to PDF/DOCX with one ATS-friendly template."""
    contact: ResumeContact = Field(default_factory=ResumeContact)
    summary: str = ""
    skills: list[ResumeSkillGroup] = Field(default_factory=list)
    experience: list[ResumeRole] = Field(default_factory=list)
    projects: list[ResumeProject] = Field(default_factory=list)
    education: list[ResumeEducation] = Field(default_factory=list)
    certifications: list[str] = Field(default_factory=list)
    achievements: list[str] = Field(default_factory=list)


class KeywordHit(BaseModel):
    term: str
    in_original: bool
    in_tailored: bool


class KeywordCoverage(BaseModel):
    before: int = 0
    after: int = 0
    total: int = 0
    keywords: list[KeywordHit] = Field(default_factory=list)


class PageFit(BaseModel):
    pages: int = 1
    font_size: float = 10.5
    fits: bool = True


class TailoredFile(BaseModel):
    format: Literal["pdf", "docx"]
    filename: str
    created_at: str


class TailoredResume(BaseModel):
    """AI-tailored resume draft for one job (editable in the preview; files made on Generate)."""
    job_key: str
    job_title: str = ""
    company: str = ""
    job_description: str = ""
    resume: ResumeDocument
    changes: list[str] = Field(default_factory=list)          # what the AI changed vs. the original
    gaps: list[str] = Field(default_factory=list)             # JD requirements not shown in the resume
    jd_keywords: list[str] = Field(default_factory=list)
    coverage: KeywordCoverage = Field(default_factory=KeywordCoverage)
    warnings: list[str] = Field(default_factory=list)         # honesty checks: skills/figures not in the original
    fit: PageFit = Field(default_factory=PageFit)
    files: list[TailoredFile] = Field(default_factory=list)
    created_at: str = ""
    updated_at: str = ""


class TailorRequest(BaseModel):
    job: ScoredJob
    job_description: str = Field(default="", max_length=20_000)  # pasted full JD; falls back to job.description
    regenerate: bool = False
