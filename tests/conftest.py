"""Shared property-test settings; CI trades example replay for reproducibility."""

import os

import pytest
from hypothesis import settings
from pydantic_ai import models

from sourcesift import news as news_module
from sourcesift.retrieval.http import Page
from sourcesift.retrieval.urls import RetrievalError

settings.register_profile("ci", max_examples=200, derandomize=True, deadline=None)
if os.environ.get("CI") == "true":
    settings.load_profile("ci")


@pytest.fixture(autouse=True)
def model_requests_require_opt_in(monkeypatch, request):
    """Ordinary tests cannot accidentally call a paid model."""
    monkeypatch.setattr(
        models, "ALLOW_MODEL_REQUESTS", bool(request.node.get_closest_marker("network"))
    )


@pytest.fixture
def desk_pages(monkeypatch):
    """Serve pages to every news desk fetcher; record requests and the budgets used.

    A test fills ``served`` (the third value) with the pages by address.
    """
    calls, budgets, served = [], [], {}

    class Fake:
        def __init__(self, limits):
            budgets.append(limits.max_http_requests)

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def get(self, url):
            calls.append(url)
            body = served[url]
            if isinstance(body, RetrievalError):
                raise body
            return Page(url, url, body.encode(), "application/rss+xml")

    monkeypatch.setattr(news_module, "Fetcher", Fake)
    return calls, budgets, served
