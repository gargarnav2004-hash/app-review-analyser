# App Review Analyser

**Live app:** https://kuku-review-analyser.streamlit.app/

**Problem:** teams can't read thousands of app reviews, so common complaints get missed.

**What this does:** it pulls app reviews, AI sorts each one into a topic, and the topics are ranked by how often they come up × how serious they are, with real reviews as evidence. Reviews it can't read clearly are marked "unclear" instead of guessed.

The app has two tabs:
- **Analyse any app** (live): any Google Play or App Store app, or your own CSV. You approve the topics before anything is sorted.
- **Example: Kuku** (saved): the original project, 1,000 Kuku FM + Kuku TV reviews, checked against hand labels. Open to everyone, no sign-in.

Every product and evaluation decision is in [DECISIONS.md](DECISIONS.md).

## Analyse any app: how to use it

1. **Pick the reviews.** Paste a Google Play link (`https://play.google.com/store/apps/details?id=com.spotify.music`) or App Store link (`https://apps.apple.com/in/app/spotify/id324684580`), or just the app ID. Or upload a CSV / Excel file. Choose 100, 200 or 500 reviews (newest first) and, optionally, a star filter.
   - **CSV columns:** `review` (required; `text` also works), `rating` (1–5), `helpful` (thumbs-up count), `date`. Only the review text is required. A ready-made example is in [data/sample_upload.csv](data/sample_upload.csv).
   - The CSV is also the fallback if a store blocks our server.
2. **Sign in with Google** when asked (only needed to analyse; the Kuku example is open).
3. **Fetch reviews & suggest topics.** AI reads ~50 reviews and suggests 5–8 topics, each with a one-line definition and 2–3 real sample reviews. Praise, Other and Unclear are always added.
4. **Edit the topics.** Rename (edit a name), merge (give two topics the same name), delete (tick a row, bin icon) or add (+ row). Or use **Use standard topics**, or **Download topics as Excel**, edit it, and **Upload edited Excel**. **Nothing is sorted until you click Approve topics.**
5. **Results:**
   - **Header:** the source used, the number of reviews, the dates, and the AI calls, tokens and cost of the run.
   - **KPI cards (all from real data):** reviews analysed, % negative (1–2★), topics ranked, top issue, % unclear.
   - **Severity:** a slider per topic (1 minor, 2 moderate, 3 serious; default 1). The ranking updates instantly. Priority score = reviews × severity. Praise, Other and Unclear are never ranked.
   - **Complaint ranking:** a chart and a table. Serious topics are red, moderate are amber.
   - **Key findings:** 3–5 findings with suggested actions, **labelled AI-written**.
   - **Reviews:** the 5 most-upvoted reviews per topic, plus a searchable explorer (topic, stars, dates).
   - **Check the AI:** label 20 random reviews yourself without seeing the AI's answer, then see % agreement and every disagreement.
   - **Download** every review with its topic and severity as CSV.

## Limits (early version)

| Limit | Value |
|---|---|
| Analyses per person | **2 a day**. Shown next to the button: "This is an early version, so each person can analyse 2 apps per day for now." |
| Analyses for the whole app | **14 a day** |
| Topic suggestions | Don't count toward the above. Own cap: 6 per person and 40 for the whole app a day. After that, the standard topics are offered. |
| Reviews per analysis | 100, 200 or 500 (max 500) |
| A "day" | Midnight to midnight, India time |

- **What counts:** only "Approve topics", the step that sorts every review. Fetching, suggesting topics and re-opening an analysis that is already cached (same app, review count, star filter, topics and day) don't count.
- **Where counts are kept:** in a Google Sheet, so they survive app restarts.
- **Safety:** if sign-in or the Sheet isn't set up, live analysis switches **off** rather than running without limits.
- **Cost:** about $0.004 per 100-review analysis and about $0.02 per 500. The worst case at 14 a day is about $10 a month.

## Sign-in and the user list

- **"Sign in with Google"** is built into Streamlit. Passwords never reach the app: Google checks who you are and only tells the app your email and name.
- **The user list:** a Google Sheet with two tabs.
  - `users`: email, name, first sign-in, last sign-in, number of analyses, apps analysed.
  - `usage`: one row per AI action (date, time, email, app, source, reviews, AI calls, tokens, cost). The daily limits are counted from this tab.
- **Secrets:** API keys and credentials live only in Streamlit secrets (or `.env` locally), never in the code or on GitHub. See `.streamlit/secrets.toml.example` for the shape.
- **Testing on your own computer without Google:** put `LOCAL_TEST_SIGNIN=1` in `.env`. You'll get a pretend sign-in (type any email) and a local file instead of the Sheet. This is refused on Streamlit Cloud.

## Decisions I made

_(Arnav to rewrite in his own words.)_
- Review sources: Google Play, App Store and CSV upload.
- Sign-in: Google sign-in only, no email codes or passwords. It's only asked for when someone analyses an app; the Kuku example stays open.
- Limits: 2 analyses per person per day, 14 for the whole app.
- Topics are suggested per app by AI, and a human approves them before anything is sorted.
- Praise, Other and Unclear are never ranked, and the unclear rule is the same as the Kuku project ("never guess").
- Severity is set by the person (1–3) per topic, not by the AI.
- The app stays on Streamlit to keep deployment simple.

## The Kuku example: how it was built

```
 Google Play                         taxonomy.yaml  (Arnav's topics + rules)
     │                                     │
     ▼                                     ▼
 scrape.py ──► data/reviews_raw.csv ──► classify.py ──► data/reviews_classified.csv
 (500 newest    (1,000 reviews)          Claude Haiku,           │
  per app)                               20 reviews per call,    │
                                         cached, retries once    │
                                                                  ▼
 make_golden.py ──► data/golden_sample.csv ──► evaluate.py   analyse.py
 (60 reviews)       (Arnav labels by hand,     (AI vs human)  (count × severity)
                     before seeing AI output)       │              │
                                                    ▼              ▼
                                         eval/results_v1.json  data/topic_ranking.csv
                                                    │              │
                                                    └──► app.py ◄──┘
                                                      (Streamlit dashboard)
```

1. **Scrape:** the 500 newest reviews per app. One-word and duplicate reviews are dropped.
2. **Classify:** the prompt is built straight from `taxonomy.yaml`, so editing the taxonomy changes the classifier. For each review, Claude returns a topic, a confidence (0–1) and a short reason. It reads Hindi, Hinglish and other Indian languages as they are, without translating.
3. **Unclear rule:** a review is "unclear" if Claude picks unclear itself **or** its confidence is below 0.6.
4. **Severity:** fixed per topic: autopay 3, technical 2, everything else 1. Praise, other and unclear get none.
5. **Rank:** priority score = number of reviews × severity. Praise, other and unclear are left out.
6. **Check:** compare the AI with 60 hand-labelled reviews.

## How to run it on your computer

First, copy `.env.example` to `.env` and put your Anthropic API key in it: `ANTHROPIC_API_KEY=sk-ant-...`. To rebuild the Kuku example, run all three commands. To just use the app, skip the middle one.

```bash
python3 -m venv venv && ./venv/bin/pip install -r requirements.txt
```
```bash
./venv/bin/python scrape.py && ./venv/bin/python classify.py && ./venv/bin/python analyse.py
```
```bash
./venv/bin/streamlit run app.py
```

Optional: `./venv/bin/python evaluate.py --run v1` re-runs the accuracy check against the hand labels.

Re-runs are free: every AI answer is cached. The cache resets automatically if `taxonomy.yaml` or the model changes.

**Swapping the model:** change `MODEL` at the top of `classify.py`. Everything else stays the same.

## Kuku results (1,000 reviews, 13 Aug–21 Nov 2026)

**What to fix first (all apps):**

| Rank | Topic | Reviews | Severity | Priority score |
|---|---|---|---|---|
| 1 | autopay | 326 (33%) | 3 | 978 |
| 2 | technical | 39 (4%) | 2 | 78 |
| 3 | ads | 57 (6%) | 1 | 57 |
| 4 | quality | 32 (3%) | 1 | 32 |
| 5 | suggestion | 25 (3%) | 1 | 25 |

- **Autopay dominates both apps:** surprise ₹499/₹699 deductions after a ₹1 trial, trouble cancelling, refunds not received. It's 44% of all Kuku FM reviews and 21% of Kuku TV's.
- **The apps differ at #2:** technical issues for Kuku FM, **ads** for Kuku TV (9% of its reviews, against 2% for FM).
- 22% of reviews were marked unclear (very short or vague) and left out of the ranking.

**How accurate is it?** On 60 reviews hand-labelled blind, the AI agreed with the human **80%** of the time (48/60). On the harder reviews, excluding obvious praise and autopay complaints, it was about **62%**. Details are in [eval/EVAL_REPORT.md](eval/EVAL_REPORT.md).

**Cost:** about **$0.04 per 1,000 reviews** with `claude-haiku-5-5`. The full run cost $0.037.

## Limitations
- **Small evaluation set:** 60 reviews, one human labeller, and only one round (v2 was skipped). Several topics had 0–4 examples, so their accuracy is untested. After the disagreement review, every disagreement was judged a human error, which carries an anchoring risk.
- **Only recent reviews:** the 500 newest per app. Kuku TV's cover about 5 weeks, Kuku FM's about 3 months. This is a snapshot, not a trend.
- **Kuku example is Google Play only.** The live tab adds the App Store and CSV upload. People who leave reviews are mostly the very happy and the very angry.
- **The scraper uses the English locale:** many reviews written in Hindi script were probably never downloaded.
- **Severity is per topic, not per review:** a mild price comment and a ₹2,495 unauthorised charge both count as 3.
- **The LLM isn't deterministic:** re-running can change a few borderline labels, especially near the 0.6 confidence cut-off.
- **One topic per review:** a review with two complaints is filed under the one the user seems most upset about.
- **22% unclear:** many reviews are too short to act on, and the tool doesn't guess on them.

### Live tab ("Analyse any app")
- **Stores can block us:** Google Play and the App Store don't offer an official review feed for other people's apps. Fetching can fail on Streamlit's servers. Then use a CSV.
- **App Store gives at most ~500 recent reviews** per country (Apple's public feed limit), and they don't include a reply or version.
- **India store only for Google Play** (country `in`, English locale), so reviews written in Hindi script may be missed. App Store links use the country in the link.
- **Suggested topics can overlap** (for example Spotify: "Playback controls removed" and "Free features behind paywall"). That's why a person approves them, and merging is one rename away.
- **No accuracy check against a human for live apps.** "Check the AI" lets the user run one on 20 reviews; the Kuku 80% number does not carry over to other apps.
- **Key findings are AI-written.** They only use numbers from the run, but should be checked against the ranking before acting on them.
- **Limits can be slightly overshot:** if two people press Approve at the same second near the limit, both may run.
- **The cache lives on the server's disk:** it resets when Streamlit Cloud restarts the app. The limits and user list are in the Google Sheet, so they survive.
- **A Google Sheet is a simple database:** fine for hundreds of users, not thousands.
