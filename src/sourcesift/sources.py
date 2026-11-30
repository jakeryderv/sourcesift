"""Source records and an immutable per-application catalog; no plugin discovery."""

from collections.abc import Iterable
from typing import Literal

from pydantic import Field, field_validator, model_validator

from sourcesift.errors import ConfigurationError
from sourcesift.models import Contract
from sourcesift.retrieval.urls import RetrievalError, normalize_url


class Source(Contract):
    """Source metadata used for semantic selection, not keyword routing.

    Feed access means recent entries only. A website without feeds uses bounded
    RSS/Atom discovery; article access does not imply search or archive access.
    ``science_feeds`` are the feeds the news page reads for this outlet.
    A source with the ``query`` capability is a live data service implemented in
    Python (see ``sourcesift.extend``); it has no feed and is not read as articles.
    """

    id: str = Field(pattern=r"^[a-z][a-z0-9-]{0,63}$")
    name: str = Field(min_length=1, max_length=120)
    website: str
    description: str = Field(min_length=1, max_length=1200)
    feeds: tuple[str, ...] = Field(default=(), max_length=4)
    # Feeds of the outlet's science, health, and technology reporting, which the
    # news page reads. For an outlet that covers nothing else, the same as feeds.
    science_feeds: tuple[str, ...] = Field(default=(), max_length=4)
    topics: tuple[str, ...] = Field(default=(), max_length=12)
    geography: str = Field(default="Unspecified", max_length=200)
    language: str = "en"
    aliases: tuple[str, ...] = Field(default=(), max_length=8)
    capabilities: tuple[Literal["feed", "article", "query"], ...] = ("feed", "article")

    @field_validator("website")
    @classmethod
    def valid_website(cls, value: str) -> str:
        try:
            return normalize_url(value)
        except RetrievalError as exc:
            raise ValueError(str(exc)) from None

    @field_validator("feeds", "science_feeds")
    @classmethod
    def valid_feeds(cls, values: tuple[str, ...]) -> tuple[str, ...]:
        return tuple(cls.valid_website(value) for value in values)

    @model_validator(mode="after")
    def consistent_capabilities(self) -> "Source":
        if (self.feeds or self.science_feeds) and "feed" not in self.capabilities:
            raise ValueError("feed URLs require the feed capability")
        if "query" in self.capabilities and (
            self.feeds or self.capabilities != ("query",)
        ):
            raise ValueError("a live data source has only the query capability")
        return self


class SourceRegistry:
    """Validated catalog. Duplicate IDs, names, or aliases fail explicitly."""

    def __init__(self, sources: Iterable[Source]) -> None:
        self._sources: dict[str, Source] = {}
        self._names: dict[str, str] = {}
        for source in sources:
            keys = {
                value.casefold().strip()
                for value in (source.id, source.name, *source.aliases)
            }
            if source.id in self._sources or any(key in self._names for key in keys):
                raise ConfigurationError(
                    "Source IDs, names, and aliases must be unique."
                )
            self._sources[source.id] = source
            self._names.update(dict.fromkeys(keys, source.id))

    def list(self) -> tuple[Source, ...]:
        """Return enabled definitions in registration order."""
        return tuple(self._sources.values())

    def resolve(self, name: str) -> Source | None:
        """Resolve a known ID/name/alias; never silently substitute a publication."""
        key = self._names.get(name.casefold().strip())
        return self._sources.get(key) if key else None


BUILTIN_SOURCES = (
    Source(
        id="npr",
        name="NPR",
        website="https://www.npr.org/sections/science/",
        feeds=(
            "https://feeds.npr.org/1007/rss.xml",
            "https://feeds.npr.org/1128/rss.xml",
            "https://feeds.npr.org/1019/rss.xml",
        ),
        science_feeds=(
            "https://feeds.npr.org/1007/rss.xml",
            "https://feeds.npr.org/1128/rss.xml",
            "https://feeds.npr.org/1019/rss.xml",
        ),
        description="NPR's science, health, and technology reporting for a general US audience. Its politics and general news are not read.",
        topics=("science", "health", "technology"),
        geography="United States; also international reporting",
    ),
    Source(
        id="pbs",
        name="PBS NewsHour",
        website="https://www.pbs.org/newshour/science",
        feeds=(
            "https://www.pbs.org/newshour/feeds/rss/science",
            "https://www.pbs.org/newshour/feeds/rss/health",
        ),
        science_feeds=(
            "https://www.pbs.org/newshour/feeds/rss/science",
            "https://www.pbs.org/newshour/feeds/rss/health",
        ),
        aliases=("PBS", "PBS News Hour"),
        description="PBS NewsHour's science and health reporting, including wire reports it republishes. Its politics and general news are not read.",
        topics=("science", "health"),
        geography="United States",
    ),
    Source(
        id="ars-technica",
        name="Ars Technica",
        website="https://arstechnica.com/",
        feeds=("https://feeds.arstechnica.com/arstechnica/index",),
        science_feeds=("https://feeds.arstechnica.com/arstechnica/science",),
        aliases=("Ars",),
        description="Technology, software, computing, science, security, and AI developments for technically interested readers.",
        topics=("technology", "ai", "science"),
        geography="US-based; international technology coverage",
    ),
    Source(
        id="techcrunch",
        name="TechCrunch",
        website="https://techcrunch.com/",
        feeds=("https://techcrunch.com/feed/",),
        science_feeds=(
            "https://techcrunch.com/category/artificial-intelligence/feed/",
        ),
        description="Technology businesses, startups, venture capital, software products, and commercial AI developments.",
        topics=("technology", "ai", "business"),
        geography="US-based; international startup coverage",
    ),
    Source(
        id="mit-technology-review",
        name="MIT Technology Review",
        website="https://www.technologyreview.com/",
        feeds=("https://www.technologyreview.com/feed/",),
        science_feeds=("https://www.technologyreview.com/feed/",),
        aliases=("MIT Tech Review",),
        description="Emerging technology, artificial intelligence research and impacts, and technology policy. Some articles require a subscription; feed summaries may be all that is available.",
        topics=("technology", "ai"),
        geography="International technology coverage",
    ),
    Source(
        id="bbc-news",
        name="BBC News",
        website="https://www.bbc.com/news/science_and_environment",
        feeds=(
            "https://feeds.bbci.co.uk/news/science_and_environment/rss.xml",
            "https://feeds.bbci.co.uk/news/health/rss.xml",
            "https://feeds.bbci.co.uk/news/technology/rss.xml",
        ),
        science_feeds=(
            "https://feeds.bbci.co.uk/news/science_and_environment/rss.xml",
            "https://feeds.bbci.co.uk/news/health/rss.xml",
            "https://feeds.bbci.co.uk/news/technology/rss.xml",
        ),
        aliases=("BBC",),
        description="The UK public broadcaster's science and environment, health, and technology reporting. Its world and politics news are not read.",
        topics=("science", "health", "technology", "climate"),
        geography="United Kingdom; international reporting",
    ),
    Source(
        id="the-guardian",
        name="The Guardian",
        website="https://www.theguardian.com/science",
        feeds=(
            "https://www.theguardian.com/science/rss",
            "https://www.theguardian.com/technology/rss",
        ),
        science_feeds=(
            "https://www.theguardian.com/science/rss",
            "https://www.theguardian.com/technology/rss",
        ),
        aliases=("Guardian",),
        description="The Guardian's science and technology reporting, with analysis and opinion pieces among the news. Its world and politics news are not read.",
        topics=("science", "technology", "health"),
        geography="United Kingdom; international reporting",
    ),
    Source(
        id="sciencedaily",
        name="ScienceDaily",
        website="https://www.sciencedaily.com/",
        feeds=("https://www.sciencedaily.com/rss/all.xml",),
        science_feeds=("https://www.sciencedaily.com/rss/all.xml",),
        aliases=("Science Daily",),
        description="Summaries of new research across science, health, environment, and technology, based on university and journal press releases rather than independent reporting.",
        topics=("science", "health", "research"),
        geography="International research coverage",
    ),
    Source(
        id="quanta-magazine",
        name="Quanta Magazine",
        website="https://www.quantamagazine.org/",
        feeds=("https://www.quantamagazine.org/feed/",),
        science_feeds=("https://www.quantamagazine.org/feed/",),
        aliases=("Quanta",),
        description="In-depth explanatory journalism on mathematics, physics, biology, and computer science research. Publishes a few long articles a week.",
        topics=("science", "mathematics", "research"),
        geography="International research coverage",
    ),
    Source(
        id="nasa",
        name="NASA",
        website="https://www.nasa.gov/",
        feeds=("https://www.nasa.gov/news-release/feed/",),
        science_feeds=("https://www.nasa.gov/news-release/feed/",),
        description="Official NASA news releases on missions, launches, space science, and agency announcements. Primary agency statements, not independent reporting.",
        topics=("science", "space"),
        geography="United States",
    ),
    Source(
        id="scientific-american",
        name="Scientific American",
        website="https://www.scientificamerican.com/",
        feeds=("https://www.scientificamerican.com/platform/syndication/rss/",),
        science_feeds=("https://www.scientificamerican.com/platform/syndication/rss/",),
        aliases=("SciAm",),
        description="Science news and explanation for general readers across space, health, environment, technology, and mathematics.",
        topics=("science", "health", "technology"),
        geography="United States; international science coverage",
    ),
    Source(
        id="science-news",
        name="Science News",
        website="https://www.sciencenews.org/",
        feeds=("https://www.sciencenews.org/feed",),
        science_feeds=("https://www.sciencenews.org/feed",),
        description="Independent nonprofit reporting on new research across the sciences, usually naming the study and journal behind each story.",
        topics=("science", "health", "research"),
        geography="United States; international science coverage",
    ),
    Source(
        id="phys-org",
        name="Phys.org",
        website="https://phys.org/",
        feeds=("https://phys.org/rss-feed/",),
        science_feeds=("https://phys.org/rss-feed/",),
        description="High-volume science news across physics, earth science, biology, chemistry, and space, largely republished from university and journal press releases.",
        topics=("science", "research"),
        geography="International research coverage",
    ),
    Source(
        id="live-science",
        name="Live Science",
        website="https://www.livescience.com/",
        feeds=("https://www.livescience.com/feeds/all",),
        science_feeds=("https://www.livescience.com/feeds/all",),
        description="Popular science news on space, health, animals, archaeology, and the planet, written for a broad audience.",
        topics=("science", "health", "space"),
        geography="United States; international science coverage",
    ),
    Source(
        id="the-conversation",
        name="The Conversation",
        website="https://theconversation.com/us",
        feeds=("https://theconversation.com/us/technology/articles.atom",),
        science_feeds=(
            "https://theconversation.com/us/technology/articles.atom",
            "https://theconversation.com/us/health/articles.atom",
            "https://theconversation.com/us/environment/articles.atom",
        ),
        description="Explanatory articles on science, health, environment, and technology written by academic researchers about their own fields, edited by journalists. Analysis and explanation rather than breaking news.",
        topics=("science", "health", "technology", "research"),
        geography="United States edition; international authors",
    ),
    Source(
        id="science-magazine",
        name="Science",
        website="https://www.science.org/news",
        feeds=("https://www.science.org/rss/news_current.xml",),
        science_feeds=("https://www.science.org/rss/news_current.xml",),
        aliases=("Science magazine", "Science News from AAAS"),
        description="News from the journal Science on research, science policy, and the scientific community. Feed summaries only: the publisher does not allow article retrieval.",
        topics=("science", "research", "policy"),
        geography="United States; international science coverage",
        capabilities=("feed",),
    ),
    Source(
        id="new-york-times",
        name="The New York Times",
        website="https://www.nytimes.com/section/science",
        feeds=("https://rss.nytimes.com/services/xml/rss/nyt/Science.xml",),
        science_feeds=(
            "https://rss.nytimes.com/services/xml/rss/nyt/Science.xml",
            "https://rss.nytimes.com/services/xml/rss/nyt/Health.xml",
        ),
        aliases=("NYT", "New York Times"),
        description="Science and health reporting from The New York Times. Feed summaries only: the publisher does not allow article retrieval.",
        topics=("science", "health"),
        geography="United States; international reporting",
        capabilities=("feed",),
    ),
    Source(
        id="stat-news",
        name="STAT",
        website="https://www.statnews.com/",
        feeds=("https://www.statnews.com/feed/",),
        science_feeds=("https://www.statnews.com/feed/",),
        aliases=("STAT News",),
        description="Health, medicine, biotech, and pharmaceutical industry reporting. Many articles require a subscription; feed summaries may be all that is available.",
        topics=("health", "medicine", "biotech"),
        geography="US focus",
    ),
    Source(
        id="kff-health-news",
        name="KFF Health News",
        website="https://kffhealthnews.org/",
        feeds=("https://kffhealthnews.org/feed/",),
        science_feeds=("https://kffhealthnews.org/feed/",),
        aliases=("KFF", "Kaiser Health News"),
        description="US health policy, insurance, public health, and healthcare costs from a nonprofit newsroom.",
        topics=("health", "policy"),
        geography="United States",
    ),
    Source(
        id="the-verge",
        name="The Verge",
        website="https://www.theverge.com/",
        feeds=("https://www.theverge.com/rss/index.xml",),
        science_feeds=("https://www.theverge.com/rss/science/index.xml",),
        aliases=("Verge",),
        description="Consumer technology, gadgets, platforms, and the technology industry, with product news and reviews.",
        topics=("technology", "ai", "consumer-tech"),
        geography="US-based; international technology coverage",
    ),
    Source(
        id="wired",
        name="WIRED",
        website="https://www.wired.com/",
        feeds=("https://www.wired.com/feed/rss",),
        science_feeds=(
            "https://www.wired.com/feed/category/science/latest/rss",
            "https://www.wired.com/feed/tag/ai/latest/rss",
        ),
        description="Technology and its effects on culture, business, security, and science, including longer features.",
        topics=("technology", "ai", "security", "science"),
        geography="US-based; international technology coverage",
    ),
)

# Research papers are searched by a tool, not read from a feed.
LITERATURE = Source(
    id="literature",
    name="Research literature",
    website="https://europepmc.org/",
    aliases=("research papers", "papers", "studies", "Europe PMC", "arXiv search"),
    description="Research papers and preprints across science, medicine, "
    "technology, engineering, and mathematics, found in Europe PMC and arXiv: "
    "title, authors, journal, year, kind of study, citation count, and abstract. "
    "Abstracts only; a search that finds nothing does not show that no research "
    "exists.",
    topics=("science", "health", "technology", "research"),
    geography="International",
    capabilities=("query",),
)
BUILTIN_CATALOG = (*BUILTIN_SOURCES, LITERATURE)
