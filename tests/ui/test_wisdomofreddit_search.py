"""
Playwright (Python + pytest) search tests for Wisdom of Reddit.

Setup (once):
    python -m pip install pytest pytest-playwright
    python -m playwright install chromium

Run against the live site:
    python -m pytest tests/ui/test_wisdomofreddit_search.py -v
Run against your local copy (PowerShell):
    $env:WOR_URL="http://localhost:6464"; python -m pytest tests/ui/test_wisdomofreddit_search.py -v
Watch the browser while it runs:
    python -m pytest tests/ui/test_wisdomofreddit_search.py -v --headed --slowmo 500
"""
import os
import re

import pytest
from playwright.sync_api import Page, expect

BASE_URL = os.environ.get("WOR_URL", "https://wisdomofreddit.com").rstrip("/")

# Selectors taken from the real page (Dec 2026)
SEARCH_BOX = "input[name='query']"
HOME_SEARCH_BUTTON = "button[type='submit']"      # "Find me some tangents!"
RESULT_CARD = "div.panel.panel-default"
RESULT_PREVIEW = "p.p_result"
RESULT_LINK = "a[href*='reddit.com/comments/']"
RESULT_SUBREDDIT = "a[href*='reddit.com/r/']"
NO_RESULTS_TEXT = "No results were found for your search term"

KEYWORDS = ["dinosaur fossil", "quit job", "construction crew", "snake theory"]
PHRASES = ['"dentist here"', '"worked at walmart"', '"won the lottery"']


def search_from_homepage(page: Page, query: str):
    page.goto(BASE_URL + "/")
    page.fill(SEARCH_BOX, query)
    page.click(HOME_SEARCH_BUTTON)
    page.wait_for_load_state("domcontentloaded")


def previews(page: Page):
    return [t.lower() for t in page.locator(RESULT_PREVIEW).all_inner_texts()]


def test_homepage_loads(page: Page):
    page.goto(BASE_URL + "/")
    expect(page).to_have_title(re.compile("Wisdom of reddit", re.I))
    expect(page.locator(SEARCH_BOX)).to_be_visible()
    expect(page.locator(HOME_SEARCH_BUTTON)).to_have_text(re.compile("Find me some tangents", re.I))


@pytest.mark.parametrize("keyword", KEYWORDS)
def test_keyword_search_returns_relevant_results(page: Page, keyword):
    search_from_homepage(page, keyword)

    # URL carries the query and the box keeps what we typed
    assert "/search?query=" in page.url
    expect(page.locator(SEARCH_BOX)).to_have_value(keyword)

    cards = page.locator(RESULT_CARD)
    count = cards.count()
    assert 1 <= count <= 25, f"Expected 1-25 results for '{keyword}', got {count}"

    # Previews show only the first ~284 characters of each comment, so the
    # keyword is often hidden further down (checked Dec 2026: 'snake theory'
    # shows a keyword in only 11 of 25 previews). So we only require that
    # SOME previews show it. Stricter check = possible future improvement.
    words = keyword.lower().split()
    hits = sum(any(w in t for w in words) for t in previews(page))
    assert hits >= 1, f"No preview contains any of {words}"


@pytest.mark.parametrize("phrase", PHRASES)
def test_exact_phrase_search(page: Page, phrase):
    search_from_homepage(page, phrase)
    texts = previews(page)
    assert texts, f"No results for {phrase}"

    # Previews are cut at ~284 characters, so the phrase may be outside them
    # (Dec 2026: '"worked at walmart"' visible in only 3 of 25 previews).
    # Require at least one preview to show the exact phrase.
    bare = phrase.strip('"').lower()
    hits = sum(bare in t for t in texts)
    print(f"{phrase}: {hits}/{len(texts)} previews show the exact phrase")
    assert hits >= 1, f"No preview contains the exact phrase {bare!r}"


def test_each_result_has_reddit_link_and_subreddit(page: Page):
    page.goto(BASE_URL + "/search?query=dinosaur+fossil")
    cards = page.locator(RESULT_CARD)
    assert cards.count() > 0
    for i in range(cards.count()):
        card = cards.nth(i)
        expect(card.locator(RESULT_LINK)).to_have_count(1)
        expect(card.locator(RESULT_SUBREDDIT)).to_have_text(re.compile(r"^/r/\w+"))


def test_no_results_message(page: Page):
    page.goto(BASE_URL + "/search?query=xqzvbnmwplk")
    expect(page.get_by_text(NO_RESULTS_TEXT)).to_be_visible()
    expect(page.locator(RESULT_CARD)).to_have_count(0)


def test_empty_search_gives_random_comments(page: Page):
    # Placeholder says "Leave empty for random comments"
    search_from_homepage(page, "")
    assert page.locator(RESULT_CARD).count() > 0


def test_html_in_query_is_not_executed(page: Page):
    page.goto(BASE_URL + "/search?query=" + "<i>zzqqxxvv</i>")
    # The query must come back as plain text in the box, not as HTML
    expect(page.locator(SEARCH_BOX)).to_have_value("<i>zzqqxxvv</i>")
    expect(page.locator("i", has_text="zzqqxxvv")).to_have_count(0)


def test_example_link_on_homepage_works(page: Page):
    page.goto(BASE_URL + "/")
    page.locator("a[href*='/search?query=']").first.click()
    page.wait_for_load_state("domcontentloaded")
    assert "/search?query=" in page.url
    assert page.locator(RESULT_CARD).count() > 0
