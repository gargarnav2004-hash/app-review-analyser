"""
accounts.py — sign-in, daily limits and the user list.

Sign-in: "Sign in with Google", built into Streamlit (st.login). We never see or store a
password — Google checks who you are and tells the app your email.

Limits (Arnav's decision):
  - 2 analyses per person per day, 14 per day for the whole app.
  - Topic suggestions don't count toward that, but have their own small cap:
    6 per person per day, 40 per day for the whole app.
  - A "day" is midnight to midnight, India time.
  - Re-opening an analysis that is already cached is free (no AI is used), so it isn't counted.

Where counts and the user list are kept: a Google Sheet, so they survive app restarts.
  - Tab "users": email, name, first sign-in, last sign-in, analyses, apps analysed
  - Tab "usage": one row per AI action (date, time, email, action, app, source, reviews,
    AI calls, tokens, cost) — the daily limits are counted from this tab.

Safety: if sign-in or the Sheet isn't set up, live analysis is switched OFF (the Kuku example
still works). It never runs with the limits turned off.

Local testing only: if .env has LOCAL_TEST_SIGNIN=1, a pretend sign-in (type any email) and a
local file instead of the Sheet are used. This is refused on Streamlit Cloud.
"""
import json
import os
from datetime import datetime
from zoneinfo import ZoneInfo

import streamlit as st

PER_PERSON_ANALYSES = 2
APP_ANALYSES = 14
PER_PERSON_SUGGESTIONS = 6
APP_SUGGESTIONS = 40
IST = ZoneInfo("Asia/Kolkata")
LOCAL_FILE = "data/local_test_usage.json"

USERS_HEADER = ["email", "name", "first_sign_in", "last_sign_in", "analyses", "apps_analysed"]
USAGE_HEADER = ["date_ist", "time_ist", "email", "action", "app", "source", "reviews",
                "ai_calls", "tokens_in", "tokens_out", "cost_usd"]


# ---------- settings ----------

def secret(name, default=None):
    try:
        return st.secrets[name]
    except Exception:
        return default


def has_secret(name):
    try:
        return name in st.secrets
    except Exception:
        return False


def on_streamlit_cloud():
    return os.path.exists("/mount/src")


def local_test_mode():
    """Pretend sign-in for testing on this computer only. Never on Streamlit Cloud,
    never when real sign-in is configured."""
    return (os.getenv("LOCAL_TEST_SIGNIN") == "1" and not on_streamlit_cloud()
            and not has_secret("auth"))


def api_key():
    return secret("ANTHROPIC_API_KEY") or os.getenv("ANTHROPIC_API_KEY")


def setup_problems():
    """What's missing before live analysis can be switched on (empty list = ready)."""
    if local_test_mode():
        return [] if api_key() else ["the Anthropic API key"]
    missing = []
    if not has_secret("auth"):
        missing.append("Google sign-in")
    if not (has_secret("gcp_service_account") and has_secret("user_sheet_url")):
        missing.append("the Google Sheet for the user list")
    if not api_key():
        missing.append("the Anthropic API key")
    return missing


def today():
    return datetime.now(IST).strftime("%Y-%m-%d")


def now_time():
    return datetime.now(IST).strftime("%H:%M:%S")


def admin_emails():
    return {e.strip().lower() for e in (secret("admin_emails") or [])}


# ---------- who is signed in ----------

def current_user():
    """Returns {'email', 'name'} or None."""
    if local_test_mode():
        email = st.session_state.get("local_test_email")
        return {"email": email, "name": email.split("@")[0]} if email else None
    try:
        if st.user.is_logged_in:
            return {"email": str(st.user.email).lower(), "name": st.user.get("name") or ""}
    except Exception:
        pass
    return None


def sign_in():
    if not local_test_mode():
        st.login()


def sign_out():
    if local_test_mode():
        st.session_state.pop("local_test_email", None)
    else:
        st.logout()


# ---------- storage: Google Sheet (real) or a local file (testing only) ----------

class SheetStore:
    def __init__(self):
        import gspread
        gc = gspread.service_account_from_dict(dict(secret("gcp_service_account")))
        book = gc.open_by_url(secret("user_sheet_url"))
        self.users = self._tab(book, "users", USERS_HEADER)
        self.usage = self._tab(book, "usage", USAGE_HEADER)

    @staticmethod
    def _tab(book, name, header):
        import gspread
        try:
            ws = book.worksheet(name)
        except gspread.WorksheetNotFound:
            ws = book.add_worksheet(name, rows=1000, cols=len(header))
        if ws.row_values(1) != header:
            ws.update([header], "A1")
        return ws

    def usage_rows(self):
        return self.usage.get_all_records()

    def add_usage(self, row):
        self.usage.append_row([row[h] for h in USAGE_HEADER], value_input_option="RAW")

    def upsert_user(self, email, name, analysed_app=None):
        emails = [e.lower() for e in self.users.col_values(1)]
        stamp = f"{today()} {now_time()}"
        if email in emails:
            n = emails.index(email) + 1
            row = self.users.row_values(n) + [""] * len(USERS_HEADER)
            analyses = int(row[4] or 0) + (1 if analysed_app else 0)
            apps = [a for a in row[5].split(" | ") if a]
            if analysed_app and analysed_app not in apps:
                apps.append(analysed_app)
            self.users.update([[email, name or row[1], row[2], stamp, analyses, " | ".join(apps)]],
                              f"A{n}")
        else:
            self.users.append_row([email, name, stamp, stamp, 1 if analysed_app else 0,
                                   analysed_app or ""], value_input_option="RAW")


class LocalStore:
    """Same as SheetStore, but a JSON file. Only used in local test mode."""
    def _load(self):
        if os.path.exists(LOCAL_FILE):
            with open(LOCAL_FILE, encoding="utf-8") as f:
                return json.load(f)
        return {"users": {}, "usage": []}

    def _save(self, data):
        os.makedirs(os.path.dirname(LOCAL_FILE), exist_ok=True)
        with open(LOCAL_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=1)

    def usage_rows(self):
        return self._load()["usage"]

    def add_usage(self, row):
        data = self._load()
        data["usage"].append(row)
        self._save(data)

    def upsert_user(self, email, name, analysed_app=None):
        data = self._load()
        stamp = f"{today()} {now_time()}"
        u = data["users"].setdefault(email, {"email": email, "name": name, "first_sign_in": stamp,
                                             "analyses": 0, "apps_analysed": []})
        u["last_sign_in"] = stamp
        if analysed_app:
            u["analyses"] += 1
            if analysed_app not in u["apps_analysed"]:
                u["apps_analysed"].append(analysed_app)
        self._save(data)


@st.cache_resource(show_spinner=False)
def _sheet_store():
    return SheetStore()


def store():
    return LocalStore() if local_test_mode() else _sheet_store()


# ---------- limits ----------

@st.cache_data(ttl=20, show_spinner=False)
def _usage_rows():
    """Read the usage log at most every 20 seconds (Google limits how often a Sheet can be
    read). Cleared straight after we write, so limits are always up to date."""
    return store().usage_rows()


def usage_today(email):
    """Counts for today: {'my_analyses', 'all_analyses', 'my_suggestions', 'all_suggestions'}."""
    rows = [r for r in _usage_rows() if str(r.get("date_ist")) == today()]
    def n(action, who=None):
        return sum(1 for r in rows if r.get("action") == action
                   and (who is None or str(r.get("email")).lower() == who))
    return {"my_analyses": n("analysis", email), "all_analyses": n("analysis"),
            "my_suggestions": n("topic_suggestion", email),
            "all_suggestions": n("topic_suggestion")}


def check_limit(email, action):
    """Returns None if allowed, else a friendly message."""
    u = usage_today(email)
    is_admin = email in admin_emails()
    if action == "analysis":
        if u["all_analyses"] >= APP_ANALYSES:
            return ("Today's analyses for everyone are used up (14 a day while this is an early "
                    "version). Please come back tomorrow, after midnight India time.")
        if not is_admin and u["my_analyses"] >= PER_PERSON_ANALYSES:
            return ("You've used your 2 analyses for today. This is an early version, so each "
                    "person can analyse 2 apps per day for now. Come back tomorrow, after "
                    "midnight India time. You can still open any analysis you've already run.")
    else:
        if u["all_suggestions"] >= APP_SUGGESTIONS:
            return ("Topic suggestions are used up for today. You can still use the standard "
                    "topics, or come back tomorrow.")
        if not is_admin and u["my_suggestions"] >= PER_PERSON_SUGGESTIONS:
            return ("You've asked for 6 topic suggestions today. Use the standard topics or "
                    "edit the current list instead, or come back tomorrow.")
    return None


def record(email, name, action, app, source, reviews, stats, cost):
    """Log one AI action (counts toward limits) and update the user list."""
    s = store()
    s.add_usage({"date_ist": today(), "time_ist": now_time(), "email": email, "action": action,
                 "app": app, "source": source, "reviews": int(reviews),
                 "ai_calls": stats.get("ai_calls", 0), "tokens_in": stats.get("tokens_in", 0),
                 "tokens_out": stats.get("tokens_out", 0), "cost_usd": round(cost, 4)})
    _usage_rows.clear()
    s.upsert_user(email, name, analysed_app=f"{app} ({source})" if action == "analysis" else None)


def note_sign_in(user):
    """Add the person to the user list the first time we see them in a session."""
    key = f"noted_{user['email']}"
    if not st.session_state.get(key):
        try:
            store().upsert_user(user["email"], user["name"])
            st.session_state[key] = True
        except Exception:
            pass          # never break the page over the user list; we retry next time
