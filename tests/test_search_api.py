"""
Tests for the JSON search API (search_api.py, #57). They build a tiny search
index in a temp folder (keyword search only), so no real data is needed.

Run from the repo root:
    python -m unittest discover tests
"""

import os
import shutil
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('WOR_LOG_FILE', os.path.join(tempfile.mkdtemp(), 'test.log'))

from fastapi.testclient import TestClient

import search_api
import story_search
import wisdomofreddit
from test_story_search import STORIES, make_comments_db

# 12 more stories about a storm, for paging
STORMS = [('s%02d' % i, 't3_s%02d' % i, 40 + i, 'The storm number %d flooded our street. ' % i * 3,
           'weather', 't3_s%02d' % i, 1764600000 + i, 0.9, 3) for i in range(12)]


class SearchApiTest(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        comments_db = make_comments_db(os.path.join(self.tmp, 'comments.db'), STORIES + STORMS)
        search_dir = os.path.join(self.tmp, 'search')
        story_search.add_stories(story_search.connect(search_dir), comments_db)
        patcher = mock.patch.object(wisdomofreddit, 'SEARCH_DIR', search_dir)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.client = TestClient(wisdomofreddit.app)

    def search(self, **params):
        return self.client.get('/api/search', params=params)

    def test_normal_query(self):
        response = self.search(q='chess')
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data['total'], 1)
        self.assertEqual((data['page'], data['per_page'], data['pages']), (1, 10, 1))
        self.assertFalse(data['related'])
        story = data['results'][0]
        self.assertEqual(story, {
            'id': 'c1', 'snippet': 'My grandfather taught me chess with a broken board.',
            'subreddit': 'chess', 'month': '2025-12', 'score': 120, 'created_utc': 1764547200,
            'permalink': 'https://www.reddit.com/comments/abc/x/c1'})

    def test_query_comes_back_parsed(self):
        data = self.search(q='"broken board" chess OR checkers -engines NOT dull').json()
        self.assertEqual(data['query'], {
            'text': '"broken board" chess OR checkers -engines NOT dull', 'words': [],
            'phrases': ['broken board'], 'any_of': [['chess', 'checkers']],
            'excluded': ['engines', 'dull'], 'filters': {}})
        self.assertEqual([r['id'] for r in data['results']], ['c1'])

    def test_exclusion_narrows_the_results(self):
        self.assertEqual(self.search(q='storm').json()['total'], 13)
        data = self.search(q='storm -lighthouse').json()
        self.assertEqual(data['total'], 12)
        self.assertNotIn('c2', [r['id'] for r in data['results']])

    def test_filtered_query(self):
        data = self.search(q='storm subreddit:Weather score:>=48').json()
        self.assertEqual(data['query']['filters'], {'subreddit': 'weather', 'score': '>=48'})
        self.assertEqual(data['query']['words'], ['storm'])
        self.assertEqual(sorted(r['id'] for r in data['results']), ['s08', 's09', 's10', 's11'])
        self.assertTrue(all(r['subreddit'] == 'weather' for r in data['results']))
        self.assertEqual(self.search(q='storm r/AskReddit').json()['total'], 1)
        self.assertEqual(self.search(q='storm month:2025-11').json()['total'], 0)

    def test_filter_only_query_lists_top_scored(self):
        response = self.search(q='r/chess')
        self.assertEqual(response.status_code, 200)
        self.assertEqual([r['id'] for r in response.json()['results']], ['c1'])

    def test_paging(self):
        first = self.search(q='storm', per_page=5).json()
        self.assertEqual((first['total'], first['pages'], len(first['results'])), (13, 3, 5))
        last = self.search(q='storm', per_page=5, page=3).json()
        self.assertEqual(len(last['results']), 3)
        everything = self.search(q='storm', per_page=50).json()['results']
        pages = [r for page in (1, 2, 3)
                 for r in self.search(q='storm', per_page=5, page=page).json()['results']]
        self.assertEqual(pages, everything)
        beyond = self.search(q='storm', per_page=5, page=9).json()
        self.assertEqual((beyond['total'], beyond['results']), (13, []))

    def test_no_results_is_not_an_error(self):
        data = self.search(q='zebra').json()
        self.assertEqual((data['total'], data['pages'], data['results']), (0, 0, []))

    def test_empty_queries_are_400_with_a_message(self):
        for q in ['', '   ', '!!!', 'NOT', '-']:
            with self.subTest(q=q):
                response = self.search(q=q)
                self.assertEqual(response.status_code, 400)
                self.assertIn('no words to search for', response.json()['detail'])

    def test_bad_parameters_are_422_with_a_readable_message(self):
        response = self.client.get('/api/search')
        self.assertEqual(response.status_code, 422)
        self.assertEqual(response.json(), {'detail': 'q: Field required'})
        response = self.search(q='chess', per_page=500)
        self.assertEqual(response.status_code, 422)
        self.assertIn('per_page: Input should be less than or equal to 50',
                      response.json()['detail'])
        self.assertEqual(self.search(q='chess', page=0).status_code, 422)
        self.assertEqual(self.search(q='x' * 501).status_code, 422)

    def test_search_failure_is_503(self):
        with mock.patch.object(story_search, 'search', side_effect=RuntimeError('boom')):
            response = self.search(q='chess')
        self.assertEqual(response.status_code, 503)
        self.assertIn('not available', response.json()['detail'])

    def test_story_endpoint(self):
        story = self.client.get('/api/stories/c2').json()
        self.assertEqual(story['body'], 'A lighthouse keeper told me about the storm of 1987.')
        self.assertEqual(story['subreddit'], 'AskReddit')
        response = self.client.get('/api/stories/c4')     # not a story, so not indexed
        self.assertEqual(response.status_code, 404)
        self.assertIn("No story with id 'c4'", response.json()['detail'])

    def test_html_pages_keep_the_default_errors(self):
        self.assertEqual(self.client.post('/api-tutorial-redirect').status_code, 422)

    def test_api_is_in_the_docs(self):
        paths = self.client.get('/openapi.json').json()['paths']
        self.assertIn('/api/search', paths)
        self.assertIn('/api/stories/{story_id}', paths)


class SnippetInResultsTest(unittest.TestCase):

    def test_results_show_the_match(self):
        body = 'filler ' * 100 + 'my zebra ran away. ' + 'more ' * 100
        with mock.patch.object(story_search, 'search', return_value=[dict(
                id='z1', comment=body, subreddit='zoo', month='2025-12', score=50,
                created_utc=1764547200, url='https://www.reddit.com/comments/a/x/z1')]):
            data = TestClient(wisdomofreddit.app).get('/api/search', params={'q': 'zebra'}).json()
        self.assertIn('my zebra ran away', data['results'][0]['snippet'])


class SnippetTest(unittest.TestCase):

    def test_short_text_is_kept_on_one_line(self):
        self.assertEqual(search_api.snippet('a\n\nb  c'), 'a b c')

    def test_long_text_is_cut_at_a_word(self):
        text = 'word ' * 100
        cut = search_api.snippet(text, chars=22)
        self.assertEqual(cut, 'word word word word…')

    def test_markdown_and_entities_are_removed(self):
        self.assertEqual(search_api.snippet('Get a *union shop*!\n\n&gt; **quoted** [link](https://x.y) &amp; more'),
                         'Get a union shop! quoted link & more')

    def test_one_long_word_is_cut_anyway(self):
        self.assertEqual(search_api.snippet('x' * 50, chars=10), 'x' * 10 + '…')

    def test_snippet_shows_a_phrase_from_deep_in_the_story(self):
        text = 'filler ' * 100 + 'then I worked at Walmart for years. ' + 'more ' * 100
        cut = search_api.snippet(text, terms=['worked at walmart'])
        self.assertIn('worked at Walmart', cut)
        self.assertTrue(cut.startswith('…filler') and cut.endswith('…'))
        self.assertLessEqual(len(cut), search_api.SNIPPET_CHARS + 2)

    def test_snippet_shows_as_many_words_as_possible(self):
        text = 'a job. ' + 'filler ' * 100 + 'I quit both jobs that day. ' + 'more ' * 100
        self.assertIn('quit both jobs', search_api.snippet(text, terms=['quit', 'job']))

    def test_snippet_starts_at_the_beginning_when_that_is_as_good(self):
        text = 'My dad left. ' + 'filler ' * 100 + 'My dad came back.'
        self.assertTrue(search_api.snippet(text, terms=['dad']).startswith('My dad left.'))
        self.assertTrue(search_api.snippet(text, terms=['zebra']).startswith('My dad left.'))

    def test_snippet_at_the_end_of_the_story(self):
        text = 'filler ' * 100 + 'the end (dentist)'
        self.assertTrue(search_api.snippet(text, terms=['dentist']).endswith('the end (dentist)'))


if __name__ == '__main__':
    unittest.main()
