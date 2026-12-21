"""
The JSON search API (#57), used by the new UI (#59) and open to outside tools.

    GET /api/search?q=...&page=1&per_page=10   a page of stories for a query
    GET /api/stories/{id}                      one story in full

The query syntax is the search box's (query_parser): words, "phrases",
-exclusions, OR, NOT, and the filters subreddit:, month: and score: (#48). FastAPI documents both endpoints at /docs.
"""

import logging
import math
import re

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

import story_search
import story_text
from query_parser import parse_query

MAX_RESULTS = 100     # stories ranked per query; fusing two lists of 25 gives at most 50
MAX_PER_PAGE = 50
SNIPPET_CHARS = 300
SNIPPET_LEAD = 60     # characters shown before the first match
MAX_QUERY_CHARS = 500

logger = logging.getLogger('wisdomofreddit')
router = APIRouter(prefix='/api', tags=['search API'])


class ParsedQuery(BaseModel):
    text: str = Field(description='The query as typed')
    words: list[str] = Field(description='Words a story should contain (stop words are '
                                         'still searched by meaning)')
    phrases: list[str] = Field(description='"Quoted phrases" a story must contain exactly')
    any_of: list[list[str]] = Field(description='Groups joined by OR: a story needs one of each')
    excluded: list[str] = Field(description='Words and phrases a story must not contain')
    filters: dict[str, str] = Field(default_factory=dict,
                                    description='Filters as given, normalised: subreddit '
                                                '(comma separated), month (YYYY-MM or a range '
                                                'YYYY-MM..YYYY-MM), score (>=N, <=N, N or N..M)')


class Story(BaseModel):
    id: str = Field(description='The reddit comment id')
    snippet: str = Field(description='The part of the story that shows the searched '
                                     'words, or its start, cut at a word')
    subreddit: str
    month: str = Field(description='YYYY-MM the comment was posted')
    score: int = Field(description='Reddit score (upvotes minus downvotes)')
    created_utc: int = Field(description='When it was posted, seconds since 1970 (UTC)')
    permalink: str = Field(description='The comment on reddit')


class FullStory(Story):
    body: str = Field(description='The whole comment, as markdown')


class SearchResponse(BaseModel):
    query: ParsedQuery
    total: int = Field(description='Stories found, up to %d' % MAX_RESULTS)
    page: int
    per_page: int
    pages: int
    related: bool = Field(description='True when nothing matched a quoted phrase exactly and '
                                      'these are related stories instead')
    results: list[Story]


class Error(BaseModel):
    detail: str


def _term_pattern(term):
    """Regex for a searched word or phrase. Common endings are allowed, because
    the index matches them too: job finds jobs, "worked at" finds "working at"."""
    parts = []
    for word in re.findall(r'\w+', term):
        stem = re.sub(r'(ing|ed|es|s|e)$', '', word) if len(word) > 4 else word
        parts.append(re.escape(stem) + r'(?:e|s|es|ed|ing)?')
    return re.compile(r'\b' + r'\W+'.join(parts) + r'\b', re.IGNORECASE) if parts else None


def _best_start(text, terms, chars):
    """Where the snippet should start, so that it shows as many of the searched
    terms as possible. 0 (the start of the story) wins when it is as good."""
    found = []    # (position, end, term) of every match
    for term in terms:
        pattern = _term_pattern(term)
        if pattern:
            found += [(m.start(), m.end(), term) for m in pattern.finditer(text)]
    best, best_count = 0, len({term for _, end, term in found if end <= chars})
    for position, _, _ in sorted(found):
        start = max(0, position - SNIPPET_LEAD)
        start = text.rfind(' ', 0, start) + 1 if start else 0    # don't cut a word
        count = len({term for a, b, term in found if start <= a and b <= start + chars})
        if count > best_count:
            best, best_count = start, count
    return best


def snippet(text, chars=SNIPPET_CHARS, terms=()):
    """About `chars` characters of text as plain text on one line (no markdown),
    cut at words: the part that shows the searched terms (#80), or the start."""
    text = story_text.to_plain(text)
    if len(text) <= chars:
        return text
    start = _best_start(text, terms, chars)
    before, text = ('…' if start else ''), text[start:]
    if len(text) <= chars:
        return before + text
    cut = text[:chars + 1]
    cut = cut[:cut.rfind(' ')] if ' ' in cut else cut[:chars]
    return before + re.sub(r'[\s,;:.-]+$', '', cut) + '…'


def snippet_terms(parsed):
    "What to look for in the snippets: the phrases and words searched, without stop words"
    return [term.text for clause in parsed.without_stop_words().clauses for term in clause]


def to_story(result, full=False, terms=()):
    fields = dict(id=result['id'], snippet=snippet(result['comment'], terms=terms),
                  subreddit=result['subreddit'] or '', month=result['month'] or '',
                  score=result['score'] or 0, created_utc=int(result['created_utc'] or 0),
                  permalink=result['url'])
    return FullStory(body=result['comment'] or '', **fields) if full else Story(**fields)


def search_dir():
    "Read at call time, so tests (and WOR_SEARCH_DIR) can point it elsewhere"
    import wisdomofreddit
    return wisdomofreddit.SEARCH_DIR


@router.get('/search', response_model=SearchResponse,
            responses={400: {'model': Error, 'description': 'The query has nothing to search for'},
                       422: {'model': Error, 'description': 'A parameter is missing or out of range'},
                       503: {'model': Error, 'description': 'Search is not available'}})
def api_search(q: str = Query(..., max_length=MAX_QUERY_CHARS,
                              description='The query, e.g. `"night shift" nurse -doctor`'),
               page: int = Query(1, ge=1, le=1000),
               per_page: int = Query(10, ge=1, le=MAX_PER_PAGE)):
    "Search stories. Results are ranked best first; page through them with page and per_page."
    parsed = parse_query(q)
    if parsed.empty and not parsed.filters:
        raise HTTPException(400, 'The query has no words to search for. Try a word or a '
                                 '"quoted phrase".')
    try:
        results = story_search.search(q, limit=MAX_RESULTS, search_dir=search_dir())
    except Exception:
        logger.exception('API search failed for query=%r', q)
        raise HTTPException(503, 'Search is not available right now. Please try again later.')
    logger.info('API search query=%r results=%d page=%d', q, len(results), page)
    start = (page - 1) * per_page
    terms = snippet_terms(parsed)
    return SearchResponse(
        query=ParsedQuery(text=q, **parsed.describe()),
        total=len(results), page=page, per_page=per_page,
        pages=math.ceil(len(results) / per_page),
        related=bool(getattr(results, 'related', False)),
        results=[to_story(r, terms=terms) for r in results[start:start + per_page]])


@router.get('/stories/{story_id}', response_model=FullStory,
            responses={404: {'model': Error, 'description': 'No story with this id'},
                       422: {'model': Error, 'description': 'A parameter is missing or out of range'}})
def api_story(story_id: str):
    "One story in full"
    result = story_search.get_story(story_id, search_dir=search_dir())
    if result is None:
        raise HTTPException(404, 'No story with id %r.' % story_id)
    return to_story(result, full=True)
