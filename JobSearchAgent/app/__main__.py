"""Start the app:            python -m app
Run the daily search only:  python -m app --run-due   (if one is due, then exit; for Task Scheduler)
"""
import argparse
import asyncio
import logging
import sys
from logging.handlers import RotatingFileHandler

LOG_FORMAT = "%(asctime)s %(levelname)s %(name)s: %(message)s"


def run_due(scheduler=None) -> int:
    """The daily search (and email scan) if it is due, by the same rule the app's scheduler uses.
    Logs to data/logs/scheduled-search.log: under Task Scheduler there is no console."""
    from app.services.email_jobs import EmailJobService
    from app.services.scheduler import SearchScheduler
    from app.services.storage import get_storage

    if scheduler is None:
        storage = get_storage()
        scheduler = SearchScheduler(storage, email_scan=EmailJobService.from_env(storage).scan)
    log_dir = scheduler.storage.root / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(log_dir / "scheduled-search.log", maxBytes=1_000_000, backupCount=2,
                                  encoding="utf-8")
    handlers: list[logging.Handler] = [handler]
    if sys.stderr is not None:  # pythonw.exe has no console
        handlers.append(logging.StreamHandler())
    logging.basicConfig(level=logging.INFO, format=LOG_FORMAT, handlers=handlers)
    for noisy in ("httpx", "google_genai"):  # one line per web request (Gmail message ids...): keep the log readable
        logging.getLogger(noisy).setLevel(logging.WARNING)
    log = logging.getLogger("app.run_due")

    try:
        state = asyncio.run(scheduler.run_now(only_if_due=True))
    except Exception:
        log.exception("Background daily search crashed")
        return 1
    if state is None:
        log.debug("No search due")
        return 0
    log.info("Background daily search: %s — %s", state.last_status, state.last_message)
    return 0 if state.last_status in ("ok", "skipped") else 1


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m app")
    parser.add_argument("--run-due", action="store_true",
                        help="run the daily search if it is due, then exit (no web server)")
    if parser.parse_args().run_due:
        sys.exit(run_due())

    import uvicorn

    from app.config import get_env_settings

    logging.basicConfig(level=logging.INFO, format=LOG_FORMAT)
    settings = get_env_settings()
    print(f"\n  JobPilot AI -> http://{settings.host}:{settings.port}\n")
    uvicorn.run("app.main:app", host=settings.host, port=settings.port, log_level="info")


if __name__ == "__main__":
    main()
