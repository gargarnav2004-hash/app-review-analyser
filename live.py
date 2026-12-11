"""
live.py — the AI steps for the "Analyse any app" tab.

  1. suggest_topics()  : Claude reads ~50 reviews and suggests 5-8 topics, each with a one-line
                         definition and 2-3 real sample reviews. Praise / Other / Unclear are
                         always added by code.
  2. classify_reviews(): sorts every review into the APPROVED topics, in batches of 20.
                         Same rules as the Kuku classifier (classify.py): short review ids,
                         a strict answer format, Arnav's unclear rule (unclear if the AI says
                         so OR confidence < 0.6). If an answer can't be read, it retries once,
                         then marks those reviews Unclear — it never guesses.
  3. write_insights()  : 3-5 key findings + suggested actions, written by AI from the results.
                         Always shown labelled "AI-written".

Every function returns how many AI calls and tokens it used, so the app can show the cost.
Results are cached on disk by app + review count + star filter + topics, so the same
analysis twice costs nothing.

Severity is NOT decided by the AI. The user sets it with sliders (1-3) in the app.
"""
import hashlib
import json
import os
import random
from concurrent.futures import ThreadPoolExecutor, as_completed

import anthropic
import pandas as pd

import classify
from classify import BATCH_SIZE, MODEL, call_claude, validate

CACHE_DIR = "data/cache"
SUGGEST_SAMPLE = 50
PARALLEL_BATCHES = 4                      # batches sent at the same time (faster, same cost)
PRICE_IN, PRICE_OUT = 0.10, 0.50          # US$ per million tokens for claude-haiku-5-5

# Always present, never ranked (Arnav: praise / other / unclear are "do not consider")
FIXED_TOPICS = {
    "Praise": "Positive feedback with no complaint.",
    "Other": "Feedback that fits none of the other topics.",
    "Unclear": "Too vague, off-topic or unreadable to tell what the user means.",
}
NOT_RANKED = set(FIXED_TOPICS)

STANDARD_TOPICS = [
    ("Pricing & payments", "Prices, subscriptions, unexpected charges, refunds, payment failures."),
    ("Bugs & technical issues", "Crashes, freezing, loading problems, login errors, things not working."),
    ("Content", "What is available: quality, variety, missing or locked content."),
    ("Ads", "Too many ads, ads that interrupt, ads that are hard to close."),
    ("Customer support", "Trying to reach the company, slow or unhelpful replies, no response."),
]


# ---------- helpers ----------

def make_client(api_key):
    return anthropic.Anthropic(api_key=api_key, max_retries=2)


def new_stats():
    return {"ai_calls": 0, "tokens_in": 0, "tokens_out": 0}


def add_usage(stats, usage):
    stats["ai_calls"] += 1
    if usage is not None:
        stats["tokens_in"] += usage.input_tokens
        stats["tokens_out"] += usage.output_tokens


def cost_usd(stats):
    return stats["tokens_in"] / 1e6 * PRICE_IN + stats["tokens_out"] / 1e6 * PRICE_OUT


def merge_stats(*all_stats):
    out = new_stats()
    for s in all_stats:
        for k in out:
            out[k] += (s or {}).get(k, 0)
    return out


def ask_json(client, system, user, schema, stats, max_tokens=4000):
    """One AI call that must return JSON matching `schema`. Retries once if unreadable."""
    for attempt in (1, 2):
        try:
            resp = client.messages.create(
                model=MODEL, max_tokens=max_tokens, system=system,
                output_config={"effort": "low",
                               "format": {"type": "json_schema", "schema": schema}},
                messages=[{"role": "user", "content": user}])
            add_usage(stats, resp.usage)
            text = next((b.text for b in resp.content if b.type == "text"), "")
            return json.loads(text)
        except (json.JSONDecodeError, anthropic.APIError, KeyError, TypeError):
            if attempt == 2:
                raise


def fixed_topic_rows():
    return [{"topic": n, "definition": d, "samples": []} for n, d in FIXED_TOPICS.items()]


# ---------- 1. Suggest topics ----------

SUGGEST_SYSTEM = (
    "You help a product manager understand app store reviews. Reviews may be in English, Hindi, "
    "Hinglish or other languages: read them as they are. "
    "Suggest the 5 to 8 most useful topics for sorting ALL of this app's reviews, so the team "
    "can see what users complain about or ask for. Topics must not overlap. "
    "Name each topic in plain English, 1-4 words, sentence case (for example 'Customer support', "
    "'Too many ads'). Give each a one-line definition a person could sort reviews with. "
    "For each topic list 2 or 3 review ids that clearly fit it. "
    "Do NOT suggest Praise, Other or Unclear topics: those are added automatically. "
    "Also list up to 3 review ids that are pure praise."
)

SUGGEST_SCHEMA = {
    "type": "object",
    "properties": {
        "topics": {"type": "array", "items": {
            "type": "object",
            "properties": {"name": {"type": "string"}, "definition": {"type": "string"},
                           "sample_ids": {"type": "array", "items": {"type": "string"}}},
            "required": ["name", "definition", "sample_ids"], "additionalProperties": False}},
        "praise_sample_ids": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["topics", "praise_sample_ids"], "additionalProperties": False,
}


def suggest_topics(client, app_name, reviews):
    """Returns (topic rows, stats). A topic row = {topic, definition, samples: [review text]}."""
    stats = new_stats()
    sample = reviews.sample(min(SUGGEST_SAMPLE, len(reviews)), random_state=7)
    texts = {f"r{i+1}": t for i, t in enumerate(sample["text"])}
    user = (f"App: {app_name}\n\nReviews:\n\n" +
            "\n\n".join(f"[{k}] {v[:600]}" for k, v in texts.items()))
    data = ask_json(client, SUGGEST_SYSTEM, user, SUGGEST_SCHEMA, stats)

    rows, seen = [], set()
    for t in data["topics"][:8]:
        name = tidy_name(t["name"])
        if not name or name.lower() in seen or name in FIXED_TOPICS:
            continue
        seen.add(name.lower())
        rows.append({"topic": name, "definition": t["definition"].strip(),
                     "samples": [texts[i] for i in t["sample_ids"] if i in texts][:3]})
    fixed = fixed_topic_rows()
    fixed[0]["samples"] = [texts[i] for i in data["praise_sample_ids"] if i in texts][:3]
    return rows + fixed, stats


def standard_topics():
    return [{"topic": n, "definition": d, "samples": []} for n, d in STANDARD_TOPICS] + \
        fixed_topic_rows()


def tidy_name(name):
    """'customer_support' / 'CUSTOMER SUPPORT' -> 'Customer support'."""
    name = " ".join(str(name or "").replace("_", " ").split())[:40]
    if name.isupper():
        return name.capitalize()
    if len(name) > 1 and name[1].isupper():      # leave words like 'iOS' alone
        return name
    return name[:1].upper() + name[1:]


def check_topics(rows):
    """Clean the edited topic list. Returns (clean rows, list of plain-English notes).
    Same name twice = merged. Praise / Other / Unclear are put back if deleted."""
    notes, merged = [], {}
    for r in rows:
        name = tidy_name(r.get("topic"))
        if not name:
            continue
        key = name.lower()
        definition = str(r.get("definition") or "").strip()
        if key in merged:
            m = merged[key]
            m["definition"] = "; ".join(x for x in [m["definition"], definition] if x)
            m["samples"] = (m["samples"] + list(r.get("samples") or []))[:3]
            notes.append(f"Merged the two topics called '{name}'.")
        else:
            merged[key] = {"topic": name, "definition": definition,
                           "samples": list(r.get("samples") or [])}
    for name, definition in FIXED_TOPICS.items():
        if name.lower() not in merged:
            merged[name.lower()] = {"topic": name, "definition": definition, "samples": []}
            notes.append(f"'{name}' is always kept, so it was added back.")
        else:
            merged[name.lower()]["topic"] = name        # keep the exact spelling
    out = list(merged.values())
    for r in out:
        if not r["definition"]:
            r["definition"] = f"Reviews about {r['topic'].lower()}."
    ranked = [r for r in out if r["topic"] not in NOT_RANKED]
    if not ranked:
        notes.append("Add at least one topic besides Praise, Other and Unclear.")
    if len(out) > 15:
        notes.append("Keep it to 15 topics or fewer, so the AI can tell them apart.")
    return out, notes


# ---------- 2. Sort reviews into the approved topics ----------

def build_prompt(app_name, topics):
    lines = [
        f"You classify app store reviews of the app '{app_name}'.",
        "Reviews may be in English, Hindi, Hinglish or other languages. Read them in their own "
        "language. Do not translate them. Write your 'reason' in short English.",
        "",
        "Assign each review exactly ONE topic from the list below, using these definitions:",
        "",
    ]
    for t in topics:
        lines += [f"## Topic: {t['topic']}", f"Definition: {t['definition']}", ""]
    lines += [
        "If a review has more than one complaint, pick the one the user stresses most.",
        "If a review is positive with no complaint, use Praise. If you cannot tell what the "
        "user means, use Unclear: never guess.",
        "For each review also give 'confidence': a number from 0 to 1 for how sure you are "
        "about the topic, and 'reason': one short sentence explaining your choice.",
    ]
    return "\n".join(lines)


def unclear_rule(ai_topic, confidence):
    """Arnav's rule (CHECKPOINT D), same settings as classify.py: Unclear if the AI chose it,
    or if its confidence is below the threshold."""
    low = confidence < classify.CONFIDENCE_THRESHOLD
    if classify.UNCLEAR_RULE in ("both", "model") and ai_topic == "Unclear":
        return "Unclear"
    if classify.UNCLEAR_RULE in ("both", "threshold") and low:
        return "Unclear"
    return ai_topic


def _one_batch(client, system, names, batch):
    """Try, retry once on an unreadable answer. Returns (results, stats)."""
    stats = new_stats()
    for attempt in (1, 2):
        try:
            raw, usage = call_claude(client, system, names, batch)
            add_usage(stats, usage)
            return validate(raw, batch, names), stats
        except (json.JSONDecodeError, KeyError, TypeError, ValueError, anthropic.APIError) as e:
            try:
                with open(classify.FAILURE_LOG, "a", encoding="utf-8") as log:
                    log.write(f"[live] attempt {attempt} failed: {type(e).__name__}: {e}\n")
            except OSError:
                pass
    return {}, stats


def classify_reviews(client, app_name, reviews, topics, progress=None):
    """Returns (reviews + ai_topic/ai_confidence/ai_reason/final_topic, stats).
    progress(done, total) is called after each batch, for the progress bar."""
    names = [t["topic"] for t in topics]
    system = build_prompt(app_name, topics)
    df = reviews.reset_index(drop=True)
    batches = [df.iloc[i:i + BATCH_SIZE] for i in range(0, len(df), BATCH_SIZE)]
    results, all_stats = {}, []
    with ThreadPoolExecutor(max_workers=PARALLEL_BATCHES) as pool:
        jobs = [pool.submit(_one_batch, client, system, names, b) for b in batches]
        for n, job in enumerate(as_completed(jobs), 1):
            res, s = job.result()
            results.update(res)
            all_stats.append(s)
            if progress:
                progress(n, len(batches))

    rows = []
    for _, r in df.iterrows():
        res = results.get(r["review_id"])
        if res is None:          # unreadable twice -> Unclear, never a guess
            res = {"ai_topic": None, "ai_confidence": None,
                   "ai_reason": "The AI's answer couldn't be read twice, so this was marked Unclear."}
            final = "Unclear"
        else:
            final = unclear_rule(res["ai_topic"], res["ai_confidence"])
        rows.append({**r.to_dict(), **res, "final_topic": final})
    out = pd.DataFrame(rows)
    stats = merge_stats(*all_stats)
    stats["failed_reviews"] = int(out["ai_topic"].isna().sum())
    return out, stats


# ---------- 3. AI-written insights ----------

INSIGHTS_SCHEMA = {
    "type": "object",
    "properties": {"insights": {"type": "array", "items": {
        "type": "object",
        "properties": {"finding": {"type": "string"}, "evidence": {"type": "string"},
                       "action": {"type": "string"}},
        "required": ["finding", "evidence", "action"], "additionalProperties": False}}},
    "required": ["insights"], "additionalProperties": False,
}

INSIGHTS_SYSTEM = (
    "You are a sharp product analyst. From the review analysis below, write 3 to 5 key findings "
    "for a product team. Each has: 'finding' (one short sentence, the headline), 'evidence' "
    "(the real numbers from the data, e.g. '41 of 200 reviews, 20%'), and 'action' (one concrete "
    "next step). Only use numbers given to you. Never invent numbers or quotes. Plain English, "
    "no jargon."
)


def write_insights(client, app_name, classified, ranking_counts):
    """ranking_counts: list of {topic, count, pct}. Returns (insights list, stats)."""
    stats = new_stats()
    total = len(classified)
    lines = [f"App: {app_name}", f"Reviews analysed: {total}"]
    if classified["rating"].notna().any():
        neg = (classified["rating"] <= 2).mean() * 100
        lines.append(f"Share of 1-2 star reviews: {neg:.0f}%")
        lines.append(f"Average star rating: {classified['rating'].mean():.1f}")
    lines.append("\nReviews per topic (count, % of all reviews):")
    for t in ranking_counts:
        lines.append(f"- {t['topic']}: {t['count']} ({t['pct']}%)")
    lines.append("\nExample reviews per topic:")
    for t in ranking_counts:
        if t["topic"] in ("Unclear",):
            continue
        ex = classified[classified["final_topic"] == t["topic"]].head(3)["text"]
        for e in ex:
            lines.append(f"[{t['topic']}] {str(e)[:250]}")
    data = ask_json(client, INSIGHTS_SYSTEM, "\n".join(lines), INSIGHTS_SCHEMA, stats,
                    max_tokens=2000)
    return data["insights"][:5], stats


# ---------- cache ----------

def cache_key(*parts):
    return hashlib.sha1(json.dumps([MODEL, *parts], sort_keys=True, default=str)
                        .encode()).hexdigest()[:16]


def cache_load(kind, key):
    path = os.path.join(CACHE_DIR, f"live_{kind}_{key}.json")
    if not os.path.exists(path):
        return None
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        return None


def cache_save(kind, key, obj):
    os.makedirs(CACHE_DIR, exist_ok=True)
    path = os.path.join(CACHE_DIR, f"live_{kind}_{key}.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, default=str)


def topics_fingerprint(topics):
    return [(t["topic"], t["definition"]) for t in topics]


def trust_sample(classified, n=20, seed=None):
    """20 random analysed reviews for the 'Check the AI' test."""
    rnd = random.Random(seed)
    idx = list(classified.index)
    rnd.shuffle(idx)
    return classified.loc[idx[:n]]


# ---------- one-off: AI insights for the saved Kuku example ----------
# Run once:  python live.py      -> writes data/insights_kuku.json (shown on the Kuku tab)

def make_kuku_insights():
    from dotenv import load_dotenv
    load_dotenv()
    df = pd.read_csv("data/reviews_classified.csv")
    df["final_topic"] = df["final_topic"].map(lambda t: tidy_name(t) if isinstance(t, str) else t)
    vc = df["final_topic"].value_counts()
    counts = [{"topic": k, "count": int(v), "pct": round(100 * v / len(df), 1)}
              for k, v in vc.items()]
    items, stats = write_insights(make_client(os.environ["ANTHROPIC_API_KEY"]),
                                  "Kuku FM and Kuku TV (Kuku's two apps, reviews combined)",
                                  df, counts)
    with open("data/insights_kuku.json", "w", encoding="utf-8") as f:
        json.dump({"insights": items, "stats": stats, "model": MODEL}, f, indent=1,
                  ensure_ascii=False)
    print(json.dumps(items, indent=1, ensure_ascii=False))
    print(stats)


if __name__ == "__main__":
    make_kuku_insights()
