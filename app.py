"""
app.py — the website. Run:  streamlit run app.py

Two tabs:
  "Analyse any app" : live. Fetch reviews (Google Play / App Store / CSV) -> AI suggests topics
                      -> you edit and approve them -> AI sorts every review -> ranked by
                      number of reviews x severity (your sliders) -> insights, real reviews,
                      review explorer, "Check the AI" test, CSV download.
                      Needs Google sign-in; 2 analyses per person per day, 14 for everyone.
  "Example: Kuku"   : the saved Kuku FM + Kuku TV results. Open to everyone, no sign-in, no AI.

The pieces:
  sources.py  -> fetch reviews       live.py     -> the AI steps + cache
  accounts.py -> sign-in + limits    ui.py       -> the look (styles, cards, charts)
  analyse.py  -> Arnav's priority formula (count x severity), shared by both tabs
"""
import io
import json
from datetime import datetime

import pandas as pd
import plotly.express as px
import streamlit as st

import accounts
import live
import sources
import ui
from analyse import rank_topics

st.set_page_config(page_title="App Review Analyser", page_icon="📊", layout="wide")
ui.css()
ss = st.session_state

EARLY_VERSION_LINE = ("This is an early version, so each person can analyse 2 apps per day "
                      "for now.")
STAR_FILTERS = {"All stars": None, "1★ only": [1], "2★ only": [2], "3★ only": [3],
                "4★ only": [4], "5★ only": [5], "1–2★ (unhappy users)": [1, 2],
                "4–5★ (happy users)": [4, 5]}
APP_COLOURS = {"Kuku FM": "#2a78d6", "Kuku TV": "#eb6834"}

user = accounts.current_user()
setup_missing = accounts.setup_problems()
if user and not setup_missing:
    accounts.note_sign_in(user)


# =====================================================================
# Header
# =====================================================================
left, right = st.columns([2, 2], vertical_alignment="center")
with left:
    ui.brand()
with right:
    if user:
        a, b = st.columns([2, 1.1], vertical_alignment="center")
        a.html(f'<div class="ra-user">{ui.esc(user["email"])}</div>')
        if b.button("Sign out", key="hdr_signout", use_container_width=True):
            accounts.sign_out()
            st.rerun()

if ss.pop("go_to_example", False):
    ss["nav"] = "Example: Kuku"
tab_live, tab_kuku = st.tabs(["Analyse any app", "Example: Kuku"], key="nav",
                             on_change="rerun")


# =====================================================================
# Small helpers for the live tab
# =====================================================================

def date_range_text(df):
    d = pd.to_datetime(df["date"], errors="coerce").dropna()
    if d.empty:
        return None
    lo, hi = d.min().strftime("%d %b %Y"), d.max().strftime("%d %b %Y")
    return lo if lo == hi else f"{lo} – {hi}"


def source_chips(job, extra=()):
    items = [(f"<b>{ui.esc(job['app_name'])}</b>", ""),
             (f"Source: {job['source']}" + (f" ({job['country']})" if job.get("country") else ""),
              "blue"),
             (f"{ui.plural(len(job['reviews']), 'review')}"
              + (", newest first" if job["source"] != "CSV upload" else ""), ""),
             (f"Stars: {job['star_label']}", "")]
    dr = date_range_text(job["reviews"])
    if dr:
        items.append((dr, ""))
    ui.chips(items + list(extra))


def topics_to_excel(topics):
    rows = [{"topic": t["topic"], "definition": t["definition"],
             **{f"sample_review_{i+1}": (t["samples"][i] if i < len(t["samples"]) else "")
                for i in range(3)}} for t in topics]
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as xw:
        pd.DataFrame(rows).to_excel(xw, index=False, sheet_name="topics")
        ws = xw.sheets["topics"]
        for col, width in zip("ABCDE", (28, 60, 60, 60, 60)):
            ws.column_dimensions[col].width = width
    return buf.getvalue()


def topics_from_excel(file):
    df = pd.read_excel(file)
    df.columns = [str(c).strip().lower() for c in df.columns]
    if "topic" not in df.columns:
        raise ValueError("The file needs a 'topic' column (download the Excel first and edit that).")
    out = []
    for _, r in df.iterrows():
        samples = [str(r[c]) for c in df.columns
                   if c.startswith("sample_review") and pd.notna(r[c]) and str(r[c]).strip()]
        out.append({"topic": r["topic"] if pd.notna(r["topic"]) else "",
                    "definition": r.get("definition") if pd.notna(r.get("definition")) else "",
                    "samples": samples})
    return out


def reset_live():
    for k in ("job", "topics", "result", "topic_notes", "trust"):
        ss.pop(k, None)


def run_with_status(label):
    return st.status(label, expanded=True)


# =====================================================================
# Live tab, step 1: choose the reviews
# =====================================================================

def step_input():
    ui.hero("For product teams",
            "See what your users complain about most, in minutes",
            "Paste a Google Play or App Store link, or upload your own reviews. AI groups every "
            "review into topics you approve, then ranks what to fix first, with the real "
            "reviews behind each number.")

    with st.container(border=True):
        mode = st.segmented_control("Where are the reviews?", ["Store link", "Upload CSV"],
                                    default="Store link", key="in_mode", required=True)
        link, upload = None, None
        if mode == "Store link":
            link = st.text_input(
                "Google Play or App Store link (or app ID)", key="in_link",
                placeholder="https://play.google.com/store/apps/details?id=com.spotify.music")
            if link and link.strip():
                store = sources.detect_store(link)
                country = "India"
                if store == "App Store":
                    try:
                        country = sources.parse_appstore_id(link)[1].upper() + " store"
                    except sources.SourceError:
                        pass
                st.caption(f"Detected: **{store}** · {country}" +
                           (" store" if country == "India" else ""))
        else:
            upload = st.file_uploader(
                "CSV or Excel file", type=["csv", "xlsx"], key="in_file",
                help="One review per row. Needed: a 'review' (or 'text') column. Optional: "
                     "'rating' (1-5 stars), 'helpful' (thumbs-up count), 'date'.")
            st.caption("Columns: **review** (required) · rating · helpful · date (optional). "
                       "Also the fallback if a store blocks us.")
        c1, c2 = st.columns([1, 1])
        count = c1.segmented_control("How many reviews?" + (" (newest first)" if mode ==
                                                            "Store link" else ""),
                                     [100, 200, 500], default=200, key="in_count",
                                     required=True, width="stretch")
        star_label = c2.selectbox("Star filter (optional)", list(STAR_FILTERS), key="in_stars")

        st.html(f'<div class="ra-note">⏱ {EARLY_VERSION_LINE}</div>')
        go = action_button()

    if go:
        start_fetch(mode, link, upload, int(count), star_label)

    if ss.get("live_error"):
        kind, icon, title, body = ss.pop("live_error")
        ui.state(kind, icon, title, body)

    ui.section("How it works")
    ui.how_it_works()
    st.write("")
    c1, _ = st.columns([1, 2])
    if c1.button("See an example report (no sign-in) →", key="see_example"):
        ss["go_to_example"] = True
        st.rerun()


def action_button():
    """The main button changes with the situation: not set up / signed out / ready."""
    if setup_missing:
        st.button("Fetch reviews & suggest topics", type="primary", disabled=True,
                  use_container_width=True)
        ui.state("warn", "🛠️", "Live analysis is being switched on",
                 "It needs " + " and ".join(setup_missing) + " to be set up first. "
                 "Meanwhile, the Example: Kuku tab shows a full report.")
        return False
    if not user:
        if accounts.local_test_mode():
            c1, c2 = st.columns([2, 1], vertical_alignment="bottom")
            email = c1.text_input("Test email (local test sign-in, this computer only)",
                                  key="local_email", placeholder="you@example.com")
            if c2.button("Sign in (test)", use_container_width=True) and "@" in (email or ""):
                ss["local_test_email"] = email.strip().lower()
                st.rerun()
            return False
        if st.button("Sign in with Google to analyse", type="primary", icon=":material/login:",
                     use_container_width=True):
            accounts.sign_in()
        st.caption("Free. We only use your email to apply the daily limit — no password, no spam. "
                   "Browsing the Kuku example needs no sign-in.")
        return False
    left_today = None
    try:
        left_today = max(0, accounts.PER_PERSON_ANALYSES
                         - accounts.usage_today(user["email"])["my_analyses"])
        limit = accounts.check_limit(user["email"], "analysis")
    except Exception:
        limit = None
    if limit:                     # out of analyses: say so now, before they type anything
        st.button("Fetch reviews & suggest topics", type="primary", disabled=True,
                  use_container_width=True)
        ui.state("warn", "⏳", "Daily limit reached", limit)
        return False
    clicked = st.button("Fetch reviews & suggest topics", type="primary",
                        icon=":material/auto_awesome:", use_container_width=True)
    if left_today is not None:
        st.caption(f"You have {left_today} of {accounts.PER_PERSON_ANALYSES} analyses left "
                   "today. Fetching and topic suggestions don't use them up — only approving "
                   "topics does.")
    return clicked


def start_fetch(mode, link, upload, count, star_label):
    stars = STAR_FILTERS[star_label]
    if mode == "Store link" and not (link or "").strip():
        ss["live_error"] = ("error", "🔗", "Paste a store link first",
                            "A Google Play or App Store link, or just the app ID.")
        st.rerun()
    if mode == "Upload CSV" and upload is None:
        ss["live_error"] = ("error", "📄", "Choose a file first", "A CSV or Excel file of reviews.")
        st.rerun()
    try:
        limit = accounts.check_limit(user["email"], "analysis")
    except Exception:
        ss["live_error"] = ("error", "⚠️", "We couldn't check today's limits",
                            "The user list didn't answer. Please try again in a minute.")
        st.rerun()
    if limit:
        ss["live_error"] = ("warn", "⏳", "Daily limit reached", limit)
        st.rerun()

    with run_with_status("Getting reviews…") as status:
        try:
            if mode == "Store link":
                st.write(f"Fetching the {count} newest reviews from {sources.detect_store(link)}…")
                job = sources.fetch_store(link, count, stars)
                job["missing"] = []
            else:
                st.write("Reading your file…")
                data = upload.getvalue()
                df, missing = sources.read_csv_upload(data, upload.name, count, stars)
                job = {"source": "CSV upload", "app_id": live.cache_key(data.hex()[:20000]),
                       "app_name": upload.name.rsplit(".", 1)[0], "country": None,
                       "reviews": df, "missing": missing}
        except sources.SourceError as e:
            status.update(label="Couldn't get the reviews", state="error")
            ss["live_error"] = ("error", "🚫", "Couldn't get the reviews", str(e))
            st.rerun()
        job.update(count=count, stars=stars, star_label=star_label)
        st.write(f"Got {ui.plural(len(job['reviews']), 'review')}.")

        # topic suggestions: own small cap; if used up, fall back to the standard topics
        status.update(label="AI is reading reviews and suggesting topics…")
        topics, note = suggest(job)
        status.update(label="Topics ready", state="complete")
    ss["job"], ss["topics"], ss["topic_notes"] = job, topics, note
    ss["topics_ver"] = ss.get("topics_ver", 0) + 1
    st.rerun()


def safe_record(action, job, n_reviews, stats):
    """Log the AI use to the user list. If the Sheet is down, still show the result."""
    try:
        accounts.record(user["email"], user["name"], action, job["app_name"], job["source"],
                        n_reviews, stats, live.cost_usd(stats))
    except Exception:
        st.caption("(Couldn't update the user list just now.)")


def suggest(job):
    """AI topic suggestions (cached; own daily cap). Returns (topics, note)."""
    key = live.cache_key("suggest", job["source"], job["app_id"], job["count"], job["stars"])
    cached = live.cache_load("suggest", key)
    if cached:
        return cached["topics"], ["Topics loaded from an earlier run (no AI used)."]
    try:
        limit = accounts.check_limit(user["email"], "topic_suggestion")
    except Exception:
        limit = "We couldn't check the suggestion limit."
    if limit:
        return live.standard_topics(), [limit + " Showing the standard topics instead."]
    try:
        client = live.make_client(accounts.api_key())
        topics, stats = live.suggest_topics(client, job["app_name"], job["reviews"])
    except Exception:
        return live.standard_topics(), ["The AI couldn't suggest topics just now, so the "
                                        "standard topics are shown. You can edit them."]
    safe_record("topic_suggestion", job, len(job["reviews"]), stats)
    live.cache_save("suggest", key, {"topics": topics})
    return topics, []


# =====================================================================
# Live tab, step 2: review and approve the topics
# =====================================================================

SEP = "  •  "


def step_topics():
    job = ss["job"]
    top_l, top_r = st.columns([3, 1.3], vertical_alignment="center")
    top_l.markdown("### Review the topics")
    if top_r.button("Start over", key="restart1", use_container_width=True):
        reset_live()
        st.rerun()
    source_chips(job)
    if job.get("missing"):
        st.caption("Your file has no " + ", ".join(
            {"rating": "star ratings", "thumbs_up": "helpful counts", "date": "dates"}[m]
            for m in job["missing"]) + " — those parts of the report will be blank.")
    for n in ss.get("topic_notes") or []:
        st.info(n, icon="ℹ️")

    st.html('<div class="ra-note">Read the sample reviews, then <b>rename</b> (edit a name), '
            '<b>merge</b> (give two topics the same name), <b>delete</b> (tick a row, then the bin '
            'icon) or <b>add</b> (the + row). Praise, Other and Unclear always stay and are never '
            'ranked. <b>Nothing is sorted until you click Approve topics.</b></div>')

    table = pd.DataFrame([{"topic": t["topic"], "definition": t["definition"],
                           "samples": SEP.join(t["samples"])} for t in ss["topics"]])
    edited = st.data_editor(
        table, key=f"topics_editor_{ss.get('topics_ver', 0)}", num_rows="dynamic",
        hide_index=True, use_container_width=True,
        column_config={
            "topic": st.column_config.TextColumn("Topic", required=True, max_chars=40,
                                                 width="medium"),
            "definition": st.column_config.TextColumn("One-line definition", width="large"),
            "samples": st.column_config.TextColumn("Sample reviews (read-only)", width="large",
                                                   disabled=True)})

    with st.expander("Read the sample reviews in full", expanded=True):
        with_samples = [t for t in ss["topics"] if t["samples"]]
        if not with_samples:
            st.caption("No samples for these topics (samples come with AI suggestions).")
        cols = st.columns(2)
        for i, t in enumerate(with_samples):
            with cols[i % 2]:
                st.markdown(f"**{ui.esc(t['topic'])}** — {ui.esc(t['definition'])}")
                st.html("".join(ui.review_card({"text": s}, show_reason=False)
                                for s in t["samples"]))

    b1, b2, b3, b4 = st.columns(4)
    if b1.button("Use standard topics", use_container_width=True):
        ss["topics"] = live.standard_topics()
        ss["topic_notes"] = ["Standard topics loaded. Edit them, then approve."]
        ss["topics_ver"] += 1
        st.rerun()
    b2.download_button("Download topics as Excel", topics_to_excel(rows_from_editor(edited)),
                       file_name=f"{job['app_name']}_topics.xlsx", use_container_width=True,
                       mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    with b3.popover("Upload edited Excel", use_container_width=True):
        f = st.file_uploader("Your edited topics (.xlsx)", type=["xlsx"],
                             key=f"xl_{ss.get('topics_ver', 0)}")
        if f is not None:
            try:
                ss["topics"] = topics_from_excel(f)
                ss["topic_notes"] = ["Loaded your topics from Excel. Check them, then approve."]
                ss["topics_ver"] += 1
                st.rerun()
            except Exception as e:
                st.error(f"Couldn't read that file. {e}")
    approve = b4.button("Approve topics", type="primary", icon=":material/check:",
                        use_container_width=True)
    st.html(f'<div class="ra-note" style="text-align:right">⏱ {EARLY_VERSION_LINE}</div>')

    if approve:
        topics, notes = live.check_topics(rows_from_editor(edited))
        if not [t for t in topics if t["topic"] not in live.NOT_RANKED] or len(topics) > 15:
            st.error(notes[-1])
            return
        run_analysis(job, topics, notes)


def rows_from_editor(edited):
    rows = []
    for _, r in edited.iterrows():
        samples = [s for s in str(r.get("samples") or "").split(SEP.strip()) if s.strip()]
        rows.append({"topic": r.get("topic") or "", "definition": r.get("definition") or "",
                     "samples": [s.strip() for s in samples]})
    return rows


def run_analysis(job, topics, notes):
    key = live.cache_key("analysis", job["source"], job["app_id"], job["count"], job["stars"],
                         live.topics_fingerprint(topics), accounts.today())
    cached = live.cache_load("analysis", key)
    if cached:
        result = cached
        result["from_cache"] = True
    else:
        try:
            limit = accounts.check_limit(user["email"], "analysis")
        except Exception:
            limit = "We couldn't check today's limits. Please try again in a minute."
        if limit:
            ui.state("warn", "⏳", "Daily limit reached", limit)
            return
        with run_with_status(f"Sorting {ui.plural(len(job['reviews']), 'review')} "
                             f"into {len(topics)} topics…") as status:
            bar = st.progress(0.0, text="Starting…")
            client = live.make_client(accounts.api_key())
            try:
                classified, s1 = live.classify_reviews(
                    client, job["app_name"], job["reviews"], topics,
                    progress=lambda d, n: bar.progress(d / n, text=f"Batch {d} of {n}"))
            except Exception:
                status.update(label="The AI didn't answer", state="error")
                ui.state("error", "⚠️", "The AI didn't answer",
                         "Nothing was counted toward your limit. Please try again in a minute.")
                return
            st.write("Writing key findings…")
            counts = [{"topic": k, "count": int(v), "pct": round(100 * v / len(classified), 1)}
                      for k, v in classified["final_topic"].value_counts().items()]
            try:
                insights, s2 = live.write_insights(client, job["app_name"], classified, counts)
            except Exception:
                insights, s2 = [], live.new_stats()
            stats = live.merge_stats(s1, s2)
            stats["failed_reviews"] = s1.get("failed_reviews", 0)
            safe_record("analysis", job, len(classified), stats)
            status.update(label="Done", state="complete")
        result = {"id": key, "meta": {k: v for k, v in job.items() if k != "reviews"},
                  "topics": topics, "classified": classified.to_dict("records"),
                  "insights": insights, "stats": stats,
                  "analysed_at": datetime.now(accounts.IST).strftime("%d %b %Y, %H:%M IST")}
        live.cache_save("analysis", key, result)
        result["from_cache"] = False
    result["notes"] = notes
    ss["result"] = result
    st.rerun()


# =====================================================================
# Live tab, step 3: results
# =====================================================================

def step_results():
    res = ss["result"]
    meta = res["meta"]
    df = pd.DataFrame(res["classified"])
    job_view = {**meta, "reviews": df}

    top_l, top_r = st.columns([3, 1.3], vertical_alignment="center")
    top_l.markdown(f"### {ui.esc(meta['app_name'])}: what to fix first")
    if top_r.button("New analysis", icon=":material/add:", key="restart2", type="primary",
                    use_container_width=True):
        reset_live()
        st.rerun()
    source_chips(job_view, [(f"Analysed {res['analysed_at']}", "")])
    for n in res.get("notes") or []:
        st.caption(n)

    s = res["stats"]
    if res.get("from_cache"):
        st.html('<div class="ra-cost">Loaded from cache: no new AI calls, not counted toward '
                'your limit.</div>')
    else:
        st.html(f'<div class="ra-cost">This run: {ui.plural(s["ai_calls"], "AI call")} · '
                f'{s["tokens_in"]:,} tokens in / {s["tokens_out"]:,} out · '
                f'about ${live.cost_usd(s):.3f}'
                + (f' · {ui.plural(s["failed_reviews"], "review")} marked Unclear because the '
                   f'AI answer couldn\'t be read' if s.get("failed_reviews") else "") + '</div>')

    ranked_topics = [t["topic"] for t in res["topics"] if t["topic"] not in live.NOT_RANKED]
    kpi_slot = st.container()

    t_over, t_rev, t_check = st.tabs(["Overview", "Reviews", "Check the AI"])
    with t_over:
        ui.section("Severity", "How serious is each topic? 1 = minor, 2 = moderate, "
                   "3 = serious. Priority score = number of reviews × severity.")
        severity = {}
        with st.container(border=True):
            cols = st.columns(3)
            for i, t in enumerate(ranked_topics):
                severity[t] = cols[i % 3].select_slider(
                    t, options=[1, 2, 3], value=1, key=f"sev_{res['id']}_{t}",
                    format_func=lambda v: f"{v} {ui.SEVERITY_WORDS[v]}")
        df["severity"] = df["final_topic"].map(severity)      # Praise/Other/Unclear -> empty
        ranking = rank_topics(df, meta["app_name"]) if df["severity"].notna().any() \
            else pd.DataFrame()

        ui.section("Complaint ranking", "Topics ranked by priority score. Red = serious, "
                   "amber = moderate.")
        if ranking.empty:
            ui.state("empty", "🎉", "No complaints found",
                     "Every review was Praise, Other or Unclear.")
        else:
            c1, c2 = st.columns([1.15, 1])
            with c1:
                ui.ranking_chart(ranking)
            with c2:
                ui.ranking_table(ranking)

        ui.section("Key findings", "Written by AI from these results. Check the numbers "
                   "against the ranking before acting on them.", badge="AI-written")
        ui.insights(res.get("insights"))

        out = df.drop(columns=["severity"]).copy()
        out["severity"] = out["final_topic"].map(severity)
        st.download_button("Download all reviews with topics (CSV)",
                           out.to_csv(index=False).encode("utf-8-sig"),
                           file_name=f"{meta['app_name']}_reviews_analysed.csv",
                           mime="text/csv", icon=":material/download:")

    with kpi_slot:
        ui.kpi_cards(ui.standard_kpis(df, ranking if not ranking.empty else
                                      pd.DataFrame(columns=["topic"])))

    with t_rev:
        if not ranking.empty:
            ui.section("Real reviews behind each topic",
                       "The 5 reviews most other users agreed with (👍) for each topic.")
            ui.top_reviews(df, ranking)
        ui.section("Review explorer", "Search and filter every analysed review.")
        ui.review_explorer(df, key=f"ex_{res['id']}")

    with t_check:
        trust_test(df, [t["topic"] for t in res["topics"]], res["id"])


def trust_test(df, topic_names, seed):
    ui.section("Check the AI", "Label 20 random reviews yourself without seeing the AI's "
               "answer. Then compare.")
    sample = live.trust_sample(df, 20, seed=seed)
    with st.form(f"trust_{seed}"):
        answers = {}
        for i, (idx, r) in enumerate(sample.iterrows(), 1):
            st.html(ui.review_card({"text": r["text"], "rating": r.get("rating"),
                                    "date": r.get("date"), "thumbs_up": r.get("thumbs_up")},
                                   show_reason=False))
            answers[idx] = st.selectbox(f"Your topic for review {i}", topic_names, index=None,
                                        placeholder="Pick a topic", key=f"tr_{seed}_{idx}",
                                        label_visibility="collapsed")
        done = st.form_submit_button("Compare with the AI", type="primary")
    if done:
        picked = {i: a for i, a in answers.items() if a}
        if not picked:
            st.warning("Pick a topic for at least one review first.")
            return
        rows = [{"Review": df.loc[i, "text"], "You": a, "AI": df.loc[i, "final_topic"]}
                for i, a in picked.items()]
        agree = sum(r["You"] == r["AI"] for r in rows)
        ui.kpi_cards([
            {"k": "Agreement", "v": f"{agree / len(rows):.0%}",
             "s": f"{agree} of {ui.plural(len(rows), 'review')} you labelled"},
            {"k": "Disagreements", "v": str(len(rows) - agree)}])
        dis = pd.DataFrame([r for r in rows if r["You"] != r["AI"]])
        if dis.empty:
            st.success("You and the AI agreed on every review you labelled.")
        else:
            st.markdown("**Where you and the AI disagreed**")
            st.dataframe(dis, hide_index=True, use_container_width=True,
                         column_config={"Review": st.column_config.TextColumn(width="large")})


with tab_live:
    if ss.get("result"):
        step_results()
    elif ss.get("job"):
        step_topics()
    else:
        step_input()


# =====================================================================
# Example: Kuku (saved results, open to everyone, never calls the AI)
# =====================================================================

@st.cache_data
def load_kuku():
    reviews = pd.read_csv("data/reviews_classified.csv")
    with open("eval/results_v1.json", encoding="utf-8") as f:
        eval_v1 = json.load(f)
    try:
        with open("data/insights_kuku.json", encoding="utf-8") as f:
            insights = json.load(f)["insights"]
    except FileNotFoundError:
        insights = []
    return reviews, eval_v1, insights


def chart_style(fig, height):
    fig.update_layout(height=height, margin=dict(l=10, r=10, t=10, b=10),
                      plot_bgcolor="rgba(0,0,0,0)", paper_bgcolor="rgba(0,0,0,0)",
                      barcornerradius=4, bargap=0.35, font=dict(family="Inter, sans-serif"))
    fig.update_xaxes(showgrid=True, gridcolor="rgba(100,116,139,.12)", zeroline=False)
    fig.update_yaxes(showgrid=False)
    return fig


with tab_kuku:
    reviews, eval_v1, kuku_insights = load_kuku()
    ui.hero("Example report · no sign-in needed",
            "Kuku FM & Kuku TV: what users complain about most",
            "1,000 recent Google Play reviews of Kuku's two apps, sorted by AI into topics "
            "Arnav defined, and ranked by number of reviews × severity.")

    app_choice = st.segmented_control("App", ["All apps", "Kuku FM", "Kuku TV"],
                                      default="All apps", key="kuku_app", required=True,
                                      label_visibility="collapsed")
    data = reviews if app_choice == "All apps" else reviews[reviews["app"] == app_choice]
    ranking = rank_topics(data, app_choice)

    ui.chips([("Source: Google Play (IN)", "blue"),
              (f"{ui.plural(len(data), 'review')}, newest first", ""),
              (date_range_text(data), ""),
              (f"AI vs human agreement: {eval_v1['overall_agreement']:.0%}", ""),
              ("Model: claude-haiku-5-5", "")])
    ui.kpi_cards(ui.standard_kpis(data, ranking))

    k_over, k_rev, k_cmp, k_unc, k_eval = st.tabs(
        ["Overview", "Reviews", "Compare apps", "Unclear", "How we checked the AI"])

    with k_over:
        ui.section("Complaint ranking", "Priority score = number of reviews × severity. "
                   "Severity is fixed per topic by Arnav: autopay 3, technical 2, the rest 1. "
                   "Praise, other and unclear are not ranked.")
        c1, c2 = st.columns([1.15, 1])
        with c1:
            ui.ranking_chart(ranking)
        with c2:
            ui.ranking_table(ranking)
        ui.section("Key findings", "Written by AI from all 1,000 reviews (both apps "
                   "together), so it doesn't change with the app filter.", badge="AI-written")
        ui.insights(kuku_insights)

    with k_rev:
        ui.section("Real reviews behind each topic",
                   "Within a topic severity is the same, so the reviews most other users "
                   "agreed with (👍) are shown first.")
        ui.top_reviews(data, ranking, show_app=True)
        ui.section("Review explorer", "Search and filter every review.")
        ui.review_explorer(data, key=f"kuku_ex_{app_choice}", show_app=True)

    with k_cmp:
        ui.section("Topic share: Kuku FM vs Kuku TV",
                   "% of each app's reviews in each topic (all topics, including praise and "
                   "unclear). The app filter above does not apply here.")
        share = (reviews.groupby("app")["final_topic"].value_counts(normalize=True)
                 .mul(100).round(1).rename("pct").reset_index())
        share["final_topic"] = share["final_topic"].map(ui.label)
        order = share.groupby("final_topic")["pct"].max().sort_values().index.tolist()
        fig = px.bar(share, x="pct", y="final_topic", color="app", barmode="group",
                     orientation="h", color_discrete_map=APP_COLOURS,
                     category_orders={"final_topic": order[::-1]},
                     labels={"pct": "% of that app's reviews", "final_topic": "", "app": "App"})
        fig = chart_style(fig, 480)
        fig.update_layout(margin=dict(t=40), legend=dict(orientation="h", yanchor="bottom",
                                                         y=1.01, x=0, title=None))
        st.plotly_chart(fig, use_container_width=True, config={"displayModeBar": False})
        table = share.pivot(index="final_topic", columns="app", values="pct").fillna(0)
        table = table.sort_values(table.columns[0], ascending=False)
        table.index.name = "Topic"
        st.dataframe(table, use_container_width=True,
                     column_config={a: st.column_config.NumberColumn(a, format="%.1f%%")
                                    for a in table.columns})

    with k_unc:
        unclear = data[data["final_topic"] == "unclear"]
        by_threshold = int((unclear["ai_topic"] != "unclear").sum())
        ui.section(f"Reviews the tool refused to guess on ({len(unclear)})",
                   "A review goes here if the AI chose 'unclear' itself, or its confidence was "
                   "below 0.6 (Arnav's rule). These are left out of the ranking.")
        st.write(f"{len(unclear) - by_threshold} chosen as unclear by the AI · "
                 f"{by_threshold} sent here because confidence < 0.6")
        t = unclear[["app", "rating", "date", "text", "ai_topic", "ai_confidence", "ai_reason"]].copy()
        t["ai_topic"] = t["ai_topic"].map(ui.label)
        st.dataframe(t.rename(columns={"app": "App", "rating": "Stars", "date": "Date",
                                       "text": "Review", "ai_topic": "AI's first guess",
                                       "ai_confidence": "Confidence", "ai_reason": "AI reason"}),
                     hide_index=True, use_container_width=True)

    with k_eval:
        ui.section("How we checked the AI",
                   "Arnav hand-labelled 60 reviews (2 apps × 5 star levels × 6) before seeing "
                   "any AI output. The AI then labelled the same 60, and we compared them.")
        n = eval_v1["n_reviews"]
        ui.kpi_cards([
            {"k": "Overall agreement", "v": f"{eval_v1['overall_agreement']:.0%}",
             "s": f"{round(eval_v1['overall_agreement'] * n)} of {n} reviews"},
            {"k": "When AI didn't say unclear", "v": f"{eval_v1['agreement_when_ai_not_unclear']:.0%}"},
            {"k": "AI sent to unclear", "v": str(eval_v1["ai_unclear_total"]),
             "s": f"Arnav labelled {eval_v1['arnav_unclear_total']} as unclear"},
            {"k": "Classifier failures", "v": str(eval_v1["classifier_failures"])}])
        st.markdown("**v1 vs v2:** only v1 was run. Arnav reviewed all 12 disagreements and "
                    "judged each one 'I was wrong', so no taxonomy rule needed changing, and he "
                    "chose to skip v2. Scored against those corrected labels v1 would be 100%, "
                    "but only because the corrections are the AI's own answers, so the honest "
                    "number is the 80% above. On the harder reviews (not praise or autopay) "
                    "agreement was about 62%.")
        ui.section("Per-topic precision and recall",
                   "Precision: when the AI says X, how often Arnav agreed. Recall: when Arnav "
                   "said X, how often the AI agreed.")
        st.dataframe(pd.DataFrame(eval_v1["per_topic"]), hide_index=True,
                     use_container_width=True)
        ui.section("Confusion matrix", "Rows = Arnav, columns = AI.")
        st.dataframe(pd.DataFrame(eval_v1["confusion_matrix"]).fillna(0).astype(int),
                     use_container_width=True)
        ui.section("3 example disagreements")
        for d in eval_v1["disagreements"][:3]:
            st.markdown(f"> {d['text']}  \n**Arnav:** {ui.label(d['my_topic'])} · **AI:** "
                        f"{ui.label(d['final_topic'])} (confidence {d['ai_confidence']}) · "
                        f"*AI reason:* {d['ai_reason']}")
        st.caption("All 12 disagreements: eval/disagreements_v1.csv · Full write-up: "
                   "eval/EVAL_REPORT.md")
