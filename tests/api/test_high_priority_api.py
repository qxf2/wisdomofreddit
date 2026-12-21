"""
High priority API tests for Wisdom of Reddit (#76), with requests + pytest.
They need the app running. See "Automated UI and API tests" in the README.

    python -m pytest tests/api -v

Endpoints (from wisdomofreddit.py and search_api.py):
    GET /                     homepage (HTML)
    GET /search?query=...     results page (HTML, filled in from /api/search)
    GET /random               sends you to a random story
    GET /story/{id}           one story (HTML)
    GET /api/search?q=...     search results (JSON), tested here
    GET /api/stories/{id}     one story (JSON)
"""
import os

import pytest
import requests

BASE_URL = os.environ.get("WOR_URL", "http://localhost:6464").rstrip("/")
TIMEOUT = 30            # seconds before we give up on a request
MAX_HOME_SECONDS = 2    # the homepage must answer within this time

STORY_FIELDS = {"id": str, "snippet": str, "subreddit": str, "month": str,
                "score": int, "created_utc": int, "permalink": str}


def api_search(query):
    return requests.get(BASE_URL + "/api/search", params={"q": query}, timeout=TIMEOUT)


def test_valid_search_returns_stories():
    response = api_search("dad")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/json")

    data = response.json()
    assert data["query"]["words"] == ["dad"]
    assert data["page"] == 1
    assert data["total"] > 0
    assert 1 <= len(data["results"]) <= data["per_page"]
    for story in data["results"]:
        for field, kind in STORY_FIELDS.items():
            assert isinstance(story[field], kind), f"{field} is wrong in {story}"
        assert story["snippet"]
        assert story["permalink"].startswith("https://www.reddit.com/comments/")


@pytest.mark.parametrize("query, status", [
    ("", 400),              # empty
    ("   ", 400),           # only spaces
    ("!!! ???", 400),       # only symbols
    ("a" * 501, 422),       # longer than the 500 character limit
], ids=["empty", "spaces", "symbols", "too-long"])
def test_bad_search_is_handled_cleanly(query, status):
    response = api_search(query)
    assert response.status_code == status
    assert response.json()["detail"]    # a readable message, not a crash


def test_homepage_answers_quickly():
    response = requests.get(BASE_URL + "/", timeout=TIMEOUT)
    assert response.status_code == 200
    assert "Wisdom of reddit" in response.text
    seconds = response.elapsed.total_seconds()
    assert seconds < MAX_HOME_SECONDS, f"The homepage took {seconds:.2f} s"
