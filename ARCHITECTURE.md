# Architecture: what every file does

Written for someone who doesn't code. The Kuku example was built by running **scrape → classify → analyse**, with evaluation alongside to check the AI. The live tab does the same steps inside the website, for any app.

## The scripts (run in this order)

| File | What it does |
|---|---|
| `scrape.py` | Downloads the newest public Google Play reviews for Kuku FM and Kuku TV (500 each). Throws away one-word reviews and duplicates. Saves them to `data/reviews_raw.csv`. The app list and settings are at the top of the file. |
| `make_golden.py` | Picks the 60 reviews for hand-labelling: 6 per app per star rating, chosen at random with a fixed seed so the pick can be reproduced. Saves `data/golden_sample.csv` with an empty `my_topic` column. Refuses to overwrite the file once it exists, so the labels are never lost. |
| `classify.py` | The AI step. Turns `taxonomy.yaml` into instructions for Claude, sends reviews 20 at a time, and gets back a topic, a confidence and a reason for each. Checks every answer and retries a broken batch once, and logs failures instead of crashing. It then applies the "unclear" rule (confidence below 0.6 → unclear) and looks up the severity from the topic. Saves every answer in a cache so re-runs are free. |
| `evaluate.py` | The accuracy check. Runs the classifier on the 60 hand-labelled reviews and compares it with Arnav's labels. Reports overall agreement, per-topic precision and recall, and a confusion matrix, and lists every disagreement. Saves `eval/results_<run>.json` and `eval/disagreements_<run>.csv`. |
| `analyse.py` | The ranking. Counts reviews per topic and applies Arnav's formula, `priority_score()` = count × severity, for all apps and for each app. Praise, other and unclear are left out. Saves `data/topic_ranking.csv`. |
| `app.py` | The website. Two tabs: **Analyse any app** (live: pick reviews → approve topics → results) and **Example: Kuku** (reads the saved files above and never calls the AI). It only arranges the steps; the real work is in the four files below. |

## The live tab ("Analyse any app")

| File | What it does |
|---|---|
| `sources.py` | Gets reviews. **Google Play** (link or ID), **App Store** (Apple's free public feed, max ~500 newest) or **CSV/Excel upload** (finds the review, rating, helpful and date columns by name). All three give the same table, and every problem becomes a plain-English message. Max 500 reviews. |
| `live.py` | The AI steps. (1) Suggests 5–8 topics with sample reviews from ~50 reviews. (2) Sorts every review into the approved topics, 20 per AI call, 4 calls at a time. It uses the same answer checks and unclear rule as `classify.py`; an unreadable answer is retried once, then those reviews become Unclear. (3) Writes 3–5 key findings. Counts AI calls and tokens, and caches results so repeats are free. Running `python live.py` makes the Kuku tab's key findings once. |
| `accounts.py` | Google sign-in, the daily limits (2 per person, 14 total, plus a small cap on topic suggestions) and the user list in a Google Sheet. If sign-in or the Sheet isn't set up, live analysis is switched off. It also has a local-only pretend sign-in for testing. |
| `ui.py` | The look: styles, header, KPI cards, ranking chart (serious topics in red), review cards, review explorer, insight cards and empty/error states. Both tabs use it, so they look the same. Plain-English words live here too, like "Customer support" and "1 review". |

## The rules file

| File | What it does |
|---|---|
| `taxonomy.yaml` | Arnav's topics (autopay, technical, unique_problems, quality, customer_support, ads, language, suggestion, praise, other, unclear). Each has a definition and boundary rules, and there's a fixed severity per topic. **This is the classifier's brain:** edit a definition here and the AI's behaviour changes on the next run. |

## Data (`data/`)

| File | What it is |
|---|---|
| `reviews_raw.csv` | The 1,000 scraped reviews: review_id, app, rating, date, text, thumbs_up. |
| `golden_sample.csv` | The 60 hand-labelled reviews. `my_topic` holds Arnav's original blind labels; `my_topic_corrected` holds them after the disagreement review. |
| `golden_labels_original_by_arnav.csv` | An untouched copy of the sheet exactly as Arnav saved it, for honesty. |
| `reviews_classified.csv` | Every review plus the AI's topic, confidence, reason, final topic (after the unclear rule) and severity. |
| `topic_ranking.csv` | The ranked topics, overall and per app. |
| `cache/` | Saved AI answers: Kuku ones (one file per taxonomy version) and live ones (`live_*`, one per app + review count + topics). This is why re-runs cost nothing. Not uploaded. |
| `archive_v0_audio_apps/` | The first scrape (Kuku FM, Pocket FM, Headfone), kept from before the switch to Kuku FM + Kuku TV. |
| `classify_failures.log` | Created only if an AI batch fails twice. It didn't happen in the final runs. |
| `insights_kuku.json` | The AI-written key findings shown on the Kuku tab (made once by `python live.py`). |
| `sample_upload.csv` | 100 real Kuku TV reviews in the CSV upload format, for trying the upload. |
| `local_test_usage.json` | Only when testing on your own computer with `LOCAL_TEST_SIGNIN=1`: pretend user list and counts. Never uploaded. |

## Evaluation (`eval/`)

| File | What it is |
|---|---|
| `results_v1.json` | All the v1 accuracy numbers, plus every prediction on the 60 reviews. |
| `disagreements_v1.csv` | The 12 reviews where the AI and Arnav disagreed, side by side, with Arnav's verdict on each. |
| `EVAL_REPORT.md` | A plain-English write-up of the evaluation: results, verdicts, why v2 was skipped, and limitations. |

## Documents

| File | What it is |
|---|---|
| `README.md` | The overview: problem, how it works, how to run it, results, limitations. |
| `DECISIONS.md` | Every checkpoint: the options, what Arnav chose, and his reasons. |
| `INTERVIEW_QA.md` | Tough interview questions, with hints. Answers to be written by Arnav. |
| `PLAN.md` | The build checklist with time estimates. |

## Setup files

| File | What it is |
|---|---|
| `requirements.txt` | The Python packages the project needs, at exact versions: google-play-scraper, anthropic, pandas, streamlit, plotly, pyyaml, python-dotenv, plus Authlib (Google sign-in), gspread and google-auth (the Google Sheet), openpyxl (Excel) and certifi (secure connections to the App Store). |
| `.streamlit/config.toml` | The theme: colours, Inter font, rounded corners. |
| `.streamlit/secrets.toml.example` | The shape of the Streamlit secrets (API key, Google sign-in, Google Sheet), with no real values. The real ones go in Streamlit Cloud → Settings → Secrets. |
| `.env` | Holds the Anthropic API key (and optionally `LOCAL_TEST_SIGNIN=1` for local testing). **Never shared:** it's listed in `.gitignore`. |
| `.env.example` | A template showing what `.env` should look like, with no real key. |
| `.gitignore` | Tells git never to upload `.env`, the cache or the Python environment. |
| `venv/` | The project's own copy of Python and its packages, so nothing clashes with the rest of the computer. |
| `.claude/launch.json` | Lets Claude Code start the dashboard in its preview browser. Not needed to run the project yourself. |
