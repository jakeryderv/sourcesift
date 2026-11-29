# SourceSift

SourceSift reads science, health, and technology news and sets it beside the
research literature. It shows how several outlets report one story, then how the
story's claims relate to published papers: consistent with them, contradicted,
not addressed, or overstated. It gives no true-or-false verdicts. It runs as a
local web app, a Python SDK, and a one-off CLI.

The model selects from registered source descriptions; Python retrieves and
normalizes evidence, preserves provenance, and supplies references for the
answer. The catalog holds 21 news outlets, a search of research papers in Europe
PMC and arXiv, and official US statistics from the Treasury and the Bureau of
Labor Statistics. No source needs an API key.
See [research and sources](research.md) for the catalog, freshness rules, and limits.
Conversations run in `ssift web`, a local [web page](web.md) with saved chats and
[artifacts](research.md#artifacts): documents with citations and charts that
export through Quarto. `ssift ask` answers one request from a script or pipe.
Plugin discovery and richer recommendations remain later work.

Start with the [CLI guide](cli.md), [Python SDK](sdk.md), and
[configuration reference](configuration.md).

- [Use cases](use-cases.md) describe the intended users and behavior.
- [Design](design.md) describes the proposed architecture and interfaces.
- [Roadmap](roadmap.md) tracks implementation phases and completion criteria.
- [API reference](reference/index.md) documents only the code that exists today.

See the [repository README](https://github.com/jakeryderv/sourcesift#readme) for
installation, development commands, and the release workflow.

API reference content is generated from source docstrings during the documentation
build. The maintained Markdown pages remain in this repository; archived course
documents are excluded from the generated site.
