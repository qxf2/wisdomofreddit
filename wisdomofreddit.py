"""
wisdomofreddit is a search app for high quality reddit comments.

A FastAPI app (#33). Run it locally with `python wisdomofreddit.py`, or with
`uvicorn wisdomofreddit:app --port 6464`. The API docs are at /docs.
"""

import os,random,sqlite3
import logging
from logging.handlers import RotatingFileHandler

from fastapi import FastAPI, Form, Request
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

import search_api
import story_search
from query_parser import with_subreddit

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
templates.env.globals['with_subreddit'] = with_subreddit
app.include_router(search_api.router)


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


def render(request, template, **context):
    "Render a Jinja2 template from templates/"
    return templates.TemplateResponse(request, template, context)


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

@app.get("/", response_class=HTMLResponse, tags=[PAGES])
def index_page(request: Request):
    "The search page"
    return render(request,'index.html')


@app.get("/search", response_class=HTMLResponse, tags=[PAGES])
def search(request: Request, query: str = ''):
    "Stories that match the query. An empty query shows a random story."
    if query.strip() == "":
        return return_random_prompt(request)
    results = search_comments(query)
    return render(request,'results.html',query=query,results=results)


@app.get("/random", response_class=HTMLResponse, tags=[PAGES])
def return_random_prompt(request: Request):
    "A story for a random query"
    results = []
    for _ in range(10):
        results = search_comments(get_random_query())
        if results:
            break

    return render(request,'random.html',results=results)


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
