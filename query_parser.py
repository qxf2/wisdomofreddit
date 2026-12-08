"""
Parse what people type into the search box (#46).

Supported syntax:
    words             all of them, ranked (how strictly is up to story_search)
    "a phrase"        must appear exactly, in this order
    a OR b            either one; OR must be upper case
    -word, -"phrase"  leave out stories that contain it
    NOT word          same as -word; NOT must be upper case
    AND               allowed, but words are ANDed anyway

Filters (#48), anywhere in the query:
    subreddit:nursing, r/nursing    only this subreddit (case does not matter);
                                    several of them means any of them
    month:2025-12                   only this month
    month:2025                      only this year
    month:2024-06..2025-01          a range of months (either end may be a year)
    score:>500, score:>=500         a minimum reddit score (also <, <=)
    score:100..500                  a score range
    score:500                       exactly this score
An unknown or malformed filter (month:dec, score:lots) is searched as text.

Garbage never raises. Anything without a letter or digit is dropped, an
unclosed quote counts as plain words, and operators with nothing to act on
are ignored. A query that is only operators or punctuation parses as empty
(it may still have filters).
"""

import re
from dataclasses import dataclass, field

# Dropped from the keyword (FTS5) side of a query, never from inside a quoted
# phrase or from the text sent to vector search (#47). Common English function
# words plus filler people type when they describe a story.
STOP_WORDS = frozenset("""
a about above after again against all am an and any are as at be because been
before being below between both but by can could did do does doing down during
each few for from further had has have having he her here hers herself him
himself his how i i'd i'll i'm i've if in into is it it's its itself just me
more most my myself no nor not of off on once only or other our ours ourselves
out over own same she should so some such than that that's the their theirs
them themselves then there these they this those through to too under until up
very was we were what when where which while who whom why will with would you
your yours yourself yourselves
ever really thing things stuff like story stories time times got get getting
someone something somebody anyone one ones also even still
""".split())

_SUBREDDIT = re.compile(r'^(?:subreddit:|/?r/)([A-Za-z0-9][A-Za-z0-9_]{1,20})$', re.I)
_MONTH = re.compile(r'^month:(\d{4}(?:-\d{2})?)(?:\.\.(\d{4}(?:-\d{2})?))?$', re.I)
_SCORE = re.compile(r'^score:(?:(>=|<=|>|<)?(-?\d{1,9})|(-?\d{1,9})\.\.(-?\d{1,9}))$', re.I)
_TOKEN = re.compile(r'(-?)"([^"]*)("?)|([^\s"]+)')
_OPERATORS = {'AND', 'OR', 'NOT'}


def _has_text(text):
    "Does the text have a letter or digit? (FTS5 would find no tokens otherwise)"
    return re.search(r'[^\W_]', text) is not None


@dataclass(frozen=True)
class Term:
    text: str
    quoted: bool = False

    def fts(self):
        "The term as an FTS5 string. Quoting every term keeps punctuation from breaking the syntax."
        return '"%s"' % self.text.replace('"', '')


def _month_range(text):
    "'2025-12' -> ('2025-12', '2025-12'), '2025' -> ('2025-01', '2025-12'); None if invalid"
    year, _, month = text.partition('-')
    if month:
        return (text, text) if 1 <= int(month) <= 12 else None
    return year + '-01', year + '-12'


@dataclass
class Filters:
    "Narrow results by subreddit, month and score. Empty means no filter."
    subreddits: list = field(default_factory=list)  # any of these (lower case)
    month_from: str = None                          # 'YYYY-MM', inclusive
    month_to: str = None
    score_min: int = None                           # inclusive
    score_max: int = None

    def __bool__(self):
        return bool(self.subreddits) or any(v is not None for v in (
            self.month_from, self.month_to, self.score_min, self.score_max))

    def add(self, word):
        "Apply a filter token. Returns False if the word is not a valid filter."
        m = _SUBREDDIT.match(word)
        if m:
            if m.group(1).lower() not in self.subreddits:
                self.subreddits.append(m.group(1).lower())
            return True
        m = _MONTH.match(word)
        if m:
            first = _month_range(m.group(1))
            last = _month_range(m.group(2) or m.group(1))
            if not first or not last or first[0] > last[1]:
                return False
            self.month_from, self.month_to = first[0], last[1]
            return True
        m = _SCORE.match(word)
        if m:
            op, value, low, high = m.groups()
            if low is not None:
                low, high = int(low), int(high)
                if low > high:
                    return False
                self._score(low, high)
            else:
                value = int(value)
                self._score(*{'>': (value + 1, None), '>=': (value, None),
                              '<': (None, value - 1), '<=': (None, value),
                              None: (value, value)}[op])
            return True
        return False

    def _score(self, low, high):
        "Narrow the score range (score:>100 score:<1000 is a range)"
        if low is not None:
            self.score_min = low if self.score_min is None else max(self.score_min, low)
        if high is not None:
            self.score_max = high if self.score_max is None else min(self.score_max, high)

    def sql(self, alias='stories'):
        "(SQL condition on the stories table, params). ('1', []) when empty."
        where, params = [], []
        if self.subreddits:
            where.append('%s.subreddit COLLATE NOCASE IN (%s)'
                         % (alias, ','.join('?' * len(self.subreddits))))
            params += self.subreddits
        for column, op, value in (('month', '>=', self.month_from), ('month', '<=', self.month_to),
                                  ('score', '>=', self.score_min), ('score', '<=', self.score_max)):
            if value is not None:
                where.append('%s.%s %s ?' % (alias, column, op))
                params.append(value)
        return (' AND '.join(where) or '1'), params

    def describe(self):
        "The filters as strings, e.g. {'subreddit': 'nursing', 'month': '2025-12', 'score': '>=500'}"
        out = {}
        if self.subreddits:
            out['subreddit'] = ','.join(self.subreddits)
        if self.month_from or self.month_to:
            out['month'] = (self.month_from if self.month_from == self.month_to
                            else '%s..%s' % (self.month_from, self.month_to))
        low, high = self.score_min, self.score_max
        if low is not None and high is not None:
            out['score'] = str(low) if low == high else '%d..%d' % (low, high)
        elif low is not None:
            out['score'] = '>=%d' % low
        elif high is not None:
            out['score'] = '<=%d' % high
        return out


def is_filter(word):
    "Is this word a valid filter?"
    return Filters().add(word)


_FILTER_KINDS = {'subreddit': _SUBREDDIT, 'month': _MONTH, 'score': _SCORE}


def without_filters(text, kinds=('subreddit', 'month', 'score')):
    "The query text without its filters of these kinds (all kinds by default)"
    patterns = [_FILTER_KINDS[k] for k in kinds]
    return ' '.join(w for w in text.split() if not any(p.match(w) for p in patterns))


def filter_words(subreddit='', month='', score=''):
    """Filter words to add to a query, from a filter form: subreddit is one or
    more names (comma or space separated, with or without r/), month a value
    like 2025-12 or 2024-01..2025-06, score like >=500 or 100..500. Blank
    values add nothing; values that are not valid filters are dropped."""
    words = []
    for name in re.split(r'[\s,]+', subreddit or ''):
        name = re.sub(r'^/?r/', '', name.strip(), flags=re.I)
        if name and is_filter('r/' + name):
            words.append('r/' + name)
    for word in ('month:' + (month or '').strip(), 'score:' + (score or '').strip()):
        if not word.endswith(':') and is_filter(word):
            words.append(word)
    return words


def with_subreddit(text, subreddit):
    "The query text with any subreddit filter replaced by subreddit:<name>"
    words = [w for w in text.split() if not _SUBREDDIT.match(w)]
    return ' '.join(words + ['subreddit:' + subreddit])


@dataclass
class Query:
    clauses: list = field(default_factory=list)    # AND of clauses; each clause is an OR of Terms
    excluded: list = field(default_factory=list)   # Terms a result must not contain
    text: str = ''                                 # what was typed
    operators: bool = False                        # did it use AND, OR or NOT?
    filters: Filters = field(default_factory=Filters)

    @property
    def empty(self):
        return not self.clauses

    @property
    def has_phrase(self):
        return any(t.quoted for clause in self.clauses for t in clause)

    @property
    def phrases(self):
        return [t.text for clause in self.clauses for t in clause if t.quoted]

    @property
    def words(self):
        return [t.text for clause in self.clauses for t in clause if not t.quoted]

    def required_clauses(self):
        "The clauses with a quoted phrase: every result must match these"
        return [c for c in self.clauses if any(t.quoted for t in c)]

    def without_stop_words(self):
        """The query for the keyword side: unquoted stop words dropped, phrases
        and exclusions kept. Returns the query unchanged if nothing would be left."""
        clauses = []
        for clause in self.clauses:
            kept = [t for t in clause if t.quoted or t.text.lower() not in STOP_WORDS]
            if kept:
                clauses.append(kept)
        if not clauses or len(clauses) == len(self.clauses) and all(
                len(a) == len(b) for a, b in zip(clauses, self.clauses)):
            return self
        return Query(clauses=clauses, excluded=list(self.excluded), text=self.text,
                     operators=self.operators, filters=self.filters)

    def fts_any(self):
        "FTS5 query matching any searched term, minus the exclusions"
        terms = [t for clause in self.clauses for t in clause]
        return self.fts([terms]) if terms else ''

    def fts(self, clauses=None):
        """FTS5 query for the given clauses (default all) minus the exclusions.
        Empty string when there is nothing to match."""
        clauses = self.clauses if clauses is None else clauses
        if not clauses:
            return ''
        parts = []
        for clause in clauses:
            if len(clause) == 1:
                parts.append(clause[0].fts())
            else:
                parts.append('(%s)' % ' OR '.join(t.fts() for t in clause))
        match = ' AND '.join(parts)
        if self.excluded:
            if len(parts) > 1:
                match = '(%s)' % match
            match = '%s NOT (%s)' % (match, self.fts_excluded())
        return match

    def fts_required(self):
        "FTS5 query for just the phrase clauses, minus the exclusions"
        return self.fts(self.required_clauses())

    def fts_excluded(self):
        "FTS5 query matching any excluded term"
        return ' OR '.join(t.fts() for t in self.excluded)

    @property
    def plain(self):
        "Only words: no quotes, exclusions, operators or filters"
        return not (self.has_phrase or self.excluded or self.operators or self.filters)

    def describe(self):
        """The parsed query as plain data (for the JSON API): words and phrases
        that must match, groups joined by OR, and what is excluded"""
        return {'words': [c[0].text for c in self.clauses if len(c) == 1 and not c[0].quoted],
                'phrases': [c[0].text for c in self.clauses if len(c) == 1 and c[0].quoted],
                'any_of': [[t.text for t in c] for c in self.clauses if len(c) > 1],
                'excluded': [t.text for t in self.excluded],
                'filters': self.filters.describe()}

    def vector_text(self):
        """The text to embed. Plain queries are embedded as typed (so an emoji or
        a sentence keeps its meaning); otherwise every searched term, without
        quotes, operators or exclusions."""
        if self.plain and not self.empty:
            return ' '.join(self.text.split())
        return ' '.join(t.text for clause in self.clauses for t in clause)


def _tokens(text):
    "Yield ('op', name), ('filter', word), ('term', Term) or ('exclude', Term)"
    for minus, inner, closed, word in _TOKEN.findall(text):
        if not word and not closed:
            # an unclosed quote: its words are plain words
            for w in inner.split():
                if _has_text(w):
                    yield 'term', Term(w)
            continue
        if not word:
            if _has_text(inner):
                yield ('exclude' if minus else 'term'), Term(' '.join(inner.split()), quoted=True)
            continue
        if word in _OPERATORS:
            yield 'op', word
        elif is_filter(word):
            yield 'filter', word
        elif word.startswith('-') and _has_text(word):
            yield 'exclude', Term(word.lstrip('-'))
        elif _has_text(word):
            yield 'term', Term(word)


def parse_query(text):
    "Parse search box input into a Query. Never raises."
    query = Query()
    if not isinstance(text, str):
        return query
    query.text = text
    pending_or = pending_not = False
    for kind, value in _tokens(text):
        if kind == 'filter':
            query.filters.add(value)
            pending_or = pending_not = False
            continue
        if kind == 'op':
            query.operators = True
            if value == 'OR':
                pending_or, pending_not = bool(query.clauses), False
            elif value == 'NOT':
                pending_or, pending_not = False, True
            continue
        if kind == 'exclude' or pending_not:
            if value not in query.excluded:
                query.excluded.append(value)
        elif pending_or:
            if value not in query.clauses[-1]:
                query.clauses[-1].append(value)
        elif [value] not in query.clauses:
            query.clauses.append([value])
        pending_or = pending_not = False
    return query
