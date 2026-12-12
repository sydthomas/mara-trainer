"""The evening pre-run note: at `PRE_RUN_HOUR` the evening before each plan run day, one Slack
message with tomorrow's session, its morning forecast, one sourced tip and one encouragement line.

- Session and forecast lines are built in code (the forecast by the bot, fetched at send time).
- The tip comes from `knowledge/tips.md`, only while that section is approved and cites only
  approved sources. Each tip is tagged with the session kinds it fits; a tip isn't repeated
  within `TIP_REPEAT_DAYS` (what was sent is kept in `slack_state`).
- Encouragement: one Claude call per plan week (`NOTES_MODEL`, low effort, no thinking) writes
  one line per run day from the session kinds and miles, the week's phase and a few facts
  computed here. Nothing about her health, body log or food goes in. Every line is checked in
  code (`line_problems`); a line that fails, or a failed call, falls back to a fixed line. The
  week's lines are stored in `slack_state`, so a restart never calls the API again. With no API
  key the note still goes out, with fixed lines.
- Usage goes in `api_usage` under `NOTES_CHANNEL` (tokens and cost only, never text).
"""

from __future__ import annotations

import json
import logging
import os
import re
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from mara_trainer import body, db, reports
from mara_trainer.dates import date_in_timezone, parse_instant

from . import knowledge, sources, tools
from . import usage as usage_log
from .agent import MessagesAPI, _add_usage, _default_messages_api, _text

log = logging.getLogger(__name__)

PRE_RUN_HOUR = 19  # athlete-local, the evening before a run day (Sydney's choice)
PRE_RUN_LAST_HOUR = 22  # don't send a late note after this
NOTE_KIND = "evening_note"  # notifications row, dated the run day
NOTE_KINDS = ("easy", "workout", "long")  # race eve gets no note: the race is its own moment
RED_DAYS = 3  # a red body entry this recent means no note (the coach handles red)
TIP_SECTION = "tips"
TIP_REPEAT_DAYS = 21
TIPS_KEY = "evening_tips"  # slack_state: [{date, tip}] sent recently
LINES_KEY = "evening_lines"  # slack_state: {week, days: {date: {kind, miles, line}}}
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
- No numbers except ones given in the input. No pace, no times, no race predictions.
- Nothing about health, pain, injury, illness, weight, body, food or sleep.
- No emojis, or at most one.
Reply with JSON only: {"lines": {"<day name>": "<line>", ...}} with one entry per day given."""

# Lines that fail the checks get one of these: plain, varied, no numbers, no advice.
FALLBACK_LINES: dict[str, tuple[str, ...]] = {
    "easy": (
        "Easy miles tomorrow. They are the quiet work that holds the whole block together.",
        "An easy one tomorrow. Enjoy the rhythm and let it be simple.",
        "Tomorrow is an easy day, and easy days are where the base gets built.",
        "Relaxed miles tomorrow. Every one of them counts.",
    ),
    "workout": (
        "Workout tomorrow. You've done the groundwork for this one.",
        "Quality day tomorrow. Go in curious and see what you've got.",
        "Tomorrow's workout is a chance to see how far you've come.",
        "A harder session tomorrow. You're ready for it.",
    ),
    "long": (
        "Long run tomorrow. This is the day the marathon gets built.",
        "Big one tomorrow. You've been working toward exactly this.",
        "Long run day tomorrow. Settle in and enjoy the time out there.",
        "Tomorrow's long run is another brick in the wall. You've got this.",
    ),
}

BANNED = re.compile(
    r"\b(pain\w*|injur\w*|clear\w*|diagnos\w*|calori\w*|weight\w*|pace[sd]?|doctor\w*|"
    r"physio\w*|medical|sick\w*|ill|illness|hurt\w*|sore\w*|ache\w*|niggle\w*|swell\w*|"
    r"food|eat\w*|diet\w*|fuel\w*|carb\w*|drink\w*|hydrat\w*|sleep\w*|body|"
    r"should|must|make sure|remember to|don't forget|try to|recover\w*|rest\w*)\b",
    re.IGNORECASE,
)
PR = re.compile(r"\b(PRs?|PBs?|personal (?:best|record)s?)\b")
NUMBER = re.compile(r"\d+(?:\.\d+)?")
EMOJI = re.compile(r"[\U0001F000-\U0001FAFF☀-➿]|:[a-z0-9_+-]+:")
UNSAFE_CHARS = set("<>@&`*_~\n")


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
    for item in knowledge._bullets(section.parts().get(knowledge.HEADINGS[0], "")):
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


def tip_line(conn: sqlite3.Connection, tip: Tip) -> str:
    """The tip with a short credit: author and title from the registry, else the slug."""
    found = {s.slug: s for s in sources.list_sources(conn)}
    credits = []
    for slug in tip.slugs:
        source = found.get(slug)
        credits.append(f"{source.author}, {source.title}" if source else slug)
    return f"*Tip:* {tip.text} _({'; '.join(credits)})_"


def session_line(session: dict[str, Any]) -> str:
    details = (session.get("details") or "").strip()
    if len(details) > MAX_DETAILS:
        details = details[: MAX_DETAILS - 3].rstrip() + "..."
    head = f"*Tomorrow, {session['weekday'][:3]} {session['date'][5:]}: "
    head += f"{session['miles']:g} mi {session['kind']}*"
    return f"{head}. {details}" if details else head


def red_recently(conn: sqlite3.Connection, today: str) -> bool:
    since = (date.fromisoformat(today) - timedelta(days=RED_DAYS)).isoformat()
    return any(e["status"] == "red" for e in body.open_items(conn, since, today))


# --- encouragement -------------------------------------------------------------------------


def week_facts(conn: sqlite3.Connection, monday: str, timezone: str) -> dict[str, Any]:
    """Plain facts from her runs before the week starting `monday` (counts and miles only)."""
    start = date.fromisoformat(monday)
    last_monday = (start - timedelta(days=7)).isoformat()
    month_ago = (start - timedelta(days=30)).isoformat()
    runs = [
        (date_in_timezone(parse_instant(a.started_at), timezone), a.distance_meters)
        for a in db.load_activities(conn)
    ]
    last_week = [m for d, m in runs if last_monday <= d < monday]
    recent = [m for d, m in runs if month_ago <= d < monday]
    previous = reports.plan_week(db.load_accepted_plan(conn), last_monday)
    planned = [s for s in (previous or {}).get("sessions", []) if s["kind"] in NOTE_KINDS]
    facts: dict[str, Any] = {"runs_logged_last_week": len(last_week)}
    if previous:
        facts["runs_planned_last_week"] = len(planned)
    if recent:
        facts["longest_run_last_30_days_mi"] = round(max(recent) / tools.MI_METERS, 1)
    return facts


def line_problems(line: Any, allowed_numbers: set[str]) -> list[str]:
    """Why a model-written line can't be sent (empty = fine)."""
    if not isinstance(line, str) or not line.strip():
        return ["empty"]
    problems = []
    if len(line.split()) > MAX_WORDS or len(line) > MAX_CHARS:
        problems.append("too long")
    if BANNED.search(line) or PR.search(line):
        problems.append("banned word")
    if any(n not in allowed_numbers for n in NUMBER.findall(line)):
        problems.append("number not in the inputs")
    if len(EMOJI.findall(line)) > 1:
        problems.append("more than one emoji")
    if UNSAFE_CHARS & set(line):
        problems.append("formatting or mention characters")
    return problems


def fallback_line(kind: str, day: str) -> str:
    options = FALLBACK_LINES.get(kind, FALLBACK_LINES["easy"])
    return options[date.fromisoformat(day).toordinal() % len(options)]


def write_lines(
    conn: sqlite3.Connection,
    api: Callable[[], MessagesAPI],
    runs: list[dict[str, Any]],
    phase: str | None,
    facts: dict[str, Any],
) -> dict[str, str]:
    """One call for the week: {date: line} for the lines that pass the checks (maybe none)."""
    days = [{"day": r["weekday"], "kind": r["kind"], "miles": r["miles"]} for r in runs]
    inputs = {"phase": phase or "not set", "days": days, "facts": facts}
    allowed = set(NUMBER.findall(json.dumps(inputs)))
    allowed |= {n[:-2] for n in allowed if n.endswith(".0")}  # 5.0 may be written 5
    model = os.environ.get(NOTES_MODEL_ENV, "").strip() or NOTES_MODEL
    schema = {
        "type": "object",
        "properties": {
            "lines": {
                "type": "object",
                "properties": {d["day"]: {"type": "string"} for d in days},
                "required": [d["day"] for d in days],
                "additionalProperties": False,
            }
        },
        "required": ["lines"],
        "additionalProperties": False,
    }
    try:
        response = api().create(
            model=model,
            max_tokens=1000,
            system=NOTES_SYSTEM,
            messages=[{"role": "user", "content": json.dumps(inputs)}],
            thinking={"type": "disabled"},
            output_config={"effort": "low", "format": {"type": "json_schema", "schema": schema}},
        )
    except Exception as exc:  # no key, network, API error: fixed lines instead
        log.warning("evening note lines: call failed (%s)", type(exc).__name__)
        return {}
    tokens: dict[str, int] = {}
    _add_usage(tokens, getattr(response, "usage", None))
    served = getattr(response, "model", None)
    usage_log.record(conn, NOTES_CHANNEL, served if isinstance(served, str) else model, tokens, 1)
    try:
        written = json.loads(_text(list(response.content)))["lines"]
        if not isinstance(written, dict):
            raise TypeError("lines is not an object")
    except (ValueError, KeyError, TypeError) as exc:
        log.warning("evening note lines: bad JSON (%s)", type(exc).__name__)
        return {}
    out = {}
    for run in runs:
        line = written.get(run["weekday"])
        problems = line_problems(line, allowed)
        if problems:
            log.info("evening note line for %s dropped: %s", run["weekday"], ", ".join(problems))
        else:
            out[run["date"]] = str(line).strip()
    return out


def encouragement(
    conn: sqlite3.Connection,
    api: Callable[[], MessagesAPI],
    session: dict[str, Any],
    timezone: str,
) -> str:
    """The line for `session` (a plan_week session): from the week's stored lines, written
    once per week on the first note; a fixed line if it's missing or the session changed."""
    plan = db.load_accepted_plan(conn)
    week = reports.plan_week(plan, session["date"]) or {}
    monday = str(week.get("start_date", ""))
    stored = _load(conn, LINES_KEY, {})
    if stored.get("week") != monday:
        runs = [s for s in week.get("sessions", []) if s["kind"] in NOTE_KINDS]
        facts = week_facts(conn, monday, timezone) if monday else {}
        lines = write_lines(conn, api, runs, week.get("phase"), facts)
        days = {
            r["date"]: {"kind": r["kind"], "miles": r["miles"], "line": lines[r["date"]]}
            for r in runs
            if r["date"] in lines
        }
        stored = {"week": monday, "days": days}
        _save(conn, LINES_KEY, stored)  # even when empty: one call a week, never more
    entry = stored.get("days", {}).get(session["date"])
    if entry and entry["kind"] == session["kind"] and entry["miles"] == session["miles"]:
        return str(entry["line"])
    return fallback_line(session["kind"], session["date"])


def default_api() -> MessagesAPI:
    return _default_messages_api()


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
