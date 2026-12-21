"""
High priority UI tests for Wisdom of Reddit (#75), for the new UI (#59).
They need the app running. See "Automated UI and API tests" in the README.

    python -m pytest tests/ui/test_high_priority_ui.py -v
"""
import os
import re

from playwright.sync_api import Page, expect

BASE_URL = os.environ.get("WOR_URL", "http://localhost:6464").rstrip("/")

SEARCH_BOX = "input[name='query']"
STORY_CARD = "#results .story-card:not(.skeleton)"    # skeleton = the grey "loading" cards


def search(page: Page, query: str):
    "Search from the homepage, like a user does"
    page.goto(BASE_URL + "/")
    page.fill(SEARCH_BOX, query)
    page.get_by_role("button", name="Search", exact=True).click()


def test_homepage_loads(page: Page):
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)

    page.goto(BASE_URL + "/", wait_until="networkidle")

    expect(page).to_have_title(re.compile("Wisdom of reddit", re.I))
    expect(page.get_by_role("heading", level=1)).to_be_visible()
    expect(page.locator(SEARCH_BOX)).to_be_visible()
    assert errors == [], f"Errors in the browser console: {errors}"


def test_keyword_search_shows_stories(page: Page):
    search(page, "dad")

    cards = page.locator(STORY_CARD)
    expect(cards.first).to_be_visible()
    expect(page.locator(SEARCH_BOX).first).to_have_value("dad")
    for card in cards.all():
        expect(card.locator("> p")).to_have_text(re.compile(r"\w+"))              # story text
        expect(card.get_by_text(re.compile(r"^r/\w+"))).to_be_visible()           # subreddit
        expect(card.get_by_text(re.compile(r"^-?[\d,]+ points$"))).to_be_visible()  # score


def test_nonsense_search_shows_no_results(page: Page):
    # A made-up word alone may not be enough: search by meaning (the vector
    # index) returns the "nearest" stories. A subreddit that does not exist
    # makes sure that nothing can match.
    search(page, "xqzvbnmwplk r/zzqqxxvvnotreal")

    expect(page.get_by_role("heading", name="No stories found")).to_be_visible()
    expect(page.locator(STORY_CARD)).to_have_count(0)
    expect(page.locator("#results [role='alert']")).to_have_count(0)    # no error message
