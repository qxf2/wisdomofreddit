"""
wisdomofreddit is a search app for high quality reddit comments.

A FastAPI app (#33). Run it locally with `python wisdomofreddit.py`, or with
`uvicorn wisdomofreddit:app --port 6464`. The API docs are at /docs.
"""

import datetime,os,random,sqlite3
from urllib.parse import quote,quote_plus
import logging
from logging.handlers import RotatingFileHandler

from fastapi import FastAPI, Form, Query, Request
from fastapi.exception_handlers import http_exception_handler, request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from starlette.exceptions import HTTPException as StarletteHTTPException
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

import search_api
import story_search
import story_text
from query_parser import filter_words, parse_query, with_subreddit, without_filters

DEFAULT_LOG_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)),'logs','wisdomofreddit.log')
LOG_FORMAT = '%(asctime)s %(levelname)s %(name)s: %(message)s'

logger = logging.getLogger('wisdomofreddit')


def setup_logging(log_file=None):
    "Send the app's logs to a file. WOR_LOG_FILE overrides the default logs/wisdomofreddit.log"
    log_file = log_file or os.environ.get('WOR_LOG_FILE') or DEFAULT_LOG_FILE
    for handler in list(logger.handlers):
        logger.removeHandler(handler)
        handler.close()
    try:
        log_dir = os.path.dirname(os.path.abspath(log_file))
        os.makedirs(log_dir,exist_ok=True)
        handler = RotatingFileHandler(log_file,maxBytes=5*1024*1024,backupCount=3,encoding='utf-8')
    except OSError as e:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter(LOG_FORMAT))
        logger.addHandler(handler)
        logger.warning("Could not open log file %s (%s), logging to stderr instead",log_file,e)
    else:
        handler.setFormatter(logging.Formatter(LOG_FORMAT))
        logger.addHandler(handler)
    logger.setLevel(logging.INFO)

    return log_file


setup_logging()

CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
SEARCH_DIR = os.environ.get('WOR_SEARCH_DIR', story_search.DEFAULT_DIR)
PRACTICE_DB = os.path.join(CURRENT_DIR,'tmp','wisdomofreddit.db')

app = FastAPI(title='Wisdom of reddit',
              description='Search long, high quality reddit comments that tell a story.')
app.mount('/static', StaticFiles(directory=os.path.join(CURRENT_DIR,'static')), name='static')
templates = Jinja2Templates(directory=os.path.join(CURRENT_DIR,'templates'))
templates.env.filters['q'] = lambda value: quote_plus(str(value))
app.include_router(search_api.router)


@app.exception_handler(StarletteHTTPException)
async def http_error(request: Request, exc: StarletteHTTPException):
    "A friendly page for unknown URLs; the API and other errors keep FastAPI's JSON"
    if exc.status_code == 404 and not request.url.path.startswith('/api/') \
            and 'text/html' in request.headers.get('accept',''):
        return render(request,'not_found.html',status_code=404)
    return await http_exception_handler(request,exc)


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    "API callers get one readable message, e.g. 'per_page: Input should be less than or equal to 50'"
    if not request.url.path.startswith('/api/'):
        return await request_validation_exception_handler(request,exc)
    problems = ['%s: %s' % ('.'.join(str(part) for part in error['loc'][1:]) or 'request',error['msg'])
                for error in exc.errors()]
    return JSONResponse(status_code=422,content={'detail':'; '.join(problems)})

PAGES = 'pages'
PRACTICE = 'QA practice pages'


def render(request, template, status_code=200, **context):
    "Render a Jinja2 template from templates/"
    host = request.url.hostname or ''
    context.setdefault('analytics',host == 'wisdomofreddit.com' or host.endswith('.wisdomofreddit.com'))
    context.setdefault('year',datetime.date.today().year)
    return templates.TemplateResponse(request, template, context, status_code=status_code)


def get_random_query():
    "Return a random query"
    random_query_file = os.path.join(CURRENT_DIR,'random_queries.txt')
    with open(random_query_file,'r') as fp:
        lines = [line.strip() for line in fp if line.strip()]

    return random.choice(lines) if lines else "Kasparov"


def search_comments(query):
    "Return the top 25 stories: FTS5 keyword search fused with Jammi vector search"
    all_results = []
    try:
        all_results = story_search.search(query, limit=25, search_dir=SEARCH_DIR)
        logger.info("Search query=%r results=%d",query,len(all_results))
    except Exception:
        logger.exception("Search failed for query=%r",query)

    return all_results


def practice_comments(new_comment=None):
    "All (name, comment) rows of the QA practice db, after adding new_comment if given"
    connection_obj = sqlite3.connect(PRACTICE_DB)
    try:
        cursor_obj = connection_obj.cursor()
        if new_comment is not None:
            # FYI the comments table has already been created in the DB
            cursor_obj.execute("INSERT INTO comments VALUES (?,?)",new_comment)
            connection_obj.commit()
        return cursor_obj.execute("SELECT * FROM comments").fetchall()
    finally:
        connection_obj.close()


# Sync (def) routes run in FastAPI's thread pool, so a slow search does not
# block other requests.

MONTH_NAMES = ['January','February','March','April','May','June','July','August',
               'September','October','November','December']
SCORE_OPTIONS = [('>=100','100+ points'),('>=500','500+ points'),('>=1000','1,000+ points'),
                 ('>=5000','5,000+ points')]
_index_info = {}


def month_label(month):
    "'2025-12' -> 'December 2025'; ranges and other values are returned as they are"
    try:
        year, number = month.split('-')
        return '%s %s' % (MONTH_NAMES[int(number)-1],year)
    except (ValueError,IndexError,AttributeError):
        return month or ''


def index_info():
    "(number of stories, months newest first) in the search index, cached until it changes"
    db = os.path.join(SEARCH_DIR,'search.db')
    try:
        stamp = os.path.getmtime(db)
    except OSError:
        return 0, []
    cached = _index_info.get(db)
    if cached and cached[0] == stamp:
        return cached[1]
    con = sqlite3.connect(db)
    try:
        count = con.execute('SELECT COUNT(*) FROM stories').fetchone()[0]
        months = [r[0] for r in con.execute(
            "SELECT DISTINCT month FROM stories WHERE month != '' ORDER BY month DESC")]
    except sqlite3.Error:
        count, months = 0, []
    finally:
        con.close()
    _index_info[db] = (stamp,(count,months))
    return count, months


def search_url(query):
    return '/search?query=' + quote_plus(query) if query.strip() else '/'


def filter_chips(query, filters):
    "(label, link that removes it) for each active filter"
    chips = []
    if 'subreddit' in filters:
        chips.append((', '.join('r/' + s for s in filters['subreddit'].split(',')),
                      search_url(without_filters(query,['subreddit']))))
    if 'month' in filters:
        chips.append((' to '.join(month_label(m) for m in filters['month'].split('..')),
                      search_url(without_filters(query,['month']))))
    if 'score' in filters:
        score = filters['score']
        label = (score[2:] + '+ points' if score.startswith('>=') else
                 'up to ' + score[2:] + ' points' if score.startswith('<=') else score + ' points')
        chips.append((label,search_url(without_filters(query,['score']))))
    return chips


# Sync (def) routes run in FastAPI's thread pool, so a slow search does not
# block other requests.

@app.get("/", response_class=HTMLResponse, tags=[PAGES])
def index_page(request: Request):
    "The home page: a search box, examples and search tips"
    return render(request,'index.html',story_count=index_info()[0])


@app.get("/search", response_class=HTMLResponse, tags=[PAGES])
def search(request: Request, query: str = '', page: int = Query(1, ge=1, le=1000),
           filters: str = '', subreddit: str = '', month: str = '', score: str = ''):
    """The results page. The results themselves come from /api/search (search.js).
    The filter form sends filters=1 with subreddit, month and score: they are
    written into the query as subreddit:/month:/score: words and the browser is
    sent to the new URL. An empty query goes to a random story."""
    if filters:
        words = [without_filters(query)] + filter_words(subreddit,month,score)
        return RedirectResponse(search_url(' '.join(w for w in words if w)),status_code=303)
    if query.strip() == "":
        return RedirectResponse('/random',status_code=303)
    described = parse_query(query).filters.describe()
    months = index_info()[1]
    month_options = [(m,month_label(m)) for m in months]
    if described.get('month') and described['month'] not in months:
        month_options.insert(0,(described['month'],' to '.join(
            month_label(m) for m in described['month'].split('..'))))
    score_options = list(SCORE_OPTIONS)
    if described.get('score') and described['score'] not in dict(SCORE_OPTIONS):
        score_options.insert(0,(described['score'],filter_chips('',{'score':described['score']})[0][0]))
    return render(request,'search.html',query=query,page=page,filters=described,
                  base_query=without_filters(query),chips=filter_chips(query,described),
                  month_options=month_options,score_options=score_options)


@app.get("/story/{story_id}", response_class=HTMLResponse, tags=[PAGES])
def story_page(request: Request, story_id: str, q: str = ''):
    "One story in full. q is the search to go back to."
    story = story_search.get_story(story_id,search_dir=SEARCH_DIR)
    if story is None:
        return render(request,'not_found.html',status_code=404,heading='Story not found',
                      message='We have no story with this id. It may have been removed from the index.')
    return render(request,'story.html',story=story,back_query=q.strip(),
                  title=story_text.title(story['comment']),
                  description=story_text.title(story['comment'],words=30),
                  body_html=story_text.to_html(story['comment']),
                  month_label=month_label(story['month']),
                  more_query=with_subreddit(q,story['subreddit']) if q.strip() else 'r/' + story['subreddit'])


@app.get("/random", tags=[PAGES], response_class=RedirectResponse, status_code=302)
def return_random_prompt():
    "A random story: one of the top results for a random query from random_queries.txt"
    for _ in range(10):
        results = search_comments(get_random_query())
        if results:
            story = random.choice(results[:10])
            return RedirectResponse('/story/' + quote(story['id'],safe=''),status_code=302)
    return RedirectResponse('/',status_code=302)


@app.get("/favicon.ico", include_in_schema=False)
def favicon():
    "Browsers ask for /favicon.ico on every site, the QA practice pages too (#56)"
    return FileResponse(os.path.join(CURRENT_DIR,'static','favicon.ico'),media_type='image/x-icon')


def static_page(path, template, doc):
    "Add a GET route that just renders a template"
    def page(request: Request):
        return render(request,template)
    page.__doc__ = doc
    page.__name__ = template.split('/')[-1].replace('.html','').replace('-','_')
    app.get(path, response_class=HTMLResponse, tags=[PAGES])(page)


static_page("/about",'about.html',"The about page")
static_page("/why",'why.html',"The why page")
static_page("/uses",'uses.html',"The uses page")
static_page("/pro-tips",'pro-tips.html',"The pro-tips page")
static_page("/examples",'examples.html',"The examples page")
static_page("/blog",'blog.html',"The blog")
static_page("/blogposts/real-scary-creepy-paranormal-stories",
            'blogposts/real-scary-creepy-paranormal-stories.html',"Paranormal stories")
static_page("/blogposts/mundane-coincidence-stories",
            'blogposts/mundane-coincidence-stories.html',"Mundane coincidences")


# ---- Pages for practising bug reports (QA training). Keep their bugs as they are.

@app.get('/api-tutorial-main', response_class=HTMLResponse, tags=[PRACTICE])
def api_tutorial_main(request: Request):
    "Api Tutorial main page: its form posts a name and comments to /api-tutorial-redirect"
    return render(request,'api-tutorial-main.html')


@app.get('/api-tutorial-redirect', response_class=HTMLResponse, tags=[PRACTICE])
def api_tutorial_redirect(request: Request):
    "Api Tutorial Redirect page: displays all the names and comments"
    return render(request,'api-tutorial-redirect.html',results=practice_comments())


@app.post('/api-tutorial-redirect', response_class=HTMLResponse, tags=[PRACTICE])
def api_tutorial_redirect_post(request: Request, submitname: str = Form(...),
                               submitcomments: str = Form(...)):
    "Api Tutorial Redirect page: saves the name and comments and displays all of them"
    results = practice_comments([submitname,submitcomments])
    return render(request,'api-tutorial-redirect.html',results=results)


@app.get('/trial-page-bug', response_class=HTMLResponse, tags=[PRACTICE])
def trial_page_bug(request: Request):
    "Trial page for practicing bug reports"
    return render(request,'trial_page_bug.html')


@app.get('/trial-redirect-page-bug', response_class=HTMLResponse, tags=[PRACTICE])
@app.post('/trial-redirect-page-bug', response_class=HTMLResponse, tags=[PRACTICE])
def trial_redirect_page_bug(request: Request):
    "Trial redirects page specifies there is no validation for login"
    return render(request,'trial_redirect_page_bug.html')


@app.get('/retrieve-wrong-data', response_class=HTMLResponse, tags=[PRACTICE])
def retrieve_wrong_data(request: Request):
    "Trial page for practicing bug reports redirect with name and comments"
    return render(request,'retrieve_wrong_data.html')


@app.get('/retrieve-wrong-data-redirect-page', response_class=HTMLResponse, tags=[PRACTICE])
@app.post('/retrieve-wrong-data-redirect-page', response_class=HTMLResponse, tags=[PRACTICE])
def retrieve_wrong_data_redirect_page(request: Request):
    "Trial redirects page specifies that retrieved username and comments are not correct"
    return render(request,'retrieve_wrong_data_redirect_page.html',results=practice_comments())


@app.get('/no-response', response_class=HTMLResponse, tags=[PRACTICE])
def no_response(request: Request):
    "Trial page for practicing bug reports of no response"
    return render(request,'no_response.html')


@app.get('/no-response-page-bug', response_class=HTMLResponse, tags=[PRACTICE])
@app.post('/no-response-page-bug', response_class=HTMLResponse, tags=[PRACTICE])
def no_response_page_bug(request: Request):
    "Trial page with no response after clicking the button"
    return render(request,'no_response_page_bug.html')


@app.get('/click-button-bug', response_class=HTMLResponse, tags=[PRACTICE])
def click_button_bug(request: Request):
    "Trial page specifies no response after clicking the login button"
    return render(request,'click_button_bug.html')


#---START
if __name__=='__main__':
    import uvicorn
    uvicorn.run(app,host='0.0.0.0',port=int(os.environ.get('WOR_PORT','6464')))
