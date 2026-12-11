"""
ui.py — the look of the app: one place for styles and reusable visual pieces.

Both tabs ("Analyse any app" and "Example: Kuku") are drawn with these same pieces, so they
look the same. Nothing here calls the AI or changes data — it only displays.

  css()                 : fonts, colours, cards, mobile layout
  header()              : product name bar
  kpi_cards()           : the row of headline numbers
  ranking_chart()       : topics by priority score, serious ones in red/amber
  top_reviews()         : the most-upvoted real reviews per topic
  review_explorer()     : searchable, filterable table of every review
  insights()            : AI-written findings, clearly labelled
  state()               : friendly empty / error / limit / signed-out messages
  label(), plural()     : plain-English words ("Customer support", "1 review")
"""
import html

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

INK = "#0f172a"
MUTED = "#64748b"
PRIMARY = "#3451d1"
SEVERITY_COLOURS = {3: "#d6453d", 2: "#e08a1e", 1: "#2a78d6"}
SEVERITY_WORDS = {3: "Serious", 2: "Moderate", 1: "Minor"}


# ---------- words ----------

def plural(n, word, word_plural=None):
    """plural(1, 'review') -> '1 review'; plural(3, 'review') -> '3 reviews'."""
    n = int(n)
    return f"{n:,} {word if n == 1 else (word_plural or word + 's')}"


def label(topic):
    """'customer_support' -> 'Customer support'. Leaves already-nice names alone."""
    if topic is None or (isinstance(topic, float) and pd.isna(topic)):
        return "—"
    t = str(topic).replace("_", " ").strip()
    return t[:1].upper() + t[1:]


def stars(rating):
    if rating is None or pd.isna(rating):
        return ""
    r = int(rating)
    return "★" * r + "☆" * (5 - r)


def esc(text):
    return html.escape(str(text if text is not None else ""))


# ---------- styles ----------

def css():
    st.html("""
<style>
/* page width + spacing */
.block-container {max-width: 1180px; padding-top: 1.2rem; padding-bottom: 4rem;}
#MainMenu, footer, [data-testid="stDecoration"] {display: none !important;}
header[data-testid="stHeader"] {background: transparent; height: 0;}

/* brand bar */
.ra-brand {display:flex; align-items:center; gap:.65rem; padding:.25rem 0;}
.ra-logo {width:34px; height:34px; border-radius:10px; flex:none;
  background:linear-gradient(135deg,#3451d1 0%,#6a5cf0 100%);
  display:flex; align-items:center; justify-content:center; box-shadow:0 4px 14px rgba(52,81,209,.28);}
.ra-logo {gap:3px; align-items:flex-end; padding-bottom:9px; box-sizing:border-box;}
.ra-bar {width:4px; background:#fff; border-radius:2px; display:block;}
.ra-name {font-weight:700; font-size:1.05rem; color:#0f172a; letter-spacing:-.01em;}
.ra-tag {font-size:.72rem; font-weight:600; color:#3451d1; background:#e8ecfc;
  padding:.12rem .5rem; border-radius:999px; margin-left:.25rem;}
.ra-user {font-size:.85rem; color:#64748b; text-align:right; padding-top:.45rem;
  white-space:nowrap; overflow:hidden; text-overflow:ellipsis;}

/* tabs as clean navigation */
.stTabs [data-baseweb="tab-list"] {gap: 1.4rem; border-bottom: 1px solid #e3e6ee;}
.stTabs [data-baseweb="tab"] {padding: .55rem .1rem; font-weight: 600; color:#64748b;}
.stTabs [aria-selected="true"] {color:#0f172a;}

/* hero */
.ra-hero {padding: 2.2rem 0 1.1rem;}
.ra-eyebrow {font-size:.78rem; font-weight:700; letter-spacing:.08em; text-transform:uppercase;
  color:#3451d1; margin-bottom:.6rem;}
.ra-hero h1 {font-size: clamp(1.9rem, 4.2vw, 2.9rem); line-height:1.08; letter-spacing:-.03em;
  font-weight:700; color:#0f172a; margin:0 0 .8rem; padding:0; max-width: 760px;}
.ra-hero p {font-size:1.06rem; color:#475569; max-width:640px; margin:0;}

/* cards */
.ra-card {background:#fff; border:1px solid #e3e6ee; border-radius:14px; padding:1.1rem 1.2rem;
  box-shadow: 0 1px 2px rgba(15,23,42,.04);}
.ra-kpis {display:grid; grid-template-columns: repeat(5, minmax(0,1fr)); gap:.8rem; margin:.4rem 0 1rem;}
.ra-kpi {background:#fff; border:1px solid #e3e6ee; border-radius:14px; padding:.95rem 1.05rem;
  box-shadow:0 1px 2px rgba(15,23,42,.04); min-width:0;}
.ra-kpi .k {font-size:.78rem; color:#64748b; font-weight:600; margin-bottom:.35rem;}
.ra-kpi .v {font-size:1.6rem; font-weight:700; color:#0f172a; letter-spacing:-.02em; line-height:1.15;
  overflow:hidden; text-overflow:ellipsis; white-space:nowrap;}
.ra-kpi .v.small {font-size:1.12rem; white-space:normal; line-height:1.25;}
.ra-kpi .s {font-size:.76rem; color:#94a3b8; margin-top:.3rem;}
.ra-kpi.alert {border-color:#f3c9c5; background:linear-gradient(180deg,#fff 0%,#fff6f5 100%);}
@media (max-width: 980px) {.ra-kpis {grid-template-columns: repeat(3, minmax(0,1fr));}}
@media (max-width: 640px) {.ra-kpis {grid-template-columns: repeat(2, minmax(0,1fr));}
  .ra-kpi .v {font-size:1.3rem;} .ra-hero {padding-top:1.2rem;}}

/* section titles */
.ra-section {margin: 1.6rem 0 .6rem;}
.ra-section h3 {font-size:1.15rem; font-weight:700; color:#0f172a; margin:0; padding:0;}
.ra-section p {font-size:.88rem; color:#64748b; margin:.2rem 0 0;}

/* chips */
.ra-chips {display:flex; flex-wrap:wrap; gap:.4rem; margin:.2rem 0 .8rem;}
.ra-chip {font-size:.78rem; color:#334155; background:#fff; border:1px solid #e3e6ee;
  border-radius:999px; padding:.2rem .65rem; white-space:nowrap;}
.ra-chip b {color:#0f172a;}
.ra-chip.blue {background:#e8ecfc; border-color:#d5ddfa; color:#2a3fae;}
.ra-sev {display:inline-block; font-size:.72rem; font-weight:700; border-radius:6px;
  padding:.08rem .45rem; color:#fff;}

/* reviews */
.ra-review {background:#fff; border:1px solid #e3e6ee; border-radius:12px; padding:.8rem .95rem;
  margin-bottom:.55rem;}
.ra-review .meta {font-size:.76rem; color:#64748b; margin-bottom:.3rem;}
.ra-review .meta .st {color:#e0a41f; letter-spacing:.05em; font-size:.85rem;}
.ra-review .txt {font-size:.93rem; color:#0f172a; line-height:1.5;}
.ra-review .why {font-size:.76rem; color:#94a3b8; margin-top:.35rem;}

/* insights */
.ra-insight {background:#fff; border:1px solid #e3e6ee; border-left:4px solid #3451d1;
  border-radius:12px; padding:.85rem 1rem; margin-bottom:.6rem;}
.ra-insight .f {font-weight:650; color:#0f172a; font-size:.98rem;}
.ra-insight .e {font-size:.85rem; color:#475569; margin-top:.25rem;}
.ra-insight .a {font-size:.85rem; color:#0f172a; margin-top:.35rem;}
.ra-insight .a b {color:#3451d1;}
.ra-ai-badge {display:inline-block; font-size:.7rem; font-weight:700; color:#6b3fd1;
  background:#f1ebfd; border-radius:6px; padding:.1rem .45rem; margin-left:.4rem; vertical-align:middle;}

/* empty / error / limit states */
.ra-state {text-align:center; padding:2.2rem 1.2rem; border:1px dashed #d5d9e4; border-radius:16px;
  background:#fff; margin:.6rem 0 1rem;}
.ra-state .ic {font-size:1.8rem; margin-bottom:.4rem;}
.ra-state .t {font-weight:700; font-size:1.05rem; color:#0f172a;}
.ra-state .b {color:#64748b; font-size:.92rem; max-width:560px; margin:.35rem auto 0;}
.ra-state.error {border:1px solid #f3c9c5; background:#fff8f7;}
.ra-state.warn {border:1px solid #f4dcae; background:#fffaf0;}

/* how it works */
.ra-steps {display:grid; grid-template-columns:repeat(3,minmax(0,1fr)); gap:.8rem; margin-top:.4rem;}
.ra-step {background:#fff; border:1px solid #e3e6ee; border-radius:14px; padding:1rem 1.1rem;}
.ra-step .n {width:26px; height:26px; border-radius:8px; background:#e8ecfc; color:#3451d1;
  font-weight:700; font-size:.85rem; display:flex; align-items:center; justify-content:center; margin-bottom:.5rem;}
.ra-step .t {font-weight:650; color:#0f172a; font-size:.95rem;}
.ra-step .b {color:#64748b; font-size:.85rem; margin-top:.2rem;}
@media (max-width: 640px) {.ra-steps {grid-template-columns: 1fr;}}

.ra-note {font-size:.84rem; color:#64748b;}
.ra-cost {font-size:.78rem; color:#94a3b8; margin-top:-.4rem;}
[data-testid="stExpander"] details {background:#fff; border-radius:12px;}
[data-testid="stForm"], [data-testid="stVerticalBlockBorderWrapper"] {background:#fff;}
</style>""")


# ---------- building blocks ----------

# logo: three bars of a bar chart, drawn with plain HTML (no image file needed)
LOGO = ('<span class="ra-bar" style="height:9px"></span><span class="ra-bar" style="height:16px">'
        '</span><span class="ra-bar" style="height:6px"></span>')


def brand():
    st.html(f'<div class="ra-brand"><div class="ra-logo">{LOGO}</div>'
            f'<span class="ra-name">App Review Analyser</span><span class="ra-tag">Beta</span></div>')


def hero(eyebrow, title, body):
    st.html(f'<div class="ra-hero"><div class="ra-eyebrow">{esc(eyebrow)}</div>'
            f'<h1>{esc(title)}</h1><p>{esc(body)}</p></div>')


def section(title, subtitle=None, badge=None):
    b = f'<span class="ra-ai-badge">{esc(badge)}</span>' if badge else ""
    sub = f"<p>{esc(subtitle)}</p>" if subtitle else ""
    st.html(f'<div class="ra-section"><h3>{esc(title)}{b}</h3>{sub}</div>')


def chips(items):
    """items: list of (text, style) — style '' or 'blue'."""
    st.html('<div class="ra-chips">' + "".join(
        f'<span class="ra-chip {s}">{t}</span>' for t, s in items) + "</div>")


def kpi_cards(items):
    """items: list of dicts {k: label, v: value, s: small note, small: bool, alert: bool}."""
    cards = []
    for it in items:
        cls = "ra-kpi alert" if it.get("alert") else "ra-kpi"
        vcls = "v small" if it.get("small") else "v"
        cards.append(f'<div class="{cls}"><div class="k">{esc(it["k"])}</div>'
                     f'<div class="{vcls}" title="{esc(it["v"])}">{esc(it["v"])}</div>'
                     f'<div class="s">{esc(it.get("s", ""))}</div></div>')
    st.html('<div class="ra-kpis">' + "".join(cards) + "</div>")


def state(kind, icon, title, body=""):
    """kind: 'empty' | 'error' | 'warn'."""
    st.html(f'<div class="ra-state {kind}"><div class="ic">{icon}</div>'
            f'<div class="t">{esc(title)}</div><div class="b">{esc(body)}</div></div>')


def how_it_works():
    steps = [("1", "Fetch reviews", "Paste a Google Play or App Store link, or upload a CSV. "
                                    "We pull the newest reviews."),
             ("2", "Approve the topics", "AI suggests topics with real example reviews. "
                                         "Rename, merge, delete or add, then approve."),
             ("3", "See what to fix first", "Every review is sorted into a topic and ranked by "
                                            "number of reviews × severity.")]
    st.html('<div class="ra-steps">' + "".join(
        f'<div class="ra-step"><div class="n">{n}</div><div class="t">{t}</div>'
        f'<div class="b">{b}</div></div>' for n, t, b in steps) + "</div>")


def sev_badge(sev):
    sev = int(sev)
    return (f'<span class="ra-sev" style="background:{SEVERITY_COLOURS[sev]}">'
            f'{SEVERITY_WORDS[sev]} · {sev}</span>')


# ---------- KPIs from real data ----------

def standard_kpis(df, ranking):
    """The 5 headline numbers, computed only from the analysed reviews."""
    total = len(df)
    has_stars = df["rating"].notna().any()
    neg = (df["rating"] <= 2).mean() if has_stars else None
    unclear = (df["final_topic"].astype(str).str.lower() == "unclear").mean() if total else 0
    top = ranking.iloc[0] if len(ranking) else None
    return [
        {"k": "Reviews analysed", "v": f"{total:,}"},
        {"k": "Negative (1–2★)", "v": f"{neg:.0%}" if neg is not None else "—",
         "s": "of all reviews" if neg is not None else "no star ratings in file"},
        {"k": "Topics ranked", "v": str(len(ranking)), "s": "praise, other, unclear not ranked"},
        {"k": "Top issue", "v": label(top["topic"]) if top is not None else "—", "small": True,
         "s": f"{plural(top['count'], 'review')} · score {int(top['priority_score'])}"
              if top is not None else "", "alert": top is not None and top["avg_severity"] >= 3},
        {"k": "Unclear", "v": f"{unclear:.0%}", "s": "the AI refused to guess"},
    ]


# ---------- charts ----------

def ranking_chart(ranking, height=None):
    r = ranking.sort_values("priority_score")
    colours = [SEVERITY_COLOURS[int(s)] for s in r["avg_severity"]]
    fig = go.Figure(go.Bar(
        x=r["priority_score"], y=[label(t) for t in r["topic"]], orientation="h",
        marker=dict(color=colours, cornerradius=5), text=r["priority_score"],
        textposition="outside", cliponaxis=False,
        customdata=list(zip(r["count"], r["avg_severity"].astype(int),
                            [SEVERITY_WORDS[int(s)] for s in r["avg_severity"]])),
        hovertemplate="<b>%{y}</b><br>Priority score %{x}<br>%{customdata[0]} reviews × "
                      "severity %{customdata[1]} (%{customdata[2]})<extra></extra>"))
    fig.update_layout(
        height=height or max(220, 44 * len(r) + 40), margin=dict(l=4, r=34, t=6, b=6),
        plot_bgcolor="rgba(0,0,0,0)", paper_bgcolor="rgba(0,0,0,0)", bargap=0.38,
        font=dict(family="Inter, sans-serif", size=13, color=INK), showlegend=False,
        xaxis=dict(showgrid=True, gridcolor="rgba(100,116,139,.12)", zeroline=False,
                   title=None, fixedrange=True),
        yaxis=dict(showgrid=False, title=None, fixedrange=True, automargin=True))
    st.plotly_chart(fig, use_container_width=True, config={"displayModeBar": False})
    st.html('<div class="ra-chips">' + "".join(
        f'<span class="ra-chip">{sev_badge(s)}</span>' for s in (3, 2, 1)) +
        '<span class="ra-chip">Priority score = reviews × severity</span></div>')


def ranking_table(ranking):
    t = ranking.copy()
    t["Topic"] = t["topic"].map(label)
    t["Severity"] = t["avg_severity"].astype(int).map(lambda s: f"{SEVERITY_WORDS[s]} ({s})")
    st.dataframe(
        t[["rank", "Topic", "count", "share_of_all_reviews_pct", "Severity", "priority_score"]],
        hide_index=True, use_container_width=True,
        column_config={
            "rank": st.column_config.NumberColumn("#", width="small"),
            "count": st.column_config.NumberColumn("Reviews"),
            "share_of_all_reviews_pct": st.column_config.ProgressColumn(
                "% of all reviews", format="%.1f%%", min_value=0,
                max_value=float(max(t["share_of_all_reviews_pct"].max(), 1))),
            "priority_score": st.column_config.NumberColumn("Priority score")})


# ---------- reviews ----------

def review_card(r, show_app=False, show_reason=True):
    bits = []
    if r.get("rating") is not None and not pd.isna(r.get("rating")):
        bits.append(f'<span class="st">{stars(r["rating"])}</span>')
    if show_app and r.get("app"):
        bits.append(esc(r["app"]))
    if r.get("date") and not pd.isna(r.get("date")):
        bits.append(esc(r["date"]))
    bits.append(f'👍 {int(r.get("thumbs_up") or 0)}')
    why = (f'<div class="why">AI reason: {esc(r["ai_reason"])}</div>'
           if show_reason and r.get("ai_reason") and not pd.isna(r.get("ai_reason")) else "")
    return (f'<div class="ra-review"><div class="meta">{" · ".join(bits)}</div>'
            f'<div class="txt">{esc(r["text"])}</div>{why}</div>')


def top_reviews(df, ranking, show_app=False, n=5):
    """The n most-upvoted real reviews behind each ranked topic."""
    for _, row in ranking.iterrows():
        sub = (df[df["final_topic"] == row["topic"]]
               .sort_values(["thumbs_up", "rating", "date"], ascending=[False, True, False],
                            na_position="last").head(n))
        sev = int(row["avg_severity"])
        with st.expander(f"#{row['rank']}  {label(row['topic'])} · {plural(row['count'], 'review')}"
                         f" · {SEVERITY_WORDS[sev].lower()} ({sev})"):
            st.html("".join(review_card(r, show_app) for _, r in sub.iterrows()))


def review_explorer(df, key, show_app=False):
    """Searchable, filterable table of every analysed review."""
    c1, c2, c3 = st.columns([2, 1.4, 1])
    query = c1.text_input("Search reviews", placeholder="e.g. refund, crash, ads",
                          key=f"{key}_q")
    topic_opts = sorted(df["final_topic"].dropna().unique(), key=lambda t: label(t))
    topics = c2.multiselect("Topic", topic_opts, format_func=label, key=f"{key}_t",
                            placeholder="All topics")
    star_opts = sorted(int(s) for s in df["rating"].dropna().unique())
    chosen_stars = c3.multiselect("Stars", star_opts, format_func=lambda s: f"{s}★",
                                  key=f"{key}_s", placeholder="All") if star_opts else []
    view = df
    dates = pd.to_datetime(df["date"], errors="coerce")
    if dates.notna().any() and dates.min().date() < dates.max().date():
        lo, hi = dates.min().date(), dates.max().date()
        picked = st.date_input("Date range", (lo, hi), min_value=lo, max_value=hi,
                               key=f"{key}_d")
        if isinstance(picked, (list, tuple)) and len(picked) == 2:
            keep = (dates.dt.date >= picked[0]) & (dates.dt.date <= picked[1])
            view = view[keep.fillna(False)]
    if query:
        view = view[view["text"].astype(str).str.contains(query, case=False, regex=False)]
    if topics:
        view = view[view["final_topic"].isin(topics)]
    if chosen_stars:
        view = view[view["rating"].isin(chosen_stars)]

    st.caption(f"Showing {plural(len(view), 'review')} of {len(df):,}")
    if view.empty:
        state("empty", "🔎", "No reviews match these filters", "Try a different word or clear a filter.")
        return
    cols = (["app"] if show_app else []) + ["date", "rating", "final_topic", "text", "thumbs_up",
                                            "ai_reason"]
    t = view[cols].copy()
    t["final_topic"] = t["final_topic"].map(label)
    t["rating"] = t["rating"].map(stars)
    st.dataframe(t, hide_index=True, use_container_width=True, height=420, column_config={
        "app": "App", "date": "Date", "rating": "Stars", "final_topic": "Topic",
        "text": st.column_config.TextColumn("Review", width="large"),
        "thumbs_up": st.column_config.NumberColumn("👍", width="small"),
        "ai_reason": st.column_config.TextColumn("AI reason", width="medium")})


def insights(items):
    if not items:
        state("empty", "💡", "No insights yet")
        return
    st.html("".join(
        f'<div class="ra-insight"><div class="f">{esc(i["finding"])}</div>'
        f'<div class="e">{esc(i["evidence"])}</div>'
        f'<div class="a"><b>Suggested action:</b> {esc(i["action"])}</div></div>' for i in items))
