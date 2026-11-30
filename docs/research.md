# Research and sources

SourceSift reads science, health, and technology news and sets it beside the
research literature. Ask naturally: "what is in science news," "what are outlets
saying about the new asteroid images," or paste a report's link and ask how its
claims relate to the research. The model selects sources from their descriptions
and your context. There is no keyword router, category flag, or web search.

## Built-in catalog

The catalog holds 21 news outlets, a [search of research papers](#research-literature),
and two sources of official US statistics for checking numeric claims. General
outlets such as NPR and the BBC are read only through their science, health, and
technology sections. Politics, business, sport, and local news are not covered,
and the model says so when asked. The catalog is a curated sample, not
comprehensive coverage, and can miss relevant reporting.

| ID | Publication | Coverage | Feeds |
|---|---|---|---|
| `npr` | NPR | NPR's science, health, and technology reporting for a general US audience. Its politics and general news are not read. | [1](https://feeds.npr.org/1007/rss.xml), [2](https://feeds.npr.org/1128/rss.xml), [3](https://feeds.npr.org/1019/rss.xml) |
| `pbs` | PBS NewsHour | PBS NewsHour's science and health reporting, including wire reports it republishes. Its politics and general news are not read. | [1](https://www.pbs.org/newshour/feeds/rss/science), [2](https://www.pbs.org/newshour/feeds/rss/health) |
| `ars-technica` | Ars Technica | Technology, software, computing, science, security, and AI developments for technically interested readers. | [1](https://feeds.arstechnica.com/arstechnica/index) |
| `techcrunch` | TechCrunch | Technology businesses, startups, venture capital, software products, and commercial AI developments. | [1](https://techcrunch.com/feed/) |
| `mit-technology-review` | MIT Technology Review | Emerging technology, artificial intelligence research and impacts, and technology policy. Some articles require a subscription; feed summaries may be all that is available. | [1](https://www.technologyreview.com/feed/) |
| `bbc-news` | BBC News | The UK public broadcaster's science and environment, health, and technology reporting. Its world and politics news are not read. | [1](https://feeds.bbci.co.uk/news/science_and_environment/rss.xml), [2](https://feeds.bbci.co.uk/news/health/rss.xml), [3](https://feeds.bbci.co.uk/news/technology/rss.xml) |
| `the-guardian` | The Guardian | The Guardian's science and technology reporting, with analysis and opinion pieces among the news. Its world and politics news are not read. | [1](https://www.theguardian.com/science/rss), [2](https://www.theguardian.com/technology/rss) |
| `sciencedaily` | ScienceDaily | Summaries of new research across science, health, environment, and technology, based on university and journal press releases rather than independent reporting. | [1](https://www.sciencedaily.com/rss/all.xml) |
| `quanta-magazine` | Quanta Magazine | In-depth explanatory journalism on mathematics, physics, biology, and computer science research. Publishes a few long articles a week. | [1](https://www.quantamagazine.org/feed/) |
| `nasa` | NASA | Official NASA news releases on missions, launches, space science, and agency announcements. Primary agency statements, not independent reporting. | [1](https://www.nasa.gov/news-release/feed/) |
| `scientific-american` | Scientific American | Science news and explanation for general readers across space, health, environment, technology, and mathematics. | [1](https://www.scientificamerican.com/platform/syndication/rss/) |
| `science-news` | Science News | Independent nonprofit reporting on new research across the sciences, usually naming the study and journal behind each story. | [1](https://www.sciencenews.org/feed) |
| `phys-org` | Phys.org | High-volume science news across physics, earth science, biology, chemistry, and space, largely republished from university and journal press releases. | [1](https://phys.org/rss-feed/) |
| `live-science` | Live Science | Popular science news on space, health, animals, archaeology, and the planet, written for a broad audience. | [1](https://www.livescience.com/feeds/all) |
| `the-conversation` | The Conversation | Explanatory articles on science, health, environment, and technology written by academic researchers about their own fields, edited by journalists. Analysis and explanation rather than breaking news. | [1](https://theconversation.com/us/technology/articles.atom) |
| `science-magazine` | Science | News from the journal Science on research, science policy, and the scientific community. Feed summaries only: the publisher does not allow article retrieval. | [1](https://www.science.org/rss/news_current.xml) (summaries only) |
| `new-york-times` | The New York Times | Science and health reporting from The New York Times. Feed summaries only: the publisher does not allow article retrieval. | [1](https://rss.nytimes.com/services/xml/rss/nyt/Science.xml) (summaries only) |
| `stat-news` | STAT | Health, medicine, biotech, and pharmaceutical industry reporting. Many articles require a subscription; feed summaries may be all that is available. | [1](https://www.statnews.com/feed/) |
| `kff-health-news` | KFF Health News | US health policy, insurance, public health, and healthcare costs from a nonprofit newsroom. | [1](https://kffhealthnews.org/feed/) |
| `the-verge` | The Verge | Consumer technology, gadgets, platforms, and the technology industry, with product news and reviews. | [1](https://www.theverge.com/rss/index.xml) |
| `wired` | WIRED | Technology and its effects on culture, business, security, and science, including longer features. | [1](https://www.wired.com/feed/rss) |

Sources marked “summaries only” refuse automated article retrieval (through
robots rules or by blocking the request), so answers can cite their feed summaries
but `read_article` cannot fetch the full text.

Feeds are public recent-entry sources, not historical archives. A reachable feed
does not imply that every linked article is accessible; subscriptions, robots
restrictions, JavaScript, and extraction failures can limit article access.
Custom source definitions use the same adapters; see [configuration](configuration.md)
and [SDK registration](sdk.md#source-definitions).

## Science news across outlets

Every outlet above declares `science_feeds`: the feeds of its science, health,
and technology reporting, up to four of them. `app.news()` and the web app's news page
read them all and group the headlines into stories.

- **No model is involved.** Two headlines from different outlets are one story
  when the words of their titles and summaries are similar enough, with words
  that many headlines share counting for little. Building the list costs
  nothing and takes a few seconds.
- **Order.** Stories carried by the most outlets come first, then the newest.
  A feed says what is recent, not what matters, so the number of outlets is the
  only signal of importance there is.
- **Window.** Headlines from the last `[sources].recent_days` days (7 by
  default), up to 25 from each feed, and at most 80 stories. Undated entries
  and regular features such as deal round-ups, podcasts, and quizzes are left
  out.
- **Kept for a while.** The list is read again after
  `[limits].feed_cache_seconds`, or on request. Reading it has a request budget
  of its own and does not use a conversation's.

In a conversation the model reaches the same list through the `science_news`
tool, optionally with topic words. Each listed report becomes evidence of the
kind `feed summary`, one per outlet and up to eight stories, limited to the
outlets enabled for the conversation and to any publications the request named.
The model can then read those reports in full.

Grouping is by wording, so two outlets that describe one event in different
terms can stay separate, and two different stories about the same subject can
be joined. An outlet that forbids automated reading in its robots rules is not
in the catalog.

## Live data sources

Some sources answer with current data instead of offering a feed. The model
reaches them through the `query_source` tool with typed parameters, and their
records are cited like any other evidence, with the kind `api record`.

| ID | Parameters | Evidence | Tables for figures |
|---|---|---|---|
| `us-treasury` | `dataset`: `debt`, `interest-rates`, or `exchange-rates`; `days` of history for `debt` (7 to 3650, default 30) | The latest published figures with their record date; for `debt`, also the range of the history retrieved | `debt`: the three debt figures by day. Others: name and value |
| `bls` | `series`: `unemployment-rate`, `labor-force-participation`, `nonfarm-payrolls`, `average-hourly-earnings`, `consumer-prices`, or `core-consumer-prices`; `years` of history (1 to 9, default 5) | The latest monthly value and the past year of values, with preliminary figures marked | The series by month; earnings and price series add the 12-month percent change |

Each is defined in Python with a parameter model. Parameters are validated before
any request is made; invalid ones are returned to the model to correct. A source
requests only its own documented endpoints, so the model cannot choose a host or
path. Requests use the same bounded HTTP adapter as feeds, so address checks,
robots rules, byte limits, and the request budget all apply. A Treasury record date is a
reporting period rather than a publication time, so those records are not
filtered by the date window; the same holds for a Bureau of Labor Statistics
reference month. BLS figures come from its public API without a key, which
allows about 25 requests a day from one address. The 12-month change in a BLS
price or earnings series is computed by SourceSift from the values retrieved.

### Research literature

The `literature` source searches research papers so that a news report can be
set beside the research it describes. One query goes to two public indexes that
need no key: [Europe PMC](https://europepmc.org/) (journal articles and
preprints, strongest in the life sciences) and
[arXiv](https://arxiv.org/) (preprints in physics, mathematics, computing, and
related fields). Their results are merged, up to six papers a search.

| Parameter | Meaning |
|---|---|
| `query` | Topic words, or the title or DOI of one paper to look it up |
| `kind` | `any` (default) or `reviews`: reviews, systematic reviews, and meta-analyses only |
| `order` | `relevance` (default), `most_cited`, or `newest` |
| `since_year` | Leave out earlier papers |

Each paper is evidence of the kind `paper`: its title, authors, journal, year,
kind of study, citation count, and abstract, cited like any other evidence. A
paper is kept whatever the request's date window, and a request limited to named
publications can still search papers, because research is read alongside the
news rather than in place of it.

What this does not do:

- **Abstracts only.** The full text of a paper is never read. Each paper's
  reference says so, and says when it is a preprint or has been retracted.
- **A small sample.** A search returns a few papers, not a field. Finding no
  paper is not evidence about a claim, and the model is told to say that the
  search found nothing instead.
- **No verdict.** The model reports how each paper relates to a claim
  (consistent with it, contradicts it, does not address it, or the report
  overstates it) and does not rule a claim true or false.
- **Uneven coverage.** Europe PMC is partial outside the life sciences, and
  arXiv holds only what its communities post. A sorted search (`most_cited` or
  `newest`) requires every distinctive word in the title or abstract, ignoring
  common words and years; when nothing matches, the closest papers by relevance
  are returned with a note. arXiv is not asked for reviews or citation order,
  which it cannot provide. A Europe PMC request that fails is tried once more.

### Robots rules and public APIs

A `robots.txt` file tells crawlers which pages not to collect. Some public data
APIs disallow all crawlers on their API host while documenting that host for
programs to call. A data source can therefore declare the API hosts it calls, and
requests to exactly those hosts skip the robots check. The
Bureau of Labor Statistics source (`api.bls.gov`) and the literature source
(`www.ebi.ac.uk` and `export.arxiv.org`). Feeds, articles,
discovery, and every other host are still checked, and address checks, size
limits, timeouts, and the request budget apply to every request.

## Figures

A live data source can return its data as tables alongside the text the model
reads. The model is told each table's columns and may call the `make_figure`
tool to draw a chart from one of them, naming the columns to use:

| Option | Meaning |
|---|---|
| `kind` | `line`, `area`, `bar`, `stacked_bar`, `scatter`, or `donut` |
| `x` | The column across the chart: a time or number column, or categories for bars and donuts |
| `y` | One to eight numeric columns |
| `series` | A column whose values split one `y` column into separate series |
| `log_scale`, `title` | A logarithmic value axis; the chart's title |
| `period`, `combine` | One point per `day`, `week`, `month`, `quarter`, or `year`, taking the `last` or `first` recorded value or the `mean`, `sum`, `min`, or `max` |
| `since`, `top` | Start at an ISO date; keep only the N largest rows |

The tool returns an ID such as `F1`. The model places the figure in its answer
or in an artifact with an ordinary Markdown image whose target is that ID:
`![US public debt in 2026](F1)`.

- The picture is drawn in Python with Matplotlib, as a PNG on a white
  background. It needs no browser or network, so it is the same in the web app,
  in a saved artifact, and from the SDK.
- The model chooses the kind and the columns. It cannot pass values: the
  application draws the figure from the rows the source returned, so a number on
  the chart always comes from retrieved data.
- A recipe that does not fit the table (a column that does not exist or is not
  numeric, more than 60 bars, more than 8 series) is refused with the reason,
  which the model can correct.
- A figure is a snapshot of the data when it was retrieved, and it counts as a
  citation of that evidence. To update it, ask again.
- A figure the model made but did not place is added to the end of the answer.
- `limits.max_figures` (default 4) bounds new figures per turn; a conversation
  holds at most 48.
- In a conversation, a follow-up can draw data retrieved in an earlier turn
  without another request while the conversation is open. A saved conversation
  keeps its figures, with the rows each was drawn from, but not the other tables.
- Tables, headline numbers, and lists are written by the model as Markdown.
  The `read_table` tool gives it rows of a retrieved table to quote, at most 60
  at a time, with the same `period`, `combine`, `since`, and `top` options to
  summarize a long table first. The model sees only the rows it reads this way
  and the evidence text. There are no maps.
- Summarizing never invents a value: a `last` or `first` point is one recorded
  row with its own date, and the other choices are computed by the application
  from the retrieved rows.
- Each request in a conversation lists the tables still held, so a follow-up
  charts or reads them instead of querying the source again.

Figures are returned as `Result.figures` and in `--json` output: the recipe and
the rows, not the picture. `sourcesift.render_png(figure)` draws one.

## Artifacts

An artifact is a document the model writes for keeping: a report, a briefing, a
comparison. In `ssift web` and SDK sessions the model has a `write_artifact`
tool taking a title and Markdown; `ssift ask --artifact` enables it for one
request. Passing an existing artifact's ID revises it and raises its version.

The model has no tool that writes a file or runs code. The application checks
the text and writes the files itself. An artifact is refused, with the reason
returned to the model, when it:

- cites an evidence ID that does not exist, or contains an image that is not a
  figure made in this conversation;
- contains a Quarto code cell (```` ```{python} ````), inline code that runs,
  a shortcode (`{{< include … >}}`), or a raw HTML or LaTeX block;
- starts with a YAML header, or is longer than `limits.max_artifact_chars`
  (default 40,000).

A conversation holds up to 12 artifacts. Each carries the notes (coverage,
freshness, retrieval gaps) of the turn that wrote it.

### Artifact files

A saved artifact is a small folder that [Quarto](https://quarto.org) can render:

```text
A1-us-public-debt-in-2026.qmd   the document
references.json                 the cited references (CSL JSON)
references.csl                  the citation style: numbered references
figures/F1.png                  each placed figure
figures/F1.json                 its recipe and the rows it was drawn from
```

In the `.qmd` file each `[S1]` is written as the Quarto citation `[@S1]`, so
Quarto formats the reference list from `references.json` and links each
citation to it. `references.csl` makes an export print `[1]` in the text and a
numbered list in the order first cited, as the web app shows them; replace it
with any CSL style to change that. A figure points at its picture in `figures/`. The notes become a
"Notes" section.

Rendering the file runs no code and reads no other file. The header sets
`execute: enabled: false` and turns off raw HTML and LaTeX, and the checks above
keep cells and includes out of the text, so an export contains only what the
artifact shows. Text retrieved from the web still appears in the references, as
titles and publisher names.

Quarto is optional. Without it the `.qmd` file reads as Markdown. With it,
`quarto render <file> --to html`, `typst` (PDF), `docx`, or `revealjs` (slides)
produces a finished document, and the web app offers the same exports as
buttons.

arXiv's search API also disallows all automated agents in `robots.txt`. It has
not been given the exemption above, so arXiv is read through its RSS feed without
search.

## Selection and retrieval

The `research` tool receives the agent's chosen sources, direct URLs, named-only
constraints, and window. Follow-up calls may add sources within the same window
and constraints. `read_article` can fetch a link from retained evidence or the
original task. URLs embedded only in background documents do not authorize retrieval.

A request such as “use only NPR” should select NPR or explain why it is unavailable.
The model interprets the restriction; Python enforces the declared named-only list
once supplied. Unknown or disabled named sources never silently fall back to others.
This is a semantic constraint, not a domain sandbox: a feed can link or redirect
to another publisher, whose actual hostname is preserved in the reference. Direct
URLs combined with named-only restrictions must use the registered feed path.

HTTP retrieves only public HTTP(S) addresses on standard ports. Each destination,
including redirects, resolves to public IP addresses and is pinned for the connection
while retaining the original Host and TLS server name. Private, loopback, link-local,
reserved, and multicast destinations are rejected. Retrieval uses no environment
proxies, authentication, or retained cookies. Publisher robots rules are checked;
a robots file the site does not serve (a 4xx reply such as 404 or 403) sets no
rules, as RFC 9309 describes, while one it cannot serve (429 or a server error)
stops retrieval from that site.
Requests are sequential and bounded; there is no general crawl or paywall bypass.

RSS and Atom summaries are parsed with feedparser. If a source has no explicit
feed URL, declared RSS/Atom links are discovered from its website. HTML article
text is extracted with Trafilatura from bytes already fetched by the bounded HTTP
adapter. PDF, browser rendering, and arbitrary website search are unsupported.

## Dates and evidence

The run captures a UTC clock. `sources.timezone` defaults to UTC and controls local
calendar boundaries; it is never inferred from the machine's locale.

- **Recent:** the preceding `recent_days` (default seven rolling days).
- **Today:** local midnight through the run's start.
- **This week:** Monday at local midnight through the run's start, including DST.
- **Any:** no lower date bound, normally used for a direct article summary.

Known publication dates determine freshness. An update date is used only when
publication is unknown, and is labeled as such. Missing or zone-less dates remain
unknown; those items may be shown with an explicit unverified-freshness warning.
Future and out-of-window dated entries are excluded. Retrieval time never proves
publication time. Explicit article dates take precedence over feed dates; missing
article dates can retain the feed's date. Arbitrary historical ranges are unsupported.

URLs are normalized by removing fragments and common tracking parameters. Identical
normalized URLs or identical normalized title/text pairs are deduplicated within
the run. This does not detect all syndicated stories or different reports about
the same event. Retained evidence and text are capped; feed entries are considered
newest dated first, so older or undated relevant items can be omitted by the cap.

Each citation such as `[S1]` maps to a typed reference with the title, final article
URL, requested retrieval URL, actual feed/page fetched, publisher hostname, source
ID, available author/dates, retrieval timestamp, and limitations. A `feed_summary`
reference means the feed supplied the text; it does not claim the article was
fetched. Article follow-ups replace that evidence while preserving its citation ID
unless it merges with an already known final URL.

The runtime rejects invented citation IDs and asks once for missing citations when
retrieved evidence exists. If retrieval yields no usable evidence, it returns an
explicit inability to verify information. Citation existence is checked in Python;
claim-level support, relevance, and honest geographic scope still depend on the
model and require evaluation. Untrusted documents and tool text are explicitly
separated from instructions, but prompt instructions alone are not a guarantee
against every prompt-injection attack.

## Validation and live evaluation

Normal CI uses deterministic model calls and authored fixtures: RSS/Atom, discovery,
article extraction, date windows/DST, duplicates, redirects, HTTP limits, partial
failures, named-only restrictions, and citation repair. Live models are disabled.
Hypothesis additionally checks URL-normalization idempotence.

Run the fixed eight-case evaluation explicitly from a checkout:

```sh
export SOURCESIFT_MODEL=openai/gpt-6.1-sol
export SOURCESIFT_REASONING_EFFORT=medium
uv run --locked python scripts/research_eval.py
# Or one case:
uv run --locked python scripts/research_eval.py --case named-only
```

Set `OPENROUTER_API_KEY` securely first. To deliberately load a local ignored `.env`,
use `uv run --env-file .env ...`; the application never loads it automatically.
This evaluation incurs model usage and contacts public publishers. Two cases use
a live model with synthetic unavailable/date/duplicate source fixtures. No other
case substitutes publisher content. Default output is ignored `evaluation-results/`.

### Reports compared with their study

`scripts/story_eval.py` tests the comparison with research. Each of the fifteen
cases in `evaluations/story-cases.json` is a news report and the DOI or arXiv
number of the study it links. The agent gets the question the news page sends,
and the run records whether that study reached the evidence and the answer, how
many papers and searches it used, and its tokens and time.

```sh
uv run --locked --env-file .env python scripts/story_eval.py
uv run --locked --env-file .env python scripts/story_eval.py --case phys-org-06
```

Cases are in three groups: the study is in Europe PMC or arXiv, the study is
linked but in neither, and the report links no study. The reports were collected
on 2026-11-29 and publishers can move or remove them. The measures are counts;
whether an answer represents the study fairly still needs a person to read it.

Records include the exact request/context, model/effort, selected sources, window,
answer, references, evidence, elapsed time, and reported usage. Automatic selection
and evidence-presence checks are smoke checks; fill in the separate human-review
fields after checking relevance, each citation's support, and freshness disclosures.
Keep these records private if prompts/context are private. They are not persisted
by normal application requests.

The Phase 2 acceptance baseline (2026-10-15 UTC / October 14 US Central) used
`openai/gpt-6.1-sol` at medium effort. All eight source-selection/evidence-presence
checks passed, taking 4.27–16.54 seconds and two or three model requests per case.
Codex reviewed the 12 cited references against captured evidence; the observed
claims were supported, missing dates/access were disclosed, and the named-only
cases did not substitute other publications. A separate actual CLI check fetched
and summarized a direct article URL with clean plain-text output.

The committed `evaluations/baseline.json` records prompts, settings, source sets,
windows, usage, timings, and review notes without reproducing publisher articles.
This is a small agent-reviewed acceptance baseline, not an independent human
assessment or a measured general accuracy rate. Before expanding the catalog,
require these eight checks to stay green, zero unknown citation IDs, explicit
unknown-date handling, and review every cited claim in the fixed cases. Add labeled
cases for the new coverage before setting broader relevance targets.
