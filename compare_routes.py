"""
Fetch every page of the site from two running copies and compare them (#33).

    python compare_routes.py http://localhost:6464 http://localhost:6465

For each route it prints the status codes and whether the pages are the same.
/random picks a random story, so only its status code is compared. Exits with
1 if any route differs.

Made for the Flask to FastAPI move (#33), when every page had to stay the
same. After the redesign (#59) the site's own pages differ on purpose; the
QA practice pages and static files should still match.
"""

import argparse
import sys
import urllib.error
import urllib.parse
import urllib.request

ROUTES = [
    '/', '/about', '/why', '/uses', '/pro-tips', '/examples', '/blog',
    '/blogposts/real-scary-creepy-paranormal-stories',
    '/blogposts/mundane-coincidence-stories',
    '/search?query=dad', '/search?query=%22my+mom%22', '/search?query=worst+job+interview+ever',
    '/search?query=dentist+-kids', '/search?query=zzzzqqq',
    '/random',
    '/static/css/wor_style.css', '/static/img/wor_logo.png',
    '/api-tutorial-main', '/api-tutorial-redirect', '/trial-page-bug',
    '/trial-redirect-page-bug', '/retrieve-wrong-data',
    '/retrieve-wrong-data-redirect-page', '/no-response', '/no-response-page-bug',
    '/click-button-bug',
]
STATUS_ONLY = {'/random'}


def fetch(base, route):
    "Return (status, body bytes)"
    try:
        with urllib.request.urlopen(urllib.parse.urljoin(base, route), timeout=60) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('old', help='base URL of the old site')
    parser.add_argument('new', help='base URL of the new site')
    args = parser.parse_args(argv)
    failed = 0
    for route in ROUTES:
        old_status, old_body = fetch(args.old, route)
        new_status, new_body = fetch(args.new, route)
        same = old_status == new_status and (route in STATUS_ONLY or old_body == new_body)
        note = 'status only' if route in STATUS_ONLY else ('same page' if old_body == new_body
                                                           else 'PAGE DIFFERS')
        print('%-4s %s -> %s  %-12s %s' % ('ok' if same else 'FAIL', old_status, new_status,
                                           note, route))
        failed += not same
    print('%d of %d routes differ' % (failed, len(ROUTES)))
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
