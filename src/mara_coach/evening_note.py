"""The evening pre-run note: at `PRE_RUN_HOUR` the evening before each plan run day, one Slack
message with tomorrow's session, its morning forecast, one sourced tip and one encouragement line.

- Session and forecast lines are built in code (the forecast by the bot, fetched at send time).
- When not to send (`quiet_reason`, plus the bot's own checks on the DM): a yellow or red body
  entry in the last `BODY_DAYS` days with no later green, or a lowered plan week. The coach
  handles those; a cheerful note would talk over it.
- The tip comes from `knowledge/tips.md`, only while that section is approved and cites only
  approved sources. Each tip is tagged with the session kinds it fits; a tip isn't repeated
  within `TIP_REPEAT_DAYS` (what was sent is kept in `slack_state`).
- Encouragement: one Claude call per version of the plan week (`NOTES_MODEL`, low effort, no
  thinking; at most `MAX_CALLS_PER_WEEK` per Monday-Sunday week) writes one line per run day
  from the weekday, kind and miles, the week's phase and her longest run in 30 days. Nothing
  about her health, body log or food goes in. Every line is checked in code (`line_problems`);
  a line that fails, or any failure at all, falls back to a fixed line. The week's lines are
  stored in `slack_state` before anything else, so a restart never calls the API again. With
  no API key the note still goes out, with fixed lines.
- Usage goes in `api_usage` under `NOTES_CHANNEL` (tokens and cost only, never text).
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import sqlite3
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from mara_trainer import body, db, reports
from mara_trainer.dates import date_in_timezone, parse_instant

from . import knowledge, sources, tools
from . import usage as usage_log
from .agent import MessagesAPI, add_usage, default_messages_api, text_of

log = logging.getLogger(__name__)

PRE_RUN_HOUR = 19  # athlete-local, the evening before a run day (Sydney's choice)
PRE_RUN_LAST_HOUR = 22  # don't send a late note after this
NOTE_KIND = "evening_note"  # notifications row, dated the run day
NOTE_KINDS = ("easy", "workout", "long")  # race eve gets no note: the race is its own moment
BODY_DAYS = 7  # a yellow/red entry this recent with no later green means no note
TIP_SECTION = "tips"
TIP_REPEAT_DAYS = 21
TIPS_KEY = "evening_tips"  # slack_state: [{date, tip}] sent recently
LINES_KEY = "evening_lines"  # slack_state: {week, version, calls, days: {date: {kind, ...}}}
MAX_CALLS_PER_WEEK = 2  # a re-saved week gets fresh lines once; never more than this
NOTES_MODEL = "claude-haiku-5-5"
NOTES_MODEL_ENV = "COACH_NOTES_MODEL"
NOTES_CHANNEL = "slack_notes"
MAX_WORDS = 25
MAX_CHARS = 180
MAX_DETAILS = 90

NOTES_SYSTEM = """\
You write one short encouragement line per run day for a runner's evening message from her \
marathon coach. The message already shows the session, the weather and a tip; your line is \
the human part.
Rules for every line:
- Warm, specific, real coach voice; vary the lines across the week.
- At most 25 words, one sentence or two short ones.
- No advice and no instructions (nothing she should do, eat, drink or wear).
- No numbers except ones given in the input, written as digits. No pace, no times, no race
  predictions.
- Nothing about health, pain, injury, illness, weight, body, food or sleep.
- No emojis, or at most one.
Reply with JSON only: {"lines": {"<day name>": "<line>", ...}} with one entry per day given."""

# Lines that fail the checks get one of these: plain, varied, no numbers, no advice.
FALLBACK_LINES: dict[str, tuple[str, ...]] = {
    "easy": (
        "Easy miles tomorrow. They are the quiet work that holds the whole block together.",
        "Easy day tomorrow. Enjoy the rhythm and let it be simple.",
        "Tomorrow is an easy day, and easy days are where the base gets built.",
        "Relaxed miles tomorrow. Every mile of them counts.",
    ),
    "workout": (
        "Workout tomorrow. You've done the groundwork for this.",
        "Quality day tomorrow. Go in curious and see what you've got.",
        "Tomorrow's workout is a chance to see how far you've come.",
        "A harder session tomorrow. You're ready for it.",
    ),
    "long": (
        "Long run tomorrow. This is the day the marathon gets built.",
        "Big day tomorrow. You've been working toward exactly this.",
        "Long run day tomorrow. Settle in and enjoy the time out there.",
        "Tomorrow's long run is another brick in the wall. You've got this.",
    ),
}

_NUMBER_WORDS = (
    r"zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|"
    r"fifteen|sixteen|seventeen|eighteen|nineteen|twenty|thirty|forty|fifty|sixty|seventy|"
    r"eighty|ninety|hundred|thousand|half|quarter|double|twice"
)
BANNED = re.compile(
    r"\b(pain\w*|injur\w*|clear\w*|diagnos\w*|calori\w*|weight\w*|pace[sd]?|doctor\w*|"
    r"physio\w*|medical|sick\w*|ill|illness|hurt\w*|sore\w*|ache\w*|niggle\w*|swell\w*|"
    r"food|eat\w*|diet\w*|fuel\w*|carb\w*|drink\w*|hydrat\w*|water|gels?|gu|chews?|"
    r"sleep\w*|body|legs?|tired\w*|recover\w*|rest\w*|fast\w*|slow\w*|speed\w*|sub|sub-\S*|"
    r"ice|icing|stretch\w*|push\w*|should\w*|must|make sure|remember to|don't forget|"
    r"try to|need to|have to|take it easy|"
    rf"{_NUMBER_WORDS}|https?|www)\b",
    re.IGNORECASE,
)
PR = re.compile(r"\b(PRs?|PBs?|personal (?:best|record)s?)\b")
WEB = re.compile(r"\b[a-z0-9-]+\.[a-z]{2,}\b", re.IGNORECASE)  # any domain-like word
NUMBER = re.compile(r"\d+(?:\.\d+)?")
EMOJI = re.compile(r"[\U0001F000-\U0001FAFF☀-➿]|:[a-z0-9_+-]+:")
UNSAFE_CHARS = set("<>@&`*_~\n")
_QUOTES = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"'})


@dataclass(frozen=True)
class Tip:
    kinds: tuple[str, ...]
    text: str  # with its [@slug] cites removed
    slugs: tuple[str, ...]


_TIP = re.compile(r"^\(([a-z ,]+)\)\s+(.+?)\s*((?:\[@[a-z0-9-]+\]\s*)+)$")
_CITE = re.compile(r"\[@([a-z0-9-]+)\]")


def parse_tips(section: knowledge.Section) -> list[Tip]:
    """Tips from the section's Bottom line: `- (kind, kind) Text. [@slug]`. Others are skipped."""
    tips = []
    for item in knowledge.bullets(section.parts().get(knowledge.HEADINGS[0], "")):
        match = _TIP.match(item.strip())
        if not match:
            continue
        kinds = tuple(k.strip() for k in match.group(1).split(",") if k.strip())
        tips.append(Tip(kinds, match.group(2), tuple(_CITE.findall(match.group(3)))))
    return tips


def approved_tips(conn: sqlite3.Connection) -> list[Tip]:
    """The tips, only if the section is approved, unedited and cites only approved sources."""
    try:
        section = knowledge.load(TIP_SECTION, tools.KNOWLEDGE_DIR)
    except knowledge.KnowledgeError:
        return []
    if section.state != "approved" or knowledge.check(section, tools.approved_slugs(conn)):
        return []
    return parse_tips(section)


def pick_tip(conn: sqlite3.Connection, kind: str, day: str) -> Tip | None:
    """A tip for `kind` (or `any`) not sent in the last TIP_REPEAT_DAYS; if all were, the one
    sent longest ago. Starts at a day-based offset so the order isn't always the file's."""
    fits = [t for t in approved_tips(conn) if kind in t.kinds or "any" in t.kinds]
    if not fits:
        return None
    sent = {row["tip"]: row["date"] for row in _load(conn, TIPS_KEY, [])}
    start = date.fromisoformat(day).toordinal() % len(fits)
    ordered = fits[start:] + fits[:start]
    since = (date.fromisoformat(day) - timedelta(days=TIP_REPEAT_DAYS)).isoformat()
    fresh = [t for t in ordered if sent.get(t.text, "") <= since]
    return fresh[0] if fresh else min(ordered, key=lambda t: sent.get(t.text, ""))


def remember_tip(conn: sqlite3.Connection, tip: Tip, day: str) -> None:
    since = (date.fromisoformat(day) - timedelta(days=TIP_REPEAT_DAYS)).isoformat()
    rows = [r for r in _load(conn, TIPS_KEY, []) if r["date"] > since and r["tip"] != tip.text]
    _save(conn, TIPS_KEY, [*rows, {"date": day, "tip": tip.text}])


def _plain(text: str) -> str:
    """Registry text made inert in Slack mrkdwn: Slack has no backslash escapes, so the
    formatting characters go and the three entities are escaped."""
    text = text.replace("*", "").replace("_", " ").replace("~", "").replace("`", "'")
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def tip_line(conn: sqlite3.Connection, tip: Tip) -> str:
    """The tip with a short credit: author and title from the registry, else the slug."""
    found = {s.slug: s for s in sources.list_sources(conn)}
    credits = []
    for slug in tip.slugs:
        source = found.get(slug)
        credits.append(_plain(f"{source.author}, {source.title}" if source else slug))
    return f"*Tip:* {tip.text} _({'; '.join(credits)})_"


def session_line(session: dict[str, Any]) -> str:
    details = (session.get("details") or "").strip()
    if len(details) > MAX_DETAILS:
        details = details[: MAX_DETAILS - 3].rstrip() + "..."
    head = f"*Tomorrow, {session['weekday'][:3]} {session['date'][5:]}: "
    head += f"{session['miles']:g} mi {session['kind']}*"
    return f"{head}. {details}" if details else head


def open_body_entry(conn: sqlite3.Connection, today: str) -> bool:
    """True if a yellow or red entry from the last BODY_DAYS days has no green logged after it.
    Her own statuses, compared as given: nothing is rated here."""
    since = (date.fromisoformat(today) - timedelta(days=BODY_DAYS)).isoformat()
    entries = body.list_entries(conn, last=body.MAX_LAST, since=since)["entries"]
    entries.sort(key=lambda e: (e["date"], e["id"]))
    flagged = False
    for entry in entries:
        flagged = entry["status"] != "green"  # a later green closes what came before
    return flagged


def week_lowered(conn: sqlite3.Connection, day: str) -> bool:
    """True if the plan week containing `day` was lowered (cut) and not given back."""
    plan = db.load_accepted_plan(conn)
    week = reports.plan_week(plan, day)
    if week is None:
        return False
    try:
        before = reports.lowered_from(
            db.load_archived_plans(conn), plan, week["start_date"], db.load_race_setup(conn)
        )
    except (reports.ReportError, ValueError):  # no race set: no week can be shown to fit
        return False
    return before is not None


def quiet_reason(conn: sqlite3.Connection, today: str, tomorrow: str) -> str | None:
    """Why no note should go out (from the DB), or None."""
    if open_body_entry(conn, today):
        return "open yellow/red body entry"
    if any(week_lowered(conn, d) for d in sorted({today, tomorrow})):
        return "lowered week"
    return None


# --- encouragement -------------------------------------------------------------------------


def week_facts(conn: sqlite3.Connection, monday: str, timezone: str) -> dict[str, Any]:
    """Her longest run in the 30 days before `monday`, in miles (if any). Nothing else."""
    start = date.fromisoformat(monday)
    month_ago = (start - timedelta(days=30)).isoformat()
    recent = [
        a.distance_meters
        for a in db.load_activities(conn)
        if month_ago <= date_in_timezone(parse_instant(a.started_at), timezone) < monday
    ]
    if not recent:
        return {}
    return {"longest_run_last_30_days_mi": round(max(recent) / tools.MI_METERS, 1)}


def _normal(line: str) -> str:
    return unicodedata.normalize("NFKC", line).translate(_QUOTES)


def line_problems(line: Any, allowed_numbers: set[str]) -> list[str]:
    """Why a model-written line can't be sent (empty = fine)."""
    if not isinstance(line, str) or not line.strip():
        return ["empty"]
    text = _normal(line)
    problems = []
    if len(text.split()) > MAX_WORDS or len(text) > MAX_CHARS:
        problems.append("too long")
    if any(c.isalpha() and not c.isascii() for c in text):
        problems.append("non-ASCII letter")
    if BANNED.search(text) or PR.search(text):
        problems.append("banned word")
    if WEB.search(text):
        problems.append("web address")
    if any(n not in allowed_numbers for n in NUMBER.findall(text)):
        problems.append("number not in the inputs")
    if len(EMOJI.findall(text)) > 1:
        problems.append("more than one emoji")
    if UNSAFE_CHARS & set(text):
        problems.append("formatting or mention characters")
    return problems


def fallback_line(kind: str, day: str) -> str:
    options = FALLBACK_LINES.get(kind, FALLBACK_LINES["easy"])
    return options[date.fromisoformat(day).toordinal() % len(options)]


def week_version(runs: list[dict[str, Any]]) -> str:
    """A short hash of the week's runs (date, kind, distance): a re-saved week gets new lines."""
    key = json.dumps([[r["date"], r["kind"], r["distance_meters"]] for r in runs])
    return hashlib.sha256(key.encode()).hexdigest()[:16]


def _ask(
    api: Callable[[], MessagesAPI], runs: list[dict[str, Any]], inputs: dict[str, Any]
) -> tuple[Any, str]:
    """The one API call. Returns the response and the model asked for."""
    model = os.environ.get(NOTES_MODEL_ENV, "").strip() or NOTES_MODEL
    days = [r["weekday"] for r in runs]
    schema = {
        "type": "object",
        "properties": {
            "lines": {
                "type": "object",
                "properties": {d: {"type": "string"} for d in days},
                "required": days,
                "additionalProperties": False,
            }
        },
        "required": ["lines"],
        "additionalProperties": False,
    }
    response = api().create(
        model=model,
        max_tokens=1000,
        system=NOTES_SYSTEM,
        messages=[{"role": "user", "content": json.dumps(inputs)}],
        thinking={"type": "disabled"},
        output_config={"effort": "low", "format": {"type": "json_schema", "schema": schema}},
    )
    return response, model


def _checked(response: Any, runs: list[dict[str, Any]], allowed: set[str]) -> dict[str, str]:
    """{date: line} for the lines that pass the checks. Raises on a malformed response."""
    written = json.loads(text_of(list(response.content)))["lines"]
    if not isinstance(written, dict):
        raise TypeError("lines is not an object")
    out = {}
    for run in runs:
        line = written.get(run["weekday"])
        problems = line_problems(line, allowed)
        if problems:
            log.info("evening note line for %s dropped: %s", run["weekday"], ", ".join(problems))
        else:
            out[run["date"]] = _normal(str(line)).strip()
    return out


def refresh_lines(
    conn: sqlite3.Connection,
    api: Callable[[], MessagesAPI],
    week: dict[str, Any],
    timezone: str,
) -> dict[str, Any]:
    """The week's stored lines, calling the API first if this version of the week has none yet
    and the week's call cap isn't reached. The record is saved before usage is logged, and any
    failure leaves fixed lines (an empty `days`) without another call."""
    monday = str(week.get("start_date", ""))
    runs = [s for s in week.get("sessions", []) if s["kind"] in NOTE_KINDS]
    version = week_version(runs)
    stored = _load(conn, LINES_KEY, {})
    calls = int(stored.get("calls", 0)) if stored.get("week") == monday else 0
    if stored.get("week") == monday and stored.get("version") == version:
        return dict(stored)
    if calls >= MAX_CALLS_PER_WEEK or not runs:  # unchanged days keep their lines (checked later)
        return {"week": monday, "calls": calls, "days": stored.get("days", {}) if calls else {}}
    record: dict[str, Any] = {"week": monday, "version": version, "calls": calls + 1, "days": {}}
    _save(conn, LINES_KEY, record)  # claimed first: a crash below never leads to a second call
    try:
        inputs = {
            "phase": week.get("phase") or "not set",
            "days": [{"day": r["weekday"], "kind": r["kind"], "miles": r["miles"]} for r in runs],
            "facts": week_facts(conn, monday, timezone),
        }
        allowed = set(NUMBER.findall(json.dumps(inputs)))
        allowed |= {n[:-2] for n in allowed if n.endswith(".0")}  # 5.0 may be written 5
        response, model = _ask(api, runs, inputs)
        try:
            lines = _checked(response, runs, allowed)
            record["days"] = {
                r["date"]: {"kind": r["kind"], "miles": r["miles"], "line": lines[r["date"]]}
                for r in runs
                if r["date"] in lines
            }
            _save(conn, LINES_KEY, record)
        finally:
            tokens: dict[str, int] = {}
            add_usage(tokens, getattr(response, "usage", None))
            served = getattr(response, "model", None)
            usage_log.record(
                conn, NOTES_CHANNEL, served if isinstance(served, str) else model, tokens, 1
            )
    except Exception as exc:  # no key, network, API, bad JSON, DB: fixed lines instead
        log.warning("evening note lines: failed (%s)", type(exc).__name__)
    return record


def encouragement(
    conn: sqlite3.Connection,
    api: Callable[[], MessagesAPI],
    session: dict[str, Any],
    timezone: str,
) -> str:
    """The line for `session` (a plan_week session), or a fixed line if there is none for it
    or the session changed since the line was written. Never raises."""
    try:
        week = reports.plan_week(db.load_accepted_plan(conn), session["date"]) or {}
        entry = refresh_lines(conn, api, week, timezone)["days"].get(session["date"])
        if entry and entry["kind"] == session["kind"] and entry["miles"] == session["miles"]:
            return str(entry["line"])
    except Exception as exc:
        log.warning("evening note line skipped (%s)", type(exc).__name__)
    return fallback_line(session["kind"], session["date"])


def default_api() -> MessagesAPI:
    return default_messages_api()


# --- slack_state as JSON ---------------------------------------------------------------------


def _load(conn: sqlite3.Connection, key: str, default: Any) -> Any:
    row = conn.execute("SELECT value FROM slack_state WHERE key = ?", (key,)).fetchone()
    if row is None:
        return default
    try:
        return json.loads(row[0])
    except ValueError:
        return default


def _save(conn: sqlite3.Connection, key: str, value: Any) -> None:
    with conn:
        conn.execute(
            "INSERT INTO slack_state(key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, json.dumps(value)),
        )
