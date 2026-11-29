"""Built-in data sources, defined the way an extension would be."""

from sourcesift.builtin.bls import bls
from sourcesift.builtin.literature import literature
from sourcesift.builtin.treasury import us_treasury
from sourcesift.extend import Toolkit
from sourcesift.sources import BUILTIN_SOURCES

DATA_SOURCES = (us_treasury, bls, literature)
# Every built-in catalog entry: feed sources, then live data sources.
BUILTIN_CATALOG = (*BUILTIN_SOURCES, *(item.source for item in DATA_SOURCES))


def builtin_toolkit() -> Toolkit:
    return Toolkit(DATA_SOURCES)
