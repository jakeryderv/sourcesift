# Python interface

The web app is the main way to use SourceSift. The same application can be
called from Python, which is how the web app, `ssift ask`, and the evaluations
use it. The interface is small and may change before 1.0.

## One request

```python
from sourcesift import SourceSift

app = SourceSift(model="openai/gpt-6.1-sol")  # needs OPENROUTER_API_KEY
result = app.run_sync(
    "How does this report relate to the research? https://example.com/report"
)
print(result.answer)
for reference in result.references:
    print(reference.id, reference.kind, reference.title, reference.url)
print(result.limitations)
```

Inside an async application use `await app.run(...)`. A `Result` holds the
answer, its `references` (each a news report or a paper, with its publisher,
dates, and limitations), the `steps` the agent took, token `usage`, and notes on
coverage in `limitations`. `SourceSift()` with no arguments loads the
[configuration](configuration.md); pass `Settings` to set everything in code.

## Science news

```python
news = await app.news()  # no model call
for story in news.stories[:5]:
    print(story.outlets, story.title)
    for headline in story.headlines:
        print("  ", headline.source, headline.url)
```

`news(refresh=True)` reads the feeds again. See
[science news across outlets](research.md#science-news-across-outlets).

## Conversations

```python
session = app.session(save=True)
first = await session.run("What are outlets saying about the asteroid images?")
second = await session.run("What does the research say about the crater?")
print(session.evidence)  # everything citable so far
session.enable_sources(["npr", "literature"])  # limit later turns
```

Follow-ups keep earlier evidence and citation IDs. `on_event` receives progress
while a turn runs. `app.session(resume=True)` continues the latest saved
conversation and `app.conversations()` lists them.

## Artifacts

In a conversation the model can write a document to keep, and any answer can be
kept as one:

```python
artifact = session.keep_answer()
paths = session.save_artifacts()  # a .qmd file with its references
```

`app.run(..., artifacts=True)` offers the same tool for one request. See
[artifacts](research.md#artifacts) for what is written and how it exports.

## Adding an outlet

A feed that is not in the catalog can be added in the
[configuration file](configuration.md#sources-and-freshness) or in code:

```python
from sourcesift import Source

app.register_source(
    Source(
        id="my-outlet",
        name="My Outlet",
        website="https://example.com/",
        feeds=("https://example.com/feed",),
        description="Science reporting from an example outlet.",
    )
)
```

The paper search and the other tools are built in; there is no interface for
adding data sources in Python.
