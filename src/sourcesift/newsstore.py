"""News reports kept on this computer, in one SQLite file.

Feeds list only the last few days. Keeping each report as it is first seen
gives the news page a history, and keeping a report's text once it has been
fetched lets the application note, with no model, which reports link a study
and which outlets carry the same text. Nothing here makes a request: the news
desk reads feeds and articles, and only when asked to.
"""

import json
import os
import sqlite3
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from platformdirs import user_data_path

from sourcesift.errors import InputError

_SCHEMA = """
CREATE TABLE IF NOT EXISTS reports (
    url TEXT PRIMARY KEY,
    source_id TEXT NOT NULL,
    source TEXT NOT NULL,
    title TEXT NOT NULL,
    summary TEXT NOT NULL,
    published_at TEXT NOT NULL,
    feed TEXT NOT NULL,
    first_seen TEXT NOT NULL,
    text TEXT,
    studies TEXT NOT NULL DEFAULT '[]',
    fetched_at TEXT,
    problem TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS reports_published ON reports (published_at);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""


def default_news_path() -> Path:
    """The platform's per-user SourceSift news file."""
    return user_data_path("sourcesift", appauthor=False) / "news.db"


@dataclass(frozen=True)
class StoredReport:
    """One report as the store holds it; ``text`` is None until it is fetched."""

    url: str
    source_id: str
    source: str
    title: str
    summary: str
    published_at: datetime
    feed: str
    text: str | None
    studies: tuple[str, ...]
    problem: str


class NewsStore:
    """Reports by address. ``path`` None keeps them in memory for one launch."""

    def __init__(self, path: str | Path | None = None) -> None:
        # Used from the one event loop only, which may not be the thread that
        # opened the file.
        try:
            if path is None:
                self._db = sqlite3.connect(":memory:", check_same_thread=False)
            else:
                target = Path(path).expanduser()
                target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                # Created private: reports are public, but which ones were read
                # is the reader's own business.
                os.close(os.open(target, os.O_CREAT | os.O_RDWR, 0o600))
                self._db = sqlite3.connect(target, check_same_thread=False)
            self._db.executescript(_SCHEMA)
        except (OSError, sqlite3.Error):
            raise InputError("The news store could not be opened.") from None

    def close(self) -> None:
        self._db.close()

    def add(self, reports: list[StoredReport], now: datetime) -> int:
        """Keep reports not seen before and note the refresh; returns how many."""
        added = 0
        with self._db:
            for item in reports:
                added += self._db.execute(
                    "INSERT OR IGNORE INTO reports (url, source_id, source, title,"
                    " summary, published_at, feed, first_seen) VALUES (?,?,?,?,?,?,?,?)",
                    (
                        item.url,
                        item.source_id,
                        item.source,
                        item.title,
                        item.summary,
                        item.published_at.isoformat(),
                        item.feed,
                        now.isoformat(),
                    ),
                ).rowcount
            self._db.execute(
                "INSERT OR REPLACE INTO meta VALUES ('refreshed_at', ?)",
                (now.isoformat(),),
            )
        return added

    @property
    def refreshed_at(self) -> datetime | None:
        """When the feeds were last read into the store, if ever."""
        row = self._db.execute(
            "SELECT value FROM meta WHERE key = 'refreshed_at'"
        ).fetchone()
        return datetime.fromisoformat(row[0]) if row else None

    def reports(self, since: datetime, until: datetime) -> list[StoredReport]:
        """Reports published in a period, newest first."""
        rows = self._db.execute(
            "SELECT url, source_id, source, title, summary, published_at, feed,"
            " text, studies, problem FROM reports"
            " WHERE published_at >= ? AND published_at <= ?"
            " ORDER BY published_at DESC",
            (since.isoformat(), until.isoformat()),
        ).fetchall()
        return [
            StoredReport(
                url,
                source_id,
                source,
                title,
                summary,
                datetime.fromisoformat(published),
                feed,
                text,
                tuple(json.loads(studies)),
                problem,
            )
            for url, source_id, source, title, summary, published, feed, text, studies, problem in rows
        ]

    def keep_text(
        self, url: str, text: str, studies: list[str], when: datetime
    ) -> None:
        """Record a report's text and the studies its page links."""
        with self._db:
            self._db.execute(
                "UPDATE reports SET text = ?, studies = ?, fetched_at = ?,"
                " problem = '' WHERE url = ?",
                (text, json.dumps(studies), when.isoformat(), url),
            )

    def keep_problem(self, url: str, problem: str, when: datetime) -> None:
        """Record why a report could not be read, so it is not tried each time."""
        with self._db:
            self._db.execute(
                "UPDATE reports SET problem = ?, fetched_at = ? WHERE url = ?",
                (problem[:200], when.isoformat(), url),
            )
