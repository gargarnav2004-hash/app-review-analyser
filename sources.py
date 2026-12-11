"""
sources.py — where reviews come from for the "Analyse any app" tab.

Three sources, all returning the SAME table shape so the rest of the app doesn't care:
    review_id, rating, date, text, thumbs_up
  - Google Play: any app link or ID (uses google-play-scraper, like scrape.py).
  - Apple App Store: any app link or ID (Apple's free public review feed, max ~500 newest).
  - CSV upload: your own file. Review text is required; stars, helpful count, date optional.

Every problem becomes a SourceError with a plain-English message the app can show.
"""
import hashlib
import io
import json
import re
import ssl
import urllib.error
import urllib.request

import certifi
import pandas as pd
from google_play_scraper import Sort, app as play_app, reviews as play_reviews
from google_play_scraper.exceptions import NotFoundError

MAX_REVIEWS = 500        # hard cap per analysis (cost + speed)
MIN_WORDS = 2            # same rule as the Kuku data: drop "good", "nice", ...
COUNTRY = "in"           # India store, same as the Kuku data
LANG = "en"

COLUMNS = ["review_id", "rating", "date", "text", "thumbs_up"]


class SourceError(Exception):
    """A problem we can explain to the user in plain English."""


# ---------- shared cleanup ----------

def clean(df):
    """Same cleaning as the Kuku data: drop empty/very short reviews and duplicates."""
    df = df.copy()
    df["text"] = df["text"].astype(str).str.strip()
    df = df[df["text"].str.split().str.len() >= MIN_WORDS]
    df = df.drop_duplicates(subset="text")
    return df[COLUMNS].reset_index(drop=True)


def apply_star_filter(df, stars):
    """stars = None (all) or a list like [1, 2]."""
    if not stars or df["rating"].isna().all():
        return df
    return df[df["rating"].isin(stars)]


# ---------- Google Play ----------

def parse_play_id(text):
    """Accepts 'com.spotify.music' or a full Play Store link."""
    text = (text or "").strip()
    m = re.search(r"[?&]id=([A-Za-z0-9_.]+)", text)
    if m:
        return m.group(1)
    if re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*(\.[A-Za-z0-9_]+)+", text):
        return text
    raise SourceError("That doesn't look like a Google Play link or app ID. "
                      "Paste something like https://play.google.com/store/apps/details?id=com.spotify.music "
                      "or just com.spotify.music.")


def fetch_play(app_id, count, stars=None):
    """Newest reviews for one Play Store app. Returns (app_name, reviews table)."""
    try:
        info = play_app(app_id, lang=LANG, country=COUNTRY)
    except NotFoundError:
        raise SourceError(f"No app with the ID '{app_id}' on Google Play (India). Check the link.")
    except Exception:
        raise SourceError("Google Play didn't answer. It may be blocking our server right now. "
                          "Try again in a minute, or upload the reviews as a CSV instead.")

    # Play can filter by ONE star level. For several, fetch each level separately.
    levels = stars if stars else [None]
    per_level = max(1, -(-count // len(levels)))           # round up
    rows = []
    try:
        for level in levels:
            token, got = None, []
            while len(got) < per_level * 1.3:               # a bit extra: short reviews get dropped
                batch, token = play_reviews(app_id, lang=LANG, country=COUNTRY, sort=Sort.NEWEST,
                                            count=200, filter_score_with=level,
                                            continuation_token=token)
                got += batch
                if not batch or token is None or token.token is None:
                    break
            rows += got
    except Exception:
        raise SourceError("Google Play stopped answering while we fetched reviews. It may be "
                          "blocking our server. Try again later, or upload a CSV instead.")

    df = pd.DataFrame([{
        "review_id": r["reviewId"], "rating": r["score"],
        "date": r["at"].strftime("%Y-%m-%d"), "text": r["content"] or "",
        "thumbs_up": r["thumbsUpCount"]} for r in rows], columns=COLUMNS)
    df = clean(df)
    df = df.sort_values("date", ascending=False)
    if stars:   # keep the mix balanced across the chosen star levels
        df = df.groupby("rating", group_keys=False).head(per_level)
    return info["title"], df.head(count).reset_index(drop=True)


# ---------- Apple App Store ----------

def parse_appstore_id(text):
    """Accepts '324684580', 'id324684580' or a full apps.apple.com link. Returns (id, country)."""
    text = (text or "").strip()
    m = re.search(r"apps\.apple\.com/([a-z]{2})/", text)
    country = m.group(1) if m else COUNTRY
    m = re.search(r"id(\d{5,})", text) or re.fullmatch(r"(\d{5,})", text)
    if m:
        return m.group(1), country
    raise SourceError("That doesn't look like an App Store link or app ID. Paste something like "
                      "https://apps.apple.com/in/app/spotify/id324684580 or just 324684580.")


def _get_json(url):
    ctx = ssl.create_default_context(cafile=certifi.where())
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, context=ctx, timeout=20) as resp:
        return json.load(resp)


def fetch_appstore(app_id, country, count, stars=None):
    """Newest reviews from Apple's public feed (50 per page, max 10 pages = 500)."""
    try:
        look = _get_json(f"https://itunes.apple.com/lookup?id={app_id}&country={country}")
    except Exception:
        raise SourceError("The App Store didn't answer. It may be blocking our server right now. "
                          "Try again in a minute, or upload the reviews as a CSV instead.")
    if not look.get("results"):
        raise SourceError(f"No app with the ID '{app_id}' on the App Store ({country.upper()}). "
                          "Check the link.")
    name = look["results"][0].get("trackName", app_id)

    rows = []
    for page in range(1, 11):
        url = (f"https://itunes.apple.com/{country}/rss/customerreviews/page={page}"
               f"/id={app_id}/sortby=mostrecent/json")
        try:
            entries = _get_json(url).get("feed", {}).get("entry", [])
        except urllib.error.HTTPError:
            break                      # Apple returns an error past the last page
        except Exception:
            if rows:
                break
            raise SourceError("The App Store stopped answering while we fetched reviews. "
                              "Try again later, or upload a CSV instead.")
        if isinstance(entries, dict):  # a single entry comes back as a dict
            entries = [entries]
        entries = [e for e in entries if "im:rating" in e]
        if not entries:
            break
        for e in entries:
            title = e.get("title", {}).get("label", "").strip()
            body = e.get("content", {}).get("label", "").strip()
            rows.append({
                "review_id": e.get("id", {}).get("label"),
                "rating": int(e["im:rating"]["label"]),
                "date": e.get("updated", {}).get("label", "")[:10],
                "text": f"{title}. {body}" if title and title not in body else body,
                "thumbs_up": int(e.get("im:voteCount", {}).get("label", 0) or 0),
            })
        if len(apply_star_filter(clean(pd.DataFrame(rows, columns=COLUMNS)), stars)) >= count:
            break

    df = pd.DataFrame(rows, columns=COLUMNS)
    df = apply_star_filter(clean(df), stars).sort_values("date", ascending=False)
    return name, df.head(count).reset_index(drop=True)


# ---------- CSV upload ----------

# Column names we recognise (lower-case). The first match wins.
CSV_NAMES = {
    "text": ["review", "review text", "review_text", "text", "content", "comment", "body",
             "feedback", "message"],
    "rating": ["rating", "star rating", "stars", "star", "score", "star_rating"],
    "thumbs_up": ["thumbs_up", "thumbs up", "helpful", "helpful count", "helpful_count",
                  "upvotes", "likes", "votes", "thumbsupcount"],
    "date": ["date", "review date", "review_date", "created", "created_at", "at", "time",
             "timestamp"],
}


def read_csv_upload(file_bytes, filename, count, stars=None):
    """Reads an uploaded CSV/Excel file and maps its columns to ours."""
    try:
        if filename.lower().endswith((".xlsx", ".xls")):
            raw = pd.read_excel(io.BytesIO(file_bytes))
        else:
            try:
                raw = pd.read_csv(io.BytesIO(file_bytes), encoding="utf-8-sig")
            except UnicodeDecodeError:
                raw = pd.read_csv(io.BytesIO(file_bytes), encoding="latin-1")
    except Exception:
        raise SourceError("We couldn't read that file. Save it as a CSV (UTF-8) with one review "
                          "per row and a header row, then try again.")

    lower = {c.strip().lower(): c for c in raw.columns.astype(str)}
    found = {}
    for ours, options in CSV_NAMES.items():
        for o in options:
            if o in lower:
                found[ours] = lower[o]
                break
    if "text" not in found:
        raise SourceError("We couldn't find the review text column. Name it 'review' or 'text'. "
                          f"Your columns are: {', '.join(map(str, raw.columns))}.")

    df = pd.DataFrame({"text": raw[found["text"]].fillna("").astype(str)})
    df["rating"] = (pd.to_numeric(raw[found["rating"]], errors="coerce").round()
                    if "rating" in found else float("nan"))
    df["thumbs_up"] = (pd.to_numeric(raw[found["thumbs_up"]], errors="coerce").fillna(0).astype(int)
                       if "thumbs_up" in found else 0)
    if "date" in found:
        df["date"] = pd.to_datetime(raw[found["date"]], errors="coerce").dt.strftime("%Y-%m-%d")
    else:
        df["date"] = None
    # a stable ID from the text, so the same file always gives the same IDs (for the cache)
    df["review_id"] = [hashlib.sha1(f"{i}|{t}".encode()).hexdigest()[:16]
                       for i, t in enumerate(df["text"])]
    df = apply_star_filter(clean(df), stars)
    if df.empty:
        raise SourceError("No usable reviews in that file (every row was empty, too short "
                          "or filtered out by the star filter).")
    missing = [n for n in ("rating", "thumbs_up", "date") if n not in found]
    return df.head(count).reset_index(drop=True), missing


# ---------- one entry point ----------

def detect_store(text):
    """Guess the store from what the user pasted."""
    t = (text or "").lower()
    if "apps.apple.com" in t or "itunes.apple.com" in t or re.fullmatch(r"\s*(id)?\d{5,}\s*", t):
        return "App Store"
    return "Google Play"


def fetch_store(text, count, stars=None):
    """Returns dict: source, app_id, app_name, country, reviews (table)."""
    count = min(int(count), MAX_REVIEWS)
    if detect_store(text) == "App Store":
        app_id, country = parse_appstore_id(text)
        name, df = fetch_appstore(app_id, country, count, stars)
        source = "App Store"
    else:
        app_id, country = parse_play_id(text), COUNTRY
        name, df = fetch_play(app_id, count, stars)
        source = "Google Play"
    if df.empty:
        raise SourceError(f"{name} has no usable reviews on {source} "
                          f"{'with that star filter ' if stars else ''}right now.")
    return {"source": source, "app_id": app_id, "app_name": name, "country": country.upper(),
            "reviews": df}
