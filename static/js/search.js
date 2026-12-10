// Results page (#59): fetch a page of stories from the JSON API (#57) and draw them.
// Text from stories only ever goes in with textContent, never as HTML.
(function () {
  'use strict';
  var box = document.getElementById('results');
  var heading = document.getElementById('summary');
  if (!box) return;
  var query = box.dataset.query;
  var page = parseInt(box.dataset.page, 10) || 1;
  var perPage = parseInt(box.dataset.perPage, 10) || 10;

  function el(tag, attrs, text) {
    var node = document.createElement(tag);
    Object.keys(attrs || {}).forEach(function (k) { node.setAttribute(k, attrs[k]); });
    if (text !== undefined) node.textContent = text;
    return node;
  }

  function searchUrl(q, p) {
    return '/search?query=' + encodeURIComponent(q) + (p > 1 ? '&page=' + p : '');
  }

  function monthName(m) {
    var parts = (m || '').split('-');
    if (parts.length !== 2) return m || '';
    var names = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
    return names[parseInt(parts[1], 10) - 1] + ' ' + parts[0];
  }

  function withSubreddit(sub) {
    var words = query.split(/\s+/).filter(function (w) {
      return w && !/^(subreddit:|\/?r\/)[A-Za-z0-9][A-Za-z0-9_]{1,20}$/i.test(w);
    });
    words.push('r/' + sub);
    return words.join(' ');
  }

  function card(story) {
    var li = el('li', { 'class': 'story-card' });
    li.appendChild(el('p', {}, story.snippet));
    var meta = el('ul', { 'class': 'meta' });
    var read = el('a', { 'class': 'read', href: '/story/' + encodeURIComponent(story.id) + '?q=' + encodeURIComponent(query) }, 'Read the story');
    read.appendChild(el('span', { 'class': 'visually-hidden' }, ': ' + story.snippet.slice(0, 60)));
    [read,
     el('a', { href: searchUrl(withSubreddit(story.subreddit), 1), title: 'Search again in r/' + story.subreddit }, 'r/' + story.subreddit),
     el('span', {}, monthName(story.month)),
     el('span', {}, story.score.toLocaleString('en') + ' points'),
     el('a', { href: story.permalink, rel: 'nofollow noopener' }, 'On reddit')
    ].forEach(function (item) { var li2 = el('li'); li2.appendChild(item); meta.appendChild(li2); });
    li.appendChild(meta);
    return li;
  }

  function describe(data) {
    var parts = [];
    var q = data.query;
    if (q.phrases.length && !data.related) parts.push('with ' + q.phrases.map(function (p) { return '“' + p + '”'; }).join(' and '));
    if (q.excluded.length) parts.push('without ' + q.excluded.map(function (p) { return '“' + p + '”'; }).join(' or '));
    var n = data.total;
    var shown = query.indexOf('"') >= 0 ? query : '“' + query + '”';
    var noun = (data.related ? ' related' : '') + (n === 1 ? ' story' : ' stories');
    return (n === 0 ? 'No stories' : n + noun) + ' for ' + shown +
      (parts.length ? ' (' + parts.join(', ') + ')' : '') +
      (data.pages > 1 ? ', page ' + data.page + ' of ' + data.pages : '');
  }

  function pager(data) {
    var nav = el('nav', { 'class': 'pager', 'aria-label': 'Result pages' });
    var prev = el('a', { 'class': 'button secondary', href: searchUrl(query, data.page - 1) }, 'Previous');
    var next = el('a', { 'class': 'button secondary', href: searchUrl(query, data.page + 1) }, 'Next');
    if (data.page <= 1) { prev.setAttribute('aria-disabled', 'true'); prev.removeAttribute('href'); }
    if (data.page >= data.pages) { next.setAttribute('aria-disabled', 'true'); next.removeAttribute('href'); }
    nav.appendChild(prev);
    nav.appendChild(el('span', {}, 'Page ' + data.page + ' of ' + data.pages));
    nav.appendChild(next);
    return nav;
  }

  function show(data) {
    box.textContent = '';
    heading.textContent = describe(data);
    document.title = query + ': ' + data.total + ' stories · Wisdom of reddit';
    if (data.total === 0) {
      box.appendChild(document.getElementById('no-results').content.cloneNode(true));
      return;
    }
    if (data.related) {
      box.appendChild(el('p', { 'class': 'notice' }, 'No story has ' + data.query.phrases.map(function (p) { return '“' + p + '”'; }).join(' and ') + ' exactly. These related stories come close.'));
    }
    if (!data.results.length) {
      box.appendChild(el('p', { 'class': 'empty' }, 'There is no page ' + data.page + '. '));
      box.lastChild.appendChild(el('a', { href: searchUrl(query, 1) }, 'Go to the first page'));
      return;
    }
    var list = el('ol', { 'class': 'story-list', start: String((data.page - 1) * data.per_page + 1) });
    data.results.forEach(function (story) { list.appendChild(card(story)); });
    box.appendChild(list);
    if (data.pages > 1) box.appendChild(pager(data));
  }

  function fail(message) {
    box.textContent = '';
    heading.textContent = 'Search for “' + query + '” did not work';
    var p = el('p', { 'class': 'empty', role: 'alert' }, message + ' ');
    var retry = el('a', { href: searchUrl(query, page) }, 'Try again');
    p.appendChild(retry);
    box.appendChild(p);
  }

  var url = '/api/search?q=' + encodeURIComponent(query) + '&page=' + page + '&per_page=' + perPage;
  fetch(url, { headers: { Accept: 'application/json' } })
    .then(function (response) {
      return response.json().then(function (body) { return { ok: response.ok, body: body }; });
    })
    .then(function (r) {
      if (r.ok) show(r.body);
      else fail(r.body && r.body.detail ? r.body.detail : 'Search is not available right now.');
    })
    .catch(function () { fail('Search is not available right now. Check your connection.'); });
})();
