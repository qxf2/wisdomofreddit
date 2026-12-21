# Wisdom of Reddit

A search engine for long, high quality reddit comments that tell a story.
The site is a [FastAPI](https://fastapi.tiangolo.com/) app (`wisdomofreddit.py`) served by uvicorn. It searches stories with SQLite FTS5 (keywords and "quoted phrases") plus [Jammi](https://pypi.org/project/jammi-ai/) vector search (plain-English queries), fused with reciprocal rank fusion.
The design comes from the search spike in [#31](https://github.com/qxf2/wisdomofreddit/issues/31); the code is in `story_search.py`.

## 1. Setup

You need Python 3.12 or newer.

```bash
python3 -m venv venv
source venv/bin/activate        # on Windows: venv\Scripts\activate
pip install -r requirements.txt
python -m unittest discover tests
```

**Cloned onto an external drive (exFAT or FAT32)?** These file systems don't store Unix permissions, so `git status` shows every file as modified (`old mode 100644` / `new mode 100755`) even though nothing changed.
Tell git to ignore file modes in your clone:

```bash
git config core.fileMode false
```

This is a per-clone setting, so you need to run it in each clone on such a drive.

## 2. Quick start with the sample data

`sample_data/sample_comments.csv` has 200 story comments from December 2025.
They are chosen so that most of the queries in `random_queries.txt` find something.
You don't need to download anything.

```bash
python build_search_index.py -c sample_data/sample_comments.csv
python wisdomofreddit.py
```

The first command builds the index in `./data/search`. The keyword index takes a second.
Then it encodes each story for semantic search on your CPU, which takes about a minute for the 200 stories. The model (about 90 MB) is downloaded the first time.
The second command starts the site at http://localhost:6464. Try `dad`, `"my mom"`, `worst job interview ever`, or click Random.
The API docs are at http://localhost:6464/docs. Set `WOR_PORT` to use another port.

The pages ([#59](https://github.com/qxf2/wisdomofreddit/issues/59)) share `templates/layout.html` and `static/css/site.css` (no CSS framework).
The results page (`/search?query=...`) is drawn in the browser by `static/js/search.js` from the JSON API below. A story has its own page, `/story/<id>`, and `/random` sends you to a random one.
Google ads and analytics are only included when the site is served as wisdomofreddit.com, so local runs stay out of the numbers.
The QA practice pages (`/trial-page-bug` and the like) keep their old look on purpose: they still use `header.html`, `footer.html` and `static/css/wor_style.css`.

The site also has a JSON API ([#57](https://github.com/qxf2/wisdomofreddit/issues/57)), documented at `/docs`:
- `GET /api/search?q=...&page=1&per_page=10` returns the query as parsed (words, phrases, OR groups, exclusions, filters), the total found (at most 100), and one page of stories (id, snippet, subreddit, month, score, created_utc, permalink).
  A query with nothing to search for (empty, or only punctuation) gets a 400, and a missing or out-of-range parameter gets a 422. Both come with a readable `detail` message.
- `GET /api/stories/{id}` returns one story in full (the same fields plus `body`), or a 404.

Searches can be narrowed with filters anywhere in the query ([#48](https://github.com/qxf2/wisdomofreddit/issues/48)): `subreddit:nursing` (or `r/nursing`), `month:2025-12`, `month:2025`, `month:2024-06..2025-01`, `score:>1000`, `score:100..500`.
The pro tips page explains them. The keyword side filters in SQLite, and the vector side filters inside Jammi, which keeps subreddit, month and score next to each story id.

To try the larger tester sample instead, get `sample_scored.db` from Drive ([#15](https://github.com/qxf2/wisdomofreddit/issues/15)) and put it in `./data`.
It has 2,000 comments, of which 602 are stories (about 4 minutes to encode):

```bash
python build_search_index.py -c data/sample_scored.db -o data/sample_search
WOR_SEARCH_DIR=data/sample_search python wisdomofreddit.py
```

Use `--no-encode` to skip encoding. Search then works on keywords only, and running the command again later encodes what is missing.

Each search is logged (query and number of results) to `logs/wisdomofreddit.log`, and search errors are logged with a stack trace.
To log somewhere else, set `WOR_LOG_FILE`, for example `WOR_LOG_FILE=/var/log/wor/app.log python wisdomofreddit.py`.

### Running it in production

Run the app with uvicorn, **as one process** (no `--workers`), behind a web server such as nginx that handles HTTPS:

```bash
WOR_SEARCH_DIR=/path/to/data/search uvicorn wisdomofreddit:app --host 127.0.0.1 --port 6464
```

One process is enough: searches run in uvicorn's thread pool, so slow searches don't block each other.
It is also required: the Jammi vector store (`data/search/jammi`) can be opened by only one process at a time.
A second worker or a second copy of the app on the same folder waits 5 s for the lock and then falls back to keyword search only (you will see `vector search failed` in the output).

Logs in production ([#42](https://github.com/qxf2/wisdomofreddit/issues/42)):
- The app's own log (searches and search errors) rotates itself at 5 MB and keeps 3 old files (`wisdomofreddit.log.1` to `.3`).
  Set `WOR_LOG_FILE` to put it outside the code folder, for example `/var/log/wisdomofreddit/app.log`. Don't add a `logrotate` rule for this file as well.
  Python's rotating handler is only safe inside one process. That is fine here because there is only one process (see above); its threads share a lock.
  If we ever need several processes (for example after moving Jammi to its Postgres catalog), switch to `logging.handlers.WatchedFileHandler` and let `logrotate` do the rotating.
- uvicorn's access log and startup messages go to stdout and stderr. Run uvicorn under systemd, so they go to the journal, and limit the journal's size with `SystemMaxUse=` in `journald.conf`.

To check that a new version serves the same pages as the old one, run both (with separate copies of the search folder, for the reason above) and compare them:

```bash
python compare_routes.py http://localhost:6464 http://localhost:6471
```

## 3. Getting new comments (2025 onwards)

Newer comments come from the monthly reddit dumps (`RC_YYYY-MM.zst`) that Arctic Shift publishes on Academic Torrents.
Links to each month: https://github.com/ArthurHeitmann/arctic_shift/blob/master/download_links.md

A month's comments file is large (for example, about 38 GB compressed for December 2025), so you only need this if you work on the data pipeline.
Testers can ask for `sample_comments.db` and `sample_scored.db` on Drive (see [#14](https://github.com/qxf2/wisdomofreddit/issues/14) and [#15](https://github.com/qxf2/wisdomofreddit/issues/15)).

1. Download one month's comments file. Each monthly torrent also has a submissions file. Only download the comments file:
   ```bash
   aria2c --select-file=1 --seed-time=0 --max-overall-upload-limit=1K -d <download dir> <month>.torrent
   ```
2. Filter it into `./data/comments.db`. A comment is kept when its score is above 35 and it has more than 150 words:
   ```bash
   python fetch_comments.py filter -f <download dir>/reddit/comments/RC_2025-12.zst -m 2025-12
   ```
3. Delete the `.zst` file. Repeat for the previous month.
4. Make a small random sample db for testers:
   ```bash
   python fetch_comments.py sample -o data/sample_comments.db -n 2000
   ```
5. Score comments for story potential with Jev (TypeSafe). Put your key in a `.env` file in the repo root (`TYPESAFE_API_KEY=...`).
   `.env` is git ignored. Jev only sees the comment text.
   ```bash
   python score_stories.py -d data/comments.db score
   ```
6. See how many comments are stories, the tokens used, and examples to check by hand:
   ```bash
   python score_stories.py -d data/comments.db report -t 0.5 -v 2
   ```
   A comment counts as a story when `p_story >= 0.5` and `vividness >= 2`.
7. Train a cheap local classifier on Jev's labels (TF-IDF plus logistic regression, [#26](https://github.com/qxf2/wisdomofreddit/issues/26)).
   The comments in `sample_comments.db` are left out, and 20% of the rest is held back for testing:
   ```bash
   python train_classifier.py train
   python train_classifier.py evaluate
   ```
   `evaluate` shows how often the model agrees with Jev, plus a table of "unsure bands":
   comments whose model probability is inside the band would go to Jev, and the table shows the share sent and the projected Jev cost of the backfill.
8. Testers: label `sample_scored.db` with the model and compare with Jev (ask for the model file `models/story_clf.joblib` on Drive):
   ```bash
   python train_classifier.py -d data/sample_scored.db predict
   ```
   The model's labels go into the `model_scores` table.

9. Build or update the search index ([#29](https://github.com/qxf2/wisdomofreddit/issues/29)). Only stories (`p_story >= 0.5` and `vividness >= 2`) are indexed:
   ```bash
   python build_search_index.py
   ```
   Run it again after each new month. It only adds stories that are not indexed yet.
   - `data/search/search.db` holds the stories and the FTS5 keyword index.
   - `data/search/vectors.parquet` holds one `all-MiniLM-L6-v2` vector (512 tokens) per story. Vectors are only computed once.
   - `data/search/jammi/` is the Jammi vector store over the story ids, with each story's subreddit, month and score for filtering. It is rebuilt from `vectors.parquet` when vectors are added, because Jammi's `import_embeddings` replaces the table instead of appending.
     A store built before the filters (#48) is rebuilt once the next time you run the command. Until then, filters still work, but the vector side may miss stories from small subreddits.

   Encoding is slow on a laptop CPU (about 0.5 s a story), so encode a full month on the GPU box.
   Install `sentence-transformers` there and run the same command; the script uses it when it is installed.
   Then copy `data/search/vectors.parquet` back and pass it in (only vectors for indexed stories are taken):
   ```bash
   python build_search_index.py --vectors /path/to/vectors.parquet
   ```
   Restart the app after the vector store changes.

   For December 2025 (34,608 stories) on the 2015 MacBook Air, with vectors already computed: the keyword index takes about 7 s per 23k stories and the Jammi import about 52 s for all 34,608.

10. Check search quality before and after a change to search ([#45](https://github.com/qxf2/wisdomofreddit/issues/45)):
   ```bash
   python eval_search.py data/search --compare tests/search_eval/baseline_2025-12.json
   ```
   It runs the 50 queries in `tests/search_eval/queries.txt` (keyword, phrase, writer-style, mixed, awkward) and prints, per type, the relevant results in the top 10, queries with no results, errors, results missing a quoted phrase or containing an excluded word, and median and p95 latency.
   Relevance comes from `tests/search_eval/labels.jsonl`. A human label wins over a Jev label. The Claude labels from #31 are only used to report how often Jev agrees with them.
   New results that nobody has labelled are listed and not counted as wrong. Add `--label-jev` to have Jev label them (needs `TYPESAFE_API_KEY`, costs a fraction of a cent), and commit the updated labels file.
   Use `--save after.json` to keep a report, and `--per-query` to see each query.
   Add `--api http://localhost:6464` to send the queries through the running site's JSON API instead (stop the site before a direct run: only one process can open the vector store).

## 4. Automated UI and API tests

These tests check a running site. First start the app with the sample data (section 2) and leave it running.
Then open a second terminal in the repo folder, activate the venv and install the test tools (once):

```bash
python -m pip install pytest pytest-playwright requests
python -m playwright install chromium
```

UI tests ([#75](https://github.com/qxf2/wisdomofreddit/issues/75)): homepage, keyword search and "no stories found".

```bash
python -m pytest tests/ui/test_high_priority_ui.py -v
```

Add `--headed --slowmo 500` to watch the browser.
`tests/ui/test_wisdomofreddit_search.py` is for the old UI. It does not work with the new UI.

API tests ([#76](https://github.com/qxf2/wisdomofreddit/issues/76)): a valid search, bad searches, and the homepage's status and speed.

```bash
python -m pytest tests/api -v
```

Both use http://localhost:6464. Set `WOR_URL` to test another host.

**Report the results to Testiny** ([#77](https://github.com/qxf2/wisdomofreddit/issues/77)). You need Node.js and a Testiny API key.
Keep the key in an environment variable and never commit it:

```bash
export TESTINY_API_KEY=...          # PowerShell: $env:TESTINY_API_KEY="..."
python tests/report_to_testiny.py
```

This runs the UI and API tests, writes `results.xml` and creates a test run in Testiny.
`tests/testiny_cases.json` links each test to its Testiny test case, so add new tests there.
Use `--no-upload` to try it without Testiny.

## 5. Appendix: rebuilding the old 2007 to 2015 index

The live site's original index came from a BigQuery copy of reddit, which has since stopped updating.
These steps are kept for reference. The query processes about 450 GB.

1. Sign up for BigQuery and run:
   ```sql
   SELECT link_id,id,score,body,name,created_utc,subreddit,parent_id,gilded
   FROM [fh-bigquery:reddit_comments.2015_01],
   [fh-bigquery:reddit_comments.2015_02],
   [fh-bigquery:reddit_comments.2015_03],
   [fh-bigquery:reddit_comments.2015_04],
   [fh-bigquery:reddit_comments.2015_05],
   [fh-bigquery:reddit_comments.2015_06],
   [fh-bigquery:reddit_comments.2015_07],
   [fh-bigquery:reddit_comments.2015_08],
   [fh-bigquery:reddit_comments.2015_09],
   [fh-bigquery:reddit_comments.2015_10],
   [fh-bigquery:reddit_comments.2010],
   [fh-bigquery:reddit_comments.2011],
   [fh-bigquery:reddit_comments.2012],
   [fh-bigquery:reddit_comments.2013],
   [fh-bigquery:reddit_comments.2014],
   [fh-bigquery:reddit_comments.2007],
   [fh-bigquery:reddit_comments.2008],
   [fh-bigquery:reddit_comments.2009]
   where score>35 and (length(body) - length(replace(body,' ','')) + 1) > 150
   ```
2. Export the table to CSV. The table is big, so you will get several CSV files. Put them in `./data/`.
3. Index them (this takes hours):
   ```bash
   python index_comments.py -d ./data -n wor -c True
   ```
   When it finishes, `./indexdir` has a set of `wor_*.seg` files.

The app no longer reads this Whoosh index; it searches `data/search` (section 3, step 9).
`index_comments.py` is kept so the old data can be moved over later.

## Questions?

Contact mak@qxf2.com
