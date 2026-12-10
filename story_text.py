"""
Turn a reddit comment (markdown, with HTML entities as the dumps store them)
into safe HTML for the story page, or into plain text for snippets (#59).

Only the markdown reddit comments commonly use is handled: paragraphs,
line breaks, > quotes, - and 1. lists, # headings, **bold**, *italic*,
~~strike~~, `code`, [links](https://...) and ^superscript. Everything is
HTML-escaped first, and only http(s) links become <a> tags, so a comment
cannot inject markup or javascript: links.
"""

import html
import re

_LINK = re.compile(r'\[([^\]\n]+)\]\((https?://[^)\s]+)\)')
_INLINE = [
    (re.compile(r'`([^`\n]+)`'), r'<code>\1</code>'),
    (re.compile(r'\*\*(?=\S)(.+?)(?<=\S)\*\*'), r'<strong>\1</strong>'),
    (re.compile(r'__(?=\S)(.+?)(?<=\S)__'), r'<strong>\1</strong>'),
    (re.compile(r'(?<![\w*])\*(?=\S)(.+?)(?<=\S)\*(?![\w*])'), r'<em>\1</em>'),
    (re.compile(r'(?<![\w_])_(?=\S)(.+?)(?<=\S)_(?![\w_])'), r'<em>\1</em>'),
    (re.compile(r'~~(?=\S)(.+?)(?<=\S)~~'), r'<del>\1</del>'),
    (re.compile(r'\^\(([^)\n]+)\)'), r'<sup>\1</sup>'),
    (re.compile(r'\^(\w+)'), r'<sup>\1</sup>'),
]
_BULLET = re.compile(r'^\s*[-*+]\s+')
_NUMBER = re.compile(r'^\s*\d+[.)]\s+')
_HEADING = re.compile(r'^#{1,6}\s+')
_RULE = re.compile(r'^\s*([-*_])(\s*\1){2,}\s*$')


def source(text):
    "The comment as reddit wrote it: entities decoded, newlines normalised"
    return html.unescape(text or '').replace('\r\n', '\n').replace('\r', '\n')


def _inline(text):
    "Escape a run of text and apply inline markdown"
    out, last = [], 0
    for m in _LINK.finditer(text):
        out.append(_inline_plain(text[last:m.start()]))
        out.append('<a href="%s" rel="nofollow noopener">%s</a>'
                   % (html.escape(m.group(2), quote=True), _inline_plain(m.group(1))))
        last = m.end()
    out.append(_inline_plain(text[last:]))
    return ''.join(out)


def _inline_plain(text):
    text = html.escape(text, quote=False)
    for pattern, repl in _INLINE:
        text = pattern.sub(repl, text)
    return text


def _blocks(text):
    "Split into blocks at blank lines"
    return [b for b in re.split(r'\n\s*\n', text.strip()) if b.strip()]


def _block_html(block):
    lines = block.split('\n')
    if all(line.lstrip().startswith('&gt;') or line.lstrip().startswith('>') for line in lines):
        inner = '\n'.join(re.sub(r'^\s*(>|&gt;)\s?', '', line) for line in lines)
        return '<blockquote>%s</blockquote>' % to_html(inner)
    if _RULE.match(block):
        return '<hr>'
    if _HEADING.match(lines[0]) and len(lines) == 1:
        return '<p><strong>%s</strong></p>' % _inline(_HEADING.sub('', lines[0]))
    for pattern, tag in ((_BULLET, 'ul'), (_NUMBER, 'ol')):
        if pattern.match(lines[0]):
            items, current = [], []
            for line in lines:
                if pattern.match(line):
                    if current:
                        items.append(' '.join(current))
                    current = [pattern.sub('', line)]
                else:
                    current.append(line.strip())
            items.append(' '.join(current))
            return '<%s>%s</%s>' % (tag, ''.join('<li>%s</li>' % _inline(i) for i in items), tag)
    return '<p>%s</p>' % '<br>\n'.join(_inline(line) for line in lines)


def to_html(text):
    "Safe HTML for a comment's markdown"
    return '\n'.join(_block_html(b) for b in _blocks(source(text)))


def to_plain(text):
    "The comment as plain text on one line: no markdown symbols, links as their text"
    text = source(text)
    text = _LINK.sub(r'\1', text)
    text = re.sub(r'^\s*(>\s?)+', '', text, flags=re.M)
    text = re.sub(r'^#{1,6}\s+', '', text, flags=re.M)
    text = re.sub(r'^\s*([-*+]|\d+[.)])\s+', '', text, flags=re.M)
    text = re.sub(r'(\*\*|__|~~|`)', '', text)
    text = re.sub(r'(?<![\w*])\*(?=\S)(.+?)(?<=\S)\*(?![\w*])', r'\1', text)
    text = re.sub(r'\^\(([^)\n]+)\)', r'\1', text)
    return ' '.join(text.split())


def title(text, words=12):
    "A short title for a story page: its first words"
    plain = to_plain(text)
    parts = plain.split()
    if len(parts) <= words:
        return plain
    return ' '.join(parts[:words]).rstrip(',;:.-') + '…'
