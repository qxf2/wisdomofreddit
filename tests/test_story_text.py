"""
Tests for story_text.py: comment markdown to safe HTML and to plain text (#59).

Run from the repo root:
    python -m unittest discover tests
"""

import unittest

import story_text


class ToHtmlTest(unittest.TestCase):

    def test_paragraphs_and_line_breaks(self):
        self.assertEqual(story_text.to_html('One\ntwo\n\nThree'), '<p>One<br>\ntwo</p>\n<p>Three</p>')

    def test_entities_from_the_dump_are_decoded_once(self):
        self.assertEqual(story_text.to_html('Tom &amp; Jerry &lt;3'), '<p>Tom &amp; Jerry &lt;3</p>')

    def test_html_is_escaped(self):
        html = story_text.to_html('<script>alert(1)</script> <b onclick="x">hi</b>')
        self.assertNotIn('<script>', html)
        self.assertNotIn('<b ', html)
        self.assertIn('&lt;script&gt;', html)

    def test_only_http_links_become_links(self):
        html = story_text.to_html('[ok](https://example.com/a_b) [bad](javascript:alert(1))')
        self.assertIn('<a href="https://example.com/a_b" rel="nofollow noopener">ok</a>', html)
        self.assertNotIn('href="javascript', html)
        html = story_text.to_html('[x](https://e.com/"onmouseover="alert(1))')
        self.assertNotIn('" onmouseover', html.replace('&quot;', '"').replace('"onmouseover', ''))

    def test_inline_styles(self):
        self.assertEqual(story_text.to_html('**b** *i* ~~s~~ `c` ^(up) snake_case_name'),
                         '<p><strong>b</strong> <em>i</em> <del>s</del> <code>c</code> '
                         '<sup>up</sup> snake_case_name</p>')

    def test_quotes_lists_headings_rules(self):
        self.assertEqual(story_text.to_html('&gt; quoted\n&gt; more'),
                         '<blockquote><p>quoted<br>\nmore</p></blockquote>')
        self.assertEqual(story_text.to_html('* a\n* b\ncontinued'), '<ul><li>a</li><li>b continued</li></ul>')
        self.assertEqual(story_text.to_html('1. a\n2. b'), '<ol><li>a</li><li>b</li></ol>')
        self.assertEqual(story_text.to_html('# Title'), '<p><strong>Title</strong></p>')
        self.assertEqual(story_text.to_html('---'), '<hr>')

    def test_empty(self):
        self.assertEqual(story_text.to_html(''), '')
        self.assertEqual(story_text.to_html(None), '')


class ToPlainTest(unittest.TestCase):

    def test_markdown_is_removed(self):
        self.assertEqual(story_text.to_plain('# Head\n* one\n2. two\n&gt; **q** [l](https://x.y)'),
                         'Head one two q l')

    def test_title_is_the_first_words(self):
        self.assertEqual(story_text.title('One two three, four five', words=3), 'One two three…')
        self.assertEqual(story_text.title('Short one.', words=3), 'Short one.')


if __name__ == '__main__':
    unittest.main()
