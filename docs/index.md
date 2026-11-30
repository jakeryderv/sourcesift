# SourceSift

SourceSift reads science, health, and technology news and sets it beside the
research literature. It shows how several outlets report one story, then how the
story's claims relate to published papers: consistent with them, contradicted,
not addressed, or overstated. It gives no true-or-false verdicts. It runs as a
local web app, with a one-off CLI and a small Python interface.

The model selects from registered source descriptions; Python retrieves and
normalizes evidence, preserves provenance, and supplies references for the
answer. The catalog holds 21 news outlets and a search of research papers in
Europe PMC, arXiv, and OpenAlex. No source needs an API key.
See [research and sources](research.md) for the catalog, freshness rules, and limits.
Conversations run in `ssift web`, a local [web page](web.md) with saved chats and
[artifacts](research.md#artifacts): documents with citations that
export through Quarto. `ssift ask` answers one request from a script.

Start with the [web app](web.md). The [command line](cli.md),
[Python interface](sdk.md), and [configuration](configuration.md) are for
scripting and settings.

See the [repository README](https://github.com/jakeryderv/sourcesift#readme) for
installation, development commands, and the release workflow.

API reference content is generated from source docstrings during the documentation
build. The maintained Markdown pages remain in this repository; archived course
documents are excluded from the generated site.
