"""The evening pre-run note. No network and no real API: the forecast and the Claude client are
fakes. Plan, tips and sources are synthetic."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace as NS
from typing import Any

import pytest

from mara_coach import evening_note, knowledge, tools
from mara_trainer import body, db

from .test_knowledge import _approve_sources
from .test_slack_bot import FakeCoach, SharedDB, SlackFake, _debrief_bot
from .test_slack_weather import PLAN, FakeForecast

# PLAN week 2: Tue 11-10 easy 5 mi, Thu 11-12 workout 6 mi, Sat 11-14 long 12 mi; Mon is rest.
MON_7PM = datetime(2026, 11, 10, 3, 0, tzinfo=UTC)  # Mon 2026-11-09 19:00 in LA
WED_7PM = datetime(2026, 11, 12, 3, 0, tzinfo=UTC)  # Wed 19:00, before the workout
SUN_7PM = datetime(2026, 11, 9, 3, 0, tzinfo=UTC)  # Sun 11-08 19:00, before Monday's rest day
TIPS = """---
section: tips
title: Evening tips
status: draft
---
# Evening tips

## Bottom line for the coach
- (easy) Easy tip one. [@aa]
- (easy) Easy tip two. [@aa]
- (workout, long) Hard-day tip. [@aa]
- (any) Any-day tip. [@aa]

## What the sources agree on
- A claim. [@aa]

## Where they differ
- A difference. [@aa]

## Women-specific notes
- A note. [@aa]

## Gaps
- None.

## Works cited
- [@aa] Example. "Synthetic." 2026.
"""


class FakeNotesAPI:
    """Stands in for `client.beta.messages`: returns `text` (or raises) and counts calls."""

    def __init__(self, text: str | Exception) -> None:
        self.text = text
        self.calls: list[dict[str, Any]] = []

    def create(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        if isinstance(self.text, Exception):
            raise self.text
        return NS(
            content=[NS(type="text", text=self.text)],
            usage=NS(input_tokens=300, output_tokens=80),
            model="claude-haiku-5-5",
        )


def _lines(**by_day: str) -> str:
    return json.dumps({"lines": by_day})


GOOD = _lines(
    Tuesday="Five easy miles to open the week. Settle in.",
    Thursday="Workout day. You've earned this one.",
    Saturday="Twelve miles, one long story. Enjoy it.",
)


def _bot(
    shared: SharedDB, when: datetime, api: FakeNotesAPI, forecast: Any = None
) -> tuple[Any, SlackFake]:
    bot = _debrief_bot(FakeCoach([]), shared, when)
    bot.forecast = forecast or FakeForecast()
    bot.notes_api = lambda: api
    return bot, SlackFake()


def _shared() -> SharedDB:
    shared = SharedDB()
    db.save_plan(shared.conn, PLAN)
    return shared


@pytest.fixture
def tips_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(tools, "KNOWLEDGE_DIR", tmp_path)
    (tmp_path / "tips.md").write_text(TIPS, encoding="utf-8")
    return tmp_path


def _approve(shared: SharedDB, directory: Path) -> None:
    _approve_sources(shared.conn, "aa")
    knowledge.approve("tips", "Sydney", {"aa"}, directory)


def test_note_has_session_weather_and_line_and_goes_once(tips_dir: Path) -> None:
    shared, api = _shared(), FakeNotesAPI(GOOD)
    bot, client = _bot(shared, MON_7PM, api)
    assert bot.maybe_evening_note(client)
    text = client.posted[-1]["text"]
    assert text.startswith("*Tomorrow, Tue 11-10: 5 mi easy*")
    assert "• Tue 11-10 morning (7am): 63°F" in text and "Open-Meteo" in text
    assert text.endswith("Five easy miles to open the week. Settle in.")
    assert "*Tip:*" not in text  # the tips section is still a draft
    assert not bot.maybe_evening_note(client)  # once per run day
    assert len(client.posted) == 1
    row = shared.conn.execute("SELECT channel, model FROM api_usage").fetchone()
    assert tuple(row) == ("slack_notes", "claude-haiku-5-5")


def test_tip_only_when_approved_with_its_source(tips_dir: Path) -> None:
    shared = _shared()
    _approve(shared, tips_dir)
    bot, client = _bot(shared, MON_7PM, FakeNotesAPI(GOOD))
    assert bot.maybe_evening_note(client)
    assert "*Tip:* Easy tip" in client.posted[-1]["text"]
    assert "_(Example, Synthetic)_" in client.posted[-1]["text"]
    # editing an approved section sends it back to review: no tip
    path = tips_dir / "tips.md"
    path.write_text(path.read_text().replace("Easy tip one", "Edited tip"), encoding="utf-8")
    assert evening_note.pick_tip(shared.conn, "easy", "2026-11-12") is None


def test_tips_match_the_kind_and_rotate(tips_dir: Path) -> None:
    shared = _shared()
    _approve(shared, tips_dir)
    seen = []
    for day in ("2026-11-10", "2026-11-11", "2026-11-12", "2026-11-13"):
        tip = evening_note.pick_tip(shared.conn, "easy", day)
        assert tip is not None and ("easy" in tip.kinds or "any" in tip.kinds)
        evening_note.remember_tip(shared.conn, tip, day)
        seen.append(tip.text)
    assert len(set(seen[:3])) == 3  # three easy/any tips, none repeated
    assert seen[3] == seen[0]  # all sent recently: the oldest comes back first
    hard = evening_note.pick_tip(shared.conn, "long", "2026-11-14")
    assert hard is not None and "easy" not in hard.kinds


@pytest.mark.parametrize(
    "reply",
    [
        RuntimeError("no API key"),
        "not json",
        _lines(Tuesday="Push through the pain tomorrow."),
        _lines(Tuesday="Run 7 miles at goal pace."),
        _lines(Tuesday="Go get a PR tomorrow!"),
        _lines(Tuesday=" ".join(["great"] * 30)),
    ],
)
def test_fallback_line_when_the_call_or_the_line_fails(
    tips_dir: Path, reply: str | Exception
) -> None:
    shared = _shared()
    bot, client = _bot(shared, MON_7PM, FakeNotesAPI(reply))
    assert bot.maybe_evening_note(client)
    last = client.posted[-1]["text"].split("\n\n")[-1]
    assert last in evening_note.FALLBACK_LINES["easy"]


def test_line_checks() -> None:
    allowed = {"5", "12"}
    assert evening_note.line_problems("Five easy miles. Lovely.", allowed) == []
    assert evening_note.line_problems("Twelve miles, 12 stories.", allowed) == []
    assert "number not in the inputs" in evening_note.line_problems("Go for 13.", allowed)
    for bad in ("No injuries please", "You're clear to go", "Eat well", "Mind your weight"):
        assert "banned word" in evening_note.line_problems(bad, allowed), bad
    assert evening_note.line_problems("Hi <!channel>", allowed)
    assert evening_note.line_problems("Go \U0001f525\U0001f525", allowed)


def test_one_call_per_week_across_restarts(tips_dir: Path) -> None:
    shared, api = _shared(), FakeNotesAPI(GOOD)
    bot, client = _bot(shared, MON_7PM, api)
    assert bot.maybe_evening_note(client)
    restarted, client2 = _bot(shared, WED_7PM, api)  # a new bot, same DB
    assert restarted.maybe_evening_note(client2)
    assert client2.posted[-1]["text"].endswith("Workout day. You've earned this one.")
    assert len(api.calls) == 1
    call = api.calls[0]
    assert call["model"] == "claude-haiku-5-5"
    assert call["output_config"]["effort"] == "low"
    sent = json.loads(call["messages"][0]["content"])
    assert [d["day"] for d in sent["days"]] == ["Tuesday", "Thursday", "Saturday"]
    assert set(sent) == {"phase", "days", "facts"}  # no health, body or food data


def test_failed_call_is_not_retried_that_week(tips_dir: Path) -> None:
    shared, api = _shared(), FakeNotesAPI(RuntimeError("down"))
    assert _bot(shared, MON_7PM, api)[0].maybe_evening_note(SlackFake())
    assert _bot(shared, WED_7PM, api)[0].maybe_evening_note(SlackFake())
    assert len(api.calls) == 1


def test_notes_model_from_env(tips_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(evening_note.NOTES_MODEL_ENV, "claude-sonnet-5-5")
    shared, api = _shared(), FakeNotesAPI(GOOD)
    assert _bot(shared, MON_7PM, api)[0].maybe_evening_note(SlackFake())
    assert api.calls[0]["model"] == "claude-sonnet-5-5"


def test_no_note_before_a_rest_day_or_outside_the_evening(tips_dir: Path) -> None:
    shared, api = _shared(), FakeNotesAPI(GOOD)
    bot, client = _bot(shared, SUN_7PM, api)
    assert not bot.maybe_evening_note(client)  # Monday is a rest day
    early = MON_7PM.replace(hour=2)  # Mon 6pm LA
    assert not _bot(shared, early, api)[0].maybe_evening_note(client)
    assert client.posted == [] and api.calls == []


def test_no_note_after_a_red_entry(tips_dir: Path) -> None:
    shared, api = _shared(), FakeNotesAPI(GOOD)
    body.add_entry(shared.conn, body.BodyEntry(date="2026-11-07", status="red"))
    bot, client = _bot(shared, MON_7PM, api)
    assert not bot.maybe_evening_note(client)
    assert client.posted == [] and api.calls == []


class Raises:
    def __call__(self, **window: Any) -> dict[str, Any]:
        raise RuntimeError("https://example.invalid/?latitude=12.35")


def test_weather_failure_drops_only_the_forecast(tips_dir: Path) -> None:
    shared = _shared()
    bot, client = _bot(shared, MON_7PM, FakeNotesAPI(GOOD), forecast=Raises())
    assert bot.maybe_evening_note(client)
    text = client.posted[-1]["text"]
    assert "°F" not in text and "example.invalid" not in text
    assert text.startswith("*Tomorrow, Tue 11-10") and text.endswith("Settle in.")


def test_repo_tips_parse() -> None:
    tips = evening_note.parse_tips(knowledge.load("tips"))
    assert 12 <= len(tips) <= 20
    for tip in tips:
        assert tip.slugs and set(tip.kinds) <= {"easy", "workout", "long", "any"}
        assert len(tip.text) <= 180, tip.text
