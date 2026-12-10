"""
Unit tests for query_parser.py, the search box syntax (#46).

Run from the repo root:
    python -m unittest discover tests
"""

import unittest

from query_parser import Term, parse_query, with_subreddit


def shape(text):
    "A query as (clauses, excluded) with each term as text, quoted ones in quotes"
    def show(t):
        return '"%s"' % t.text if t.quoted else t.text
    q = parse_query(text)
    return [[show(t) for t in clause] for clause in q.clauses], [show(t) for t in q.excluded]


class SyntaxTest(unittest.TestCase):

    def test_words(self):
        self.assertEqual(shape('worst job interview'), ([['worst'], ['job'], ['interview']], []))

    def test_phrases(self):
        self.assertEqual(shape('"night shift" nurse'), ([['"night shift"'], ['nurse']], []))
        self.assertEqual(shape('"  extra   spaces "'), ([['"extra spaces"']], []))
        self.assertEqual(shape('abc"def"'), ([['abc'], ['"def"']], []))

    def test_minus_excludes(self):
        self.assertEqual(shape('dentist -kids'), ([['dentist']], ['kids']))
        self.assertEqual(shape('vodka -"in soviet russia"'), ([['vodka']], ['"in soviet russia"']))
        self.assertEqual(shape('dentist --kids'), ([['dentist']], ['kids']))

    def test_hyphenated_words_are_not_exclusions(self):
        self.assertEqual(shape('ex-cia ex-boyfriend'), ([['ex-cia'], ['ex-boyfriend']], []))

    def test_not_excludes(self):
        self.assertEqual(shape('chess NOT tournament'), ([['chess']], ['tournament']))
        self.assertEqual(shape('chess NOT "world cup"'), ([['chess']], ['"world cup"']))
        self.assertEqual(shape('chess not tournament'), ([['chess'], ['not'], ['tournament']], []))

    def test_or_groups(self):
        self.assertEqual(shape('dog OR cat rescue'), ([['dog', 'cat'], ['rescue']], []))
        self.assertEqual(shape('a OR b OR "c d"'), ([['a', 'b', '"c d"']], []))
        self.assertEqual(shape('dog or cat'), ([['dog'], ['or'], ['cat']], []))

    def test_and_is_accepted(self):
        self.assertEqual(shape('dog AND cat'), ([['dog'], ['cat']], []))

    def test_properties(self):
        q = parse_query('"first job" boss -retail')
        self.assertTrue(q.has_phrase)
        self.assertEqual(q.phrases, ['first job'])
        self.assertEqual(q.words, ['boss'])
        self.assertEqual(q.excluded, [Term('retail')])
        self.assertFalse(q.plain)
        self.assertTrue(parse_query('worst job interview').plain)
        self.assertFalse(parse_query('dog OR cat').plain)

    def test_fts(self):
        self.assertEqual(parse_query('"first job" boss -retail').fts(),
                         '("first job" AND "boss") NOT ("retail")')
        self.assertEqual(parse_query('"first job" boss -retail').fts_required(),
                         '"first job" NOT ("retail")')
        self.assertEqual(parse_query('dog OR cat rescue').fts(), '("dog" OR "cat") AND "rescue"')
        self.assertEqual(parse_query('a -b -"c d"').fts_excluded(), '"b" OR "c d"')

    def test_vector_text(self):
        self.assertEqual(parse_query('  worst   job ever ').vector_text(), 'worst job ever')
        self.assertEqual(parse_query('🐶 my dog').vector_text(), '🐶 my dog')
        self.assertEqual(parse_query('"night shift" nurse -kids').vector_text(), 'night shift nurse')
        self.assertEqual(parse_query('dog OR cat').vector_text(), 'dog cat')


class StopWordTest(unittest.TestCase):

    def keyword_shape(self, text):
        q = parse_query(text).without_stop_words()
        return [[('"%s"' % t.text) if t.quoted else t.text for t in c] for c in q.clauses]

    def test_dropped_outside_quotes(self):
        self.assertEqual(self.keyword_shape('the moment I knew my marriage was over'),
                         [['moment'], ['knew'], ['marriage']])
        self.assertEqual(self.keyword_shape('"in soviet russia" what a joke'),
                         [['"in soviet russia"'], ['joke']])

    def test_names_and_terms_are_kept(self):
        self.assertEqual(self.keyword_shape('harry potter'), [['harry'], ['potter']])
        self.assertEqual(self.keyword_shape('kasparov'), [['kasparov']])

    def test_case_insensitive_and_inside_or_groups(self):
        self.assertEqual(self.keyword_shape('The dog OR Cat'), [['dog', 'Cat']])
        self.assertEqual(self.keyword_shape('dog OR the rescue'), [['dog'], ['rescue']])

    def test_all_stop_words_keeps_the_query(self):
        q = parse_query('what a')
        self.assertIs(q.without_stop_words(), q)
        q = parse_query('worst job')
        self.assertIs(q.without_stop_words(), q)

    def test_exclusions_and_vector_text_are_untouched(self):
        q = parse_query('the dog -the').without_stop_words()
        self.assertEqual([t.text for t in q.excluded], ['the'])
        self.assertEqual(parse_query('the moment I knew').vector_text(), 'the moment I knew')

    def test_fts_any(self):
        self.assertEqual(parse_query('dog cat -kids').fts_any(), '("dog" OR "cat") NOT ("kids")')
        self.assertEqual(parse_query('').fts_any(), '')


class AwkwardInputTest(unittest.TestCase):
    "Garbage never raises: it becomes an empty query or plain words"

    def test_empty_queries(self):
        for text in ['', '   ', '"', '""', '" "', '*', ';;;', 'NOT', 'AND OR', 'OR', '-', '- -',
                     '"*"', '🐶', '___', '-kids', 'NOT kids', None, 42]:
            with self.subTest(text=text):
                q = parse_query(text)
                self.assertTrue(q.empty)
                self.assertEqual(q.fts(), '')

    def test_unclosed_quote_is_plain_words(self):
        self.assertEqual(shape('"unbalanced quote'), ([['unbalanced'], ['quote']], []))
        self.assertEqual(shape('"closed" "open'), ([['"closed"'], ['open']], []))
        self.assertEqual(shape('-"open phrase'), ([['open'], ['phrase']], []))

    def test_dangling_and_doubled_operators(self):
        self.assertEqual(shape('OR cats'), ([['cats']], []))
        self.assertEqual(shape('cats OR'), ([['cats']], []))
        self.assertEqual(shape('cats NOT'), ([['cats']], []))
        self.assertEqual(shape('cats NOT OR dogs'), ([['cats', 'dogs']], []))
        self.assertEqual(shape('cats OR NOT dogs'), ([['cats']], ['dogs']))
        self.assertEqual(shape('cats OR -dogs'), ([['cats']], ['dogs']))

    def test_punctuation_is_kept_inside_terms(self):
        self.assertEqual(shape('tl;dr C++'), ([['tl;dr'], ['C++']], []))
        self.assertEqual(parse_query('tl;dr').fts(), '"tl;dr"')
        self.assertEqual(parse_query('say "hi" -"x"').fts(), '("say" AND "hi") NOT ("x")')

    def test_duplicates_are_dropped(self):
        self.assertEqual(shape('dog dog OR dog -cat -cat'), ([['dog']], ['cat']))

    def test_long_paste(self):
        text = ' '.join(['word%d' % i for i in range(300)]) + ' "unclosed'
        q = parse_query(text)
        self.assertEqual(len(q.clauses), 301)
        self.assertTrue(q.plain)


class FilterTest(unittest.TestCase):
    "subreddit:, month: and score: filters (#48)"

    def filters(self, text):
        return parse_query(text).filters.describe()

    def test_subreddit(self):
        q = parse_query('night shift subreddit:Nursing')
        self.assertEqual(q.words, ['night', 'shift'])
        self.assertEqual(q.filters.subreddits, ['nursing'])
        for text in ['r/nursing', '/r/nursing', 'R/Nursing', 'SUBREDDIT:nursing']:
            self.assertEqual(self.filters(text), {'subreddit': 'nursing'}, text)
        self.assertEqual(self.filters('r/nursing subreddit:medicine r/nursing'),
                         {'subreddit': 'nursing,medicine'})

    def test_month(self):
        self.assertEqual(self.filters('month:2025-12'), {'month': '2025-12'})
        self.assertEqual(self.filters('month:2025'), {'month': '2025-01..2025-12'})
        self.assertEqual(self.filters('month:2024-06..2025-01'), {'month': '2024-06..2025-01'})
        self.assertEqual(self.filters('month:2010..2012'), {'month': '2010-01..2012-12'})
        self.assertEqual(self.filters('month:2025-01 month:2024-02'), {'month': '2024-02'})  # last wins

    def test_score(self):
        self.assertEqual(self.filters('score:>500'), {'score': '>=501'})
        self.assertEqual(self.filters('score:>=500'), {'score': '>=500'})
        self.assertEqual(self.filters('score:<100'), {'score': '<=99'})
        self.assertEqual(self.filters('score:100..500'), {'score': '100..500'})
        self.assertEqual(self.filters('score:42'), {'score': '42'})
        self.assertEqual(self.filters('score:>100 score:<=1000'), {'score': '101..1000'})

    def test_malformed_filters_are_plain_words(self):
        for text in ['month:dec', 'month:2025-13', 'month:2025-06..2025-01', 'score:lots',
                     'score:>', 'score:500..100', 'subreddit:', 'subreddit:a', 'r/x!', 'colour:red']:
            q = parse_query(text)
            self.assertFalse(q.filters, text)
            self.assertEqual(q.words, [text], text)

    def test_filters_are_not_searched_or_embedded(self):
        q = parse_query('my dad subreddit:AskReddit score:>10')
        self.assertFalse(q.empty)
        self.assertFalse(q.plain)
        self.assertEqual(q.fts(), '"my" AND "dad"')
        self.assertEqual(q.vector_text(), 'my dad')

    def test_filter_only_query_is_empty_but_filtered(self):
        q = parse_query('subreddit:nursing')
        self.assertTrue(q.empty)
        self.assertTrue(q.filters)
        self.assertFalse(parse_query('dad').filters)

    def test_filter_after_or_does_not_join_the_group(self):
        q = parse_query('cats OR r/dogs rescue')
        self.assertEqual(q.clauses, [[Term('cats')], [Term('rescue')]])
        self.assertEqual(q.filters.subreddits, ['dogs'])

    def test_filters_survive_stop_word_removal(self):
        q = parse_query('the dog r/pets').without_stop_words()
        self.assertEqual(q.filters.subreddits, ['pets'])

    def test_sql(self):
        where, params = parse_query('r/a1 r/b2 month:2025 score:>=5').filters.sql('s')
        self.assertEqual(where, 's.subreddit COLLATE NOCASE IN (?,?) AND s.month >= ? '
                                'AND s.month <= ? AND s.score >= ?')
        self.assertEqual(params, ['a1', 'b2', '2025-01', '2025-12', 5])
        self.assertEqual(parse_query('dad').filters.sql(), ('1', []))

    def test_with_subreddit(self):
        self.assertEqual(with_subreddit('"night shift" nurse r/medicine', 'nursing'),
                         '"night shift" nurse subreddit:nursing')
        self.assertEqual(with_subreddit('dad', 'AskReddit'), 'dad subreddit:AskReddit')


if __name__ == '__main__':
    unittest.main()
