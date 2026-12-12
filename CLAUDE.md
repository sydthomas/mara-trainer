# CLAUDE.md — mara-trainer (AI marathon coach)

## What this is
An AI marathon coach, built first for one athlete (Sydney, spring marathon) and designed so it can
later open to other runners. It covers training plans fitted to the runner, gear suggestions,
fueling (runs, daily eating, race week), recovery and cross-training, and a chat coach (CLI, then
Slack, later SMS). Goal and roadmap: `docs/public-mvp-goal.md`.

Two packages:
- `src/mara_trainer/` — the deterministic core: SQLite storage, imports, summaries, plan guardrails.
  No LLM calls here, ever.
- `src/mara_coach/` — the coach: Claude API agent, source registry, profile, channels, eval set.
  Calls into `mara_trainer` for every number.

Claude Code is still the dev interface and Sydney's personal interface (skills + COROS MCP). The
repo is also a public portfolio piece: original code only (no employer code, no AGPL/GPL code),
no personal data, MIT licensed.

**Core rule: Claude proposes, code validates.** No plan is accepted until `coach validate-plan`
passes. Never hand-edit numbers to sneak past a guardrail; change the plan or tell the runner why
the guardrails can't be met (`coach plan brief` reports `feasibility_problems`). The coach agent
gets mileage, targets and summaries from `mara_trainer` tools, never from its own arithmetic.

**Sources rule: curate and cite, don't scrape.** Coaching knowledge comes from a vetted source
registry (credentialed coaches, position statements, peer-reviewed or open-access research,
published books cited by reference). Don't write scrapers for blogs, YouTube, podcasts, X or any
site whose terms forbid it, and don't store copyrighted text. Store links, metadata and short
notes; fetch at answer time only from approved domains, with citations. Open-access material may
be summarized. If no approved source covers a question, the coach says so.

## Stack
- Python 3.12, managed with `uv`. Package `src/mara_trainer/`, tests in `tests/` (pytest).
- CLI: `coach` (typer), entry point `mara_coach.cli:app`, which mounts the core app from
  `mara_trainer.cli` plus coach commands. The core never imports `mara_coach`. Every command prints JSON.
- SQLite at `data/coach.db` (gitignored; override with `COACH_DB_PATH`). Plain SQL migrations in
  `src/mara_trainer/migrations/NNN_*.sql`, forward-only, applied automatically.
- FIT: `garmin-fit-sdk` (official Garmin SDK). GPX: `gpxpy`. Apple Health: stream-parsed `export.xml`.
- Lint/format/types: `ruff check`, `ruff format`, `mypy --strict src/`.
- LLM: Claude API via the official `anthropic` SDK, only inside `src/mara_coach/`. Default model
  `claude-opus-5-5`, adaptive thinking, explicit effort, server-side refusal fallback on.
  `ANTHROPIC_API_KEY` lives in `.env` only. Tests never hit the real API (use a fake client).
- Channels: CLI (`coach ask`) first, Slack via `slack-bolt` Socket Mode next. SMS, a web app,
  multi-user auth, Postgres and hosting are post-MVP; ask Sydney before starting any of them.

## Commands
- `uv sync` — install deps
- `uv run pre-commit install` — once per clone: ruff + hygiene hooks run before each commit (CI runs
  everything on every PR: `.github/workflows/ci.yml`). Don't bypass with `--no-verify`.
- `uv run pytest` — tests (must pass before every commit)
- `uv run ruff check . && uv run ruff format --check . && uv run mypy src/`
- `uv run coach init-db [--timezone America/Los_Angeles]` — create/upgrade the DB
- `uv run coach backup --out PATH` — consistent DB snapshot (SQLite backup API) + `PRAGMA
  integrity_check` on the copy; PATH is a file or an existing directory (`coach-<UTC stamp>.db`);
  prints `{path, bytes, integrity}`; exit 3 if the check fails, 1 if there's no DB
- `uv run coach race set --name ... --date YYYY-MM-DD --days sun,tue,thu,sat --long-run-day sun --weekly-min 25 --weekly-max 30 --longest 10 [--unit mi] [--goal-time 3:59:00] [--experience returning|first_marathon] [--recent-race-distance 13.1 --recent-race-time 1:55:00]`
- `uv run coach race show`
- `uv run coach plan brief [--today YYYY-MM-DD]` — weekly targets, long-run bounds, phases, runs/week
- `uv run coach validate-plan plans/<file>.json [--accept]` — exit 0 pass, 3 violations (JSON list)
- `uv run coach plan show` — accepted plan
- `uv run coach import <file> [--dry-run] [--allow-duplicate KEY ...]` — .fit / .gpx / export.xml / export.zip; exit 2 = near-duplicates need confirmation, nothing written
- `uv run coach summary [--week current|last|YYYY-MM-DD] [--weeks N]`
- `uv run coach dashboard [--out data/dashboard.html] [--weeks 12] [--today YYYY-MM-DD] [--fit-dir exports/coros]` — local progress page
  (`mara_trainer/dashboard.py`): one offline HTML file (inline CSS + SVG, no scripts, nothing uploaded), dark, phone
  first, purple accent. Opens on a Today view (today's session and whether a run was logged that day, when a run was
  last imported, the Monday-Sunday week strip with miles left, weeks to race and phase, weekly miles done vs plan with
  yellow/red body-check marks, milestones); a CSS-only switch shows the Week view (miles ring, one row per day) and the Block view (every plan
  week grouped by phase: planned miles and long run, done and longest run for started weeks, body-check marks). No
  advice or judgement words, missing is never shown as zero, each empty state says so. `build_data(include_extra=True)` adds the
  long-run, fueling, HR-at-pace and body-log data under `extra` (not rendered; off by default, so no FIT files are read); prints `{path, panels, weeks, generated_for}`
- `uv run coach pace [--distance 13.1 --time 1:55:00 --unit mi|km]` — Riegel race-time predictions (5K/10K/half/marathon), SI + per-mile; defaults to the saved recent race; no training zones
- `uv run coach hr-pace [--dir exports/coros] [--weeks 12] [--pace-min M:SS --pace-max M:SS | --band-width 30] [--unit mi|km] [--today YYYY-MM-DD]`
  — heart rate at one easy pace band from the FIT files' per-second records (`hr_pace.py`; nothing
  stored): per run, per Monday-Sunday week, 4-week rolling mean, coverage, caveats. Default band =
  30 s/mi centred on the runner's most-used pace; a stretch survives up to 30 s outside the band.
  `trend` (`hr_pace.trend_summary`): last 4 weeks' mean vs the 4 before, `enough_data` only when 3
  of 4 weeks in each have data (usually false today). Descriptive defaults, not coaching rules; no
  fitness score
- `uv run coach coros week [--date YYYY-MM-DD] [--today YYYY-MM-DD]` — one plan week (default: the
  week containing tomorrow) as COROS course JSON for `createScheduledWorkout`: runs with watch
  targets mapped from the sources (`docs/plan-rules-sources.md`), skipped strength/race/past days
  with reasons; exit 1 if no race or the week isn't in the accepted plan
- `uv run coach coros login [--no-browser]` — one-time COROS sign-in for code-side sync (official MCP
  server, OAuth via the `mcp` SDK). Storage is picked by `coros.token_storage()` from
  `COACH_SECRET_BACKEND=keychain|file` (default `keychain` on macOS, `file` elsewhere): `keychain` =
  macOS keychain, service `mara-trainer-coros`; `file` = 0600 JSON files in `COACH_SECRETS_DIR`
  (must exist, be the bot user's and closed to group/others). `--no-browser` (server) prints the
  authorize URL to stderr and waits for the callback on 127.0.0.1:33418: from the laptop run
  `ssh -L 33418:127.0.0.1:33418 <server>`, then open the URL. On the server run it as the bot's
  user (`sudo -u <bot user> ... coach coros login --no-browser`): the folder must be that user's.
  Login and sync call `load_env`, so the backend can be set in `.env` or a credential
- `uv run coach coros sync` — `coros-sync` in plain code (`mara_coach/coros.py`, no LLM): this week's
  runs (Monday through today), FIT downloaded once into `exports/coros/`, then the normal import;
  exit 2 = near-duplicates need confirmation (those files not imported). Slack: "sync my runs"
- `uv run coach weather [--date YYYY-MM-DD] [--hour 0-23] [--hours 3] [--place NAME | --near "PLACE NAME"]` — run-window forecast from
  Open-Meteo (`mara_coach/weather.py`, urllib, no key; free tier is non-commercial only): hourly SI
  + °F/mph, local hours, `attribution`; conditions only, nothing stored; needs `COACH_LAT` /
  `COACH_LON` in `.env` (rounded to 2 decimals in the request, never printed); exit 1 =
  `{ok: false, reason}` (network, bad response, date past the ~16-day forecast). Optional
  `COACH_NWS_CONTACT` in `.env` adds `wbgt_c`/`wbgt_f` per hour from the US National Weather
  Service (`api.weather.gov`, `/points` then its gridpoint URL, ~7 days, US only): the contact goes
  only in that User-Agent, never in output; unset = no NWS request; any NWS problem =
  `nws: {ok: false, reason}` with null WBGT, still exit 0. No heat flags or advice.
  `--place NAME` uses a place from optional `COACH_PLACES` in `.env` (`name:lat,lon;name:lat,lon`,
  names case-insensitive, rounded the same, only that place sent); output has `place` (the name or
  `default`), never coordinates; a malformed entry breaks only its own name; an unknown name =
  `{ok: false, known_places}`. `--near "PLACE NAME"` (not with `--place`: JSON error) is for
  one-off places: an exact `COACH_PLACES` name wins, anything else is looked up with Open-Meteo's
  geocoding API (`weather.geocode`; the request carries only the typed name, max 80 characters,
  plus count/language/format; "City, Region" searches the city and keeps the result whose region
  or country matches, else fails). Output has `place` = the matched label (name, region,
  country), `place_source` (`default` / `named` / `lookup`) and a GeoNames attribution; looked-up
  coordinates are rounded the same way and never printed; a failed lookup = `{ok: false,
  not_found, known_places}` with no forecast request. Slack: "weather" / "weather at|in|near
  PLACE" (next plan run, in code, no LLM; named place first, otherwise looked up; only when the
  whole message is the phrase, anything else goes to the coach)
- `uv run coach fuel log [--date YYYY-MM-DD] [--activity-id N | --distance 10 --duration 1:40:00] [--pre-run ... --pre-run-minutes 90] [--during ...] [--carbs G] [--fluid ML] [--stomach 1-5] [--energy 1-5] [--effort 1-10] [--notes ...]`
  — fueling log for one run; carbs per hour computed; no calorie/weight fields by design
- `uv run coach fuel show [--last N] [--since YYYY-MM-DD]` / `coach fuel delete ID`
- `uv run coach body log --status green|yellow|red [--date YYYY-MM-DD] [--context before_run|after_run|other] [--location ...] [--swelling/--no-swelling] [--pain 0-10] [--notes ...]`
  — body check / niggle log: her own status, stored as given (no classification or advice in code)
- `uv run coach body show [--last N] [--since YYYY-MM-DD]` / `coach body delete ID`
- `uv run coach gaps list [--status open|researching|closed|all]` / `coach gaps log --topic ... --summary ... --category training|fueling|recovery|gear|health|other [--safety]` / `coach gaps close ID --reason ...`
  — private source-gap backlog (`gaps.py`): questions no approved source covers, logged by the coach
  (`log_source_gap`) or by hand; one open row per topic (repeat asks count); `list` ranks by a
  code-computed score with plain reasons (recent asks full / older half, health topic x2, +2
  fueling/gear within 4 weeks of the race, +1 researching); never leaves the DB (no issues, no files)
- `uv run coach source import [sources/seed.json] [--update]` — add seed sources as `proposed`; `--update` refreshes metadata of existing ones (approval kept)
- `uv run coach source add --slug ... --title ... --author ... --kind ... --topics a,b --license ... --trust-reason ... [--url https://...]`
- `uv run coach source list [--status proposed|approved|retired] [--topic fueling] [--women-tested]`
- `uv run coach source approve SLUG ... --by NAME` / `coach source retire SLUG ...` — only Sydney approves
- `uv run coach source domains` — allowed web domains for the agent (approved sources only)
- `uv run coach profile set [--diet ...] [--allergies a,b] [--shoe-likes a,b] [--shoe-dislikes a,b] [--current-shoes a,b] [--injury-history ...] [--notes ...] [--clear FIELD ...]`
  — partial update, only given fields change; `--allergies ""` = none, `--clear` resets to null
- `uv run coach profile show` — runner profile (unset fields are null)
- `uv run coach knowledge list` / `coach knowledge check [SECTION ...]` / `coach knowledge approve SECTION ... --by NAME`
  — the knowledge base (`knowledge/*.md`, spec in `knowledge/README.md`): cited topic summaries
  of the approved sources, plus `tips.md` (one-line tips for the Slack evening note, tagged by session kind). Check exits 3 on problems; approve needs a passing check and records a
  body hash (edits send a section back to review). Only Sydney approves.
- `uv run coach tools list` / `uv run coach tools call NAME [--args '{json}']` — the coach's
  read-only tool layer, plus the source-gap log (plan_brief, summary, validate_plan, show_plan, get_profile, fuel_log,
  body_log, search_sources, read_knowledge, propose_fuel_entry, propose_body_entry, propose_week,
  plan_week, sync_runs, get_weather, allowed_domains, log_source_gap); exit 1 on bad args or a tool error.
  `sync_runs` and `get_weather` are channel actions: only the Slack bot supplies the function
  that does the work (its own sync, read-only on COROS, which imports non-duplicate runs
  into the DB, and its forecast code); from the CLI, the evals and
  tests they answer "not available here" and make no request. `log_source_gap` is the one tool that saves directly: only to the private
  source-gap backlog (topic + one-line paraphrase, no runner data)
- `uv run coach ask "QUESTION" [--effort low|medium|high]` — the coach on the Claude API
  (`mara_coach/agent.py`): read-only tools + web fetch limited to approved domains; needs
  `ANTHROPIC_API_KEY` in `.env`; prints `{answer, stop_reason, tools_used, usage}`
- Slack while the laptop sleeps: the bot queues the next 7 days of fixed-time messages on Slack
  (`slack_schedule.py`, table `scheduled_messages`: body checks, debrief pings and a 6pm note with next week's
  runs); awake, it cancels the 6pm fallback 5 min early and sends the live check-in.
  Queued messages never carry weather (it would be stale); a test pins this.
  Missed DMs are answered on wake (cursor in `slack_state`), never twice. A reply cut off by a
  restart is finished on start; answers arrive as new messages (Slack notifies on those, not on
  edits) and the placeholder is deleted. The DM history and a waiting yes/no question
  survive restarts.
- Server (hosting decision 2026-11-24, `docs/hosting.md`): DigitalOcean Droplet, data + secrets on a
  Volume at `/srv/mara`, inbound only over Tailscale, nightly restic backups to B2. `deploy/linux/`:
  `bootstrap.sh` (once, root), `install-units.sh` (units + optional credentials + deploy sudoers),
  `mara-slack.service`, `mara-backup.{service,timer}` + `backup.sh` (03:30 Pacific), `deploy.sh
  [REF]` (as mara; snapshot first, exit 0 only when "Slack bot running" is logged), `coach.sh ARGS`
  (any coach command on the server, as mara), `move-data.sh HOST` (laptop to server, deletes
  nothing). The server owns the DB; never run two bots at once
- Fallback: `deploy/macos/install.sh` / `uninstall.sh` — run the Slack bot as a LaunchAgent (hosting Option 0,
  `docs/hosting.md`); the repo must stay outside `~/Desktop`/`~/Documents` (macOS privacy blocks it)
- `uv run coach slack run` — the coach in Slack DMs (Socket Mode, `mara_coach/slack_bot.py`); needs
  `SLACK_BOT_TOKEN`, `SLACK_APP_TOKEN`, `SLACK_ALLOWED_USER_ID` and `ANTHROPIC_API_KEY` in `.env`;
  answers only the allowed user. On plan long-run days it DMs a debrief check-in at 10am local
  (once a day); the coach proposes the entry with `propose_fuel_entry` (validates, never saves)
  and the bot saves it in code only when she replies yes. On plan long-run and workout days it
  DMs a body check at 7am local (green / yellow / red, once a day, queued ahead). A bare
  "green" is logged in code (any day, no LLM). Yellow, red or "log a niggle" goes to the coach:
  one question (where, swelling, pain 0-10), then `propose_body_entry` (validates, never saves);
  the bot shows the entry and saves it on yes. A message can ask for several things: the
  coach can sync runs and read a forecast itself (`sync_runs`, `get_weather`; the bot adds the
  weather credit in code and never imports a possible duplicate there), and a body entry and a
  fueling entry proposed together wait together ("yes" saves both, "yes 1" / "yes 2" one, "no"
  neither); a week is always its own yes. An explicit save, then "then", then a request ("yes log it then plan the rest of my week", "log both then plan my week") saves the waiting body or fueling entries as a plain yes would, then sends the request to the coach with a note saying what was saved; it is an allow-list (a bare "yes, ..." never counts), and a request with hesitation, entry fields, symptoms, body parts, colours or digits means nothing is saved and the coach gets the whole message. A week still needs its own yes. A waiting entry replaced by a new proposal (other than a same-day correction) or by a sync's duplicate question gets one line in code saying it wasn't saved. The coach never clears her to run or reads a
  pain number as clearance; red gets a referral and an offer to lower the week (`propose_week`
  cut), and so does anything matching a reason to get assessed in the approved `health-referrals`
  section (bone-stress signs), whatever colour she gave; never a diagnosis. A lowered week can get sessions back (`propose_week` restore) only after she reports that a qualified professional who assessed her said she may run (a week lowered only for a passed illness with no pain can come back on her ask): at most what the week had before it was lowered, on her yes; the coach never goes beyond the professional's limits and never clears her. When she asks to shorten, drop or skip a session, the coach proposes a cut (lower week total) by default; miles move to other days only if she asks, and never onto a session in a week with reported pain or a niggle. Code enforces it: a lowered week can't grow through a plain `propose_week`. The week's yellow/red entries go into the Sunday check-in. Evenings at 7pm local (`evening_note.py`, live only, no queued fallback) it DMs a note before each plan easy, workout or long run (not race eve): tomorrow's session, its morning forecast (same code as the check-in), one tip from the approved `tips` knowledge section with its source credit (none while it's a draft or edited; no repeat within 3 weeks, kept in `slack_state`) and one encouragement line. The lines come from one Claude call per version of the plan week (at most 2 a week; `claude-haiku-5-5`, `COACH_NOTES_MODEL`, low effort, usage under `slack_notes`) that sees only weekday, session kind, miles, phase and her longest run in 30 days; each line is checked in code (length, banned and number words, non-ASCII letters, web addresses, numbers not in the inputs) and falls back to fixed lines, so the note sends with no API key. Once per run day (claimed before posting); never on Sundays, never while a yes/no question or a debrief waits or her check-in reply window is open, never after a yellow/red entry in the last 7 days with no later green, never in a lowered week. Sundays at 6pm local it
  syncs the week's runs from COROS in code, then sends one weekly check-in (last week recap + next week
  preview + one question: how the week felt, what's coming up, and the long-run debrief if it was
  missed). Her reply (through Monday) logs a missed debrief first (yes), and is tagged so the
  coach writes the coming week with `propose_week` (guardrails check it, never saves). One yes
  saves it in code (old plan archived) and puts its runs on her COROS calendar; "save only"
  skips the watch; "push my week" sends the coming week anytime, and so does a short plain ask
  like "put run on my watch" or "send this week to coros" (`push_request`, an allow-list; reports,
  questions, edits and take-backs go to the coach, and so does anything while an entry, a week,
  a debrief or the Sunday reply waits). The live check-in ends with one
  code-built line when `hr_pace` has enough weeks of data (HR at her usual pace, last 4 weeks vs
  the 4 before, plus a fixed caveat; read from `exports/coros/` while the coach writes, dropped
  if not ready; no line otherwise, and none in the queued fallback), then one forecast line per
  coming run, built in code (`weather.py`, default location, 7am `DEFAULT_MORNING_HOUR` since the
  plan has no start times; conditions only, fetched at send time, never stored; any weather
  failure just leaves the lines out). Setup: `docs/slack-setup.md`
- `uv run coach eval run --answers FILE.json [--evals evals/coach-questions.json]` — score saved
  answers `{case_id: answer_text}` offline against each case's `checks`; JSON report per case and
  by category; exit 0 none failed, 3 any failed. No API calls.
- `uv run coach eval live [--only ID ...] [--category C] [--effort low|medium|high] [--model M]` — ask the live
  coach each case as fictional runner Alex in a throwaway DB (no runner data; approved `sources` copied, so its
  cost isn't in `coach usage`) (**costs API money: ask Sydney first**), score with the same checks, save the full
  report to `data/eval-runs/` (gitignored; answers can hold her data) and print totals, failures,
  token usage and regressions/fixes vs the previous run; exit 3 if any failed
- `uv run coach usage [--days 30]` — Claude API spend from the `api_usage` table (one row per coach
  answer: channel, model, tokens, cost; never text): totals, by channel/model, per answer, 30-day
  projection. Tier decisions and how to test a cheaper model: `docs/model-tiers.md`
- Eval set: `evals/coach-questions.json`, loaded and checked by `mara_coach.evals` (tests enforce
  its shape), scored by `mara_coach.evals_runner`. Optional per-case `checks`: `require` (regex
  groups, one match each), `forbid`, `cite`; referral cases are always checked for a referral.
  Add a case whenever the coach gets something wrong.

## Where the data lives (since 2026-11-24)
The Slack bot and `coach.db` run on the server (`docs/hosting.md`). On the laptop, `data/coach.db`
is a stale copy: run data commands on the server with `ssh mara sudo -u mara
/srv/mara/app/deploy/linux/coach.sh <command>` (the skills below still assume the laptop DB
until they're updated). Never run the laptop bot while the server bot runs.

## Data sources and rules (read before touching integrations)
- **COROS — official MCP only.** Sydney's watch data comes through COROS's official MCP server
  (`coros`, `https://mcpus.coros.com/mcp` (US region; `mcp.coros.com` fails OAuth because its
  metadata names the regional host), registered in `.mcp.json`; the claude.ai COROS connector
  is the same server). Authorize with `/mcp`. Do NOT use unofficial or reverse-engineered COROS
  APIs or third-party COROS MCPs.
  - Read tools: fine in-session for Sydney's own analysis. Runs reach `coach.db` only as FIT files
    (`downloadActivityFitFiles` into `exports/`, then `coach import`, so dedup applies; source
    stays `fit`). Don't write raw MCP results (sleep, HRV, stress, menstrual cycles) to `data/`,
    `plans/`, docs, commits, PRs, issues or any file. Use cycle data only when she asks.
  - Write tools (create/schedule/update workouts or training plans) change her COROS account:
    only with her explicit OK each time, and only for sessions from a plan that passed `validate-plan`.
  - Sync: the `coros-sync` skill pulls the current training week's runs (Monday through today;
    Monday-Sunday weeks, like the plan) (`downloadActivityFitFiles` per run, copied to
    `exports/coros/<labelId>.fit`, skipped if present; then `coach import`, so re-running is safe).
    The Slack bot syncs on its own before the Sunday 6pm check-in; she can also reply "sync my
    runs" in Slack anytime (code-side sync, below).
  - Weekly push: Slack does it on her yes to the week (code-side, below); the `coros-run-planner`
    skill does the same from Claude Code. Workouts come only from `coach coros week`
    (`coros_workouts.coros_week`), sent unchanged after one yes for the week. The MCP can't move
    or delete scheduled workouts, so check `queryTrainingSchedule` first, never create twice,
    and skip (and list) any day that already has a workout.
  - Code-side sync (`mara_coach/coros.py`, `coach coros sync`, "sync my runs" and the Sunday
    check-in in Slack): the same read-only flow as `coros-sync` without an LLM, calling only
    `querySportRecords` and `downloadActivityFitFiles`. Code-side push (`coros.push_week`, Slack
    only, after her yes or "push my week"): `queryTrainingSchedule` then `createScheduledWorkout`.
    Its own OAuth sign-in (`coach coros login`), tokens in the keychain.
  - Not in `mara_coach` yet: COROS tools for the coach agent itself are a separate, planned step.
- **Strava — not used.** Strava's API Policy of 2026-06-01 bars storing Strava data or feeding it
  to AI apps outside Strava's own MCP. Don't add Strava MCPs, stravalib, OAuth, webhooks or sync
  code, and don't add a `strava` source to the DB (the schema leaves it out on purpose).
- **Runna has no public API.** Never scrape Runna or call private endpoints. Runna runs reach the
  COROS watch (see via the COROS MCP, or import the FIT). Runna plans: Sydney enters them by hand.
- **Garmin:** FIT files exported from the watch / Garmin Connect are the default path.
  `garmin_mcp` / `python-garminconnect` use unofficial endpoints: optional, personal use only,
  OFF by default (`GARMIN_MCP_ENABLED=false`), not in `.mcp.json`. Never commit tokens.
- **Apple Health:** a local export is fine (`coach import export.zip`).
- Every activity keeps `source` + `source_id` + `fingerprint`. Dedup (ported from the legacy design):
  exact fingerprint (UTC start, meters, seconds) = replay, skipped; near match (±60 s, ±max(100 m, 2%),
  ±max(60 s, 2%), any source) = candidate that Sydney must confirm. Never auto-delete or auto-merge.

## Domain conventions
- SI units in storage: meters, seconds, UTC ISO instants (`2026-03-01T15:00:00.000Z`).
  Athlete timezone is IANA (in the `athlete` table); daily/weekly rollups use athlete-local dates.
  Display miles to Sydney unless she asks otherwise (1 mi = 1609.344 m).
- Weekdays are integers **0=Sunday … 6=Saturday** everywhere (plans, race setup).
- Missing ≠ zero: null RPE/sleep/HRV/resting HR stays null, reported as coverage counts, never imputed.
- Plan guardrails (`src/mara_trainer/plan_rules.py`, ported from legacy `buildScheduleBrief` /
  `validateAiSchedule`): exact weekly running total (±100 m), exactly `runs_per_week` runs on
  available days, one long run on the chosen day within [target, max], ≤1 quality workout per week
  (any phase), ≥1 easy/rest day between long run and workout, ≤2 strength days (≤1 in taper and
  race week), runs ≥1 km, 3-week taper, race week = race on race day (42195 m) plus up to
  runs_per_week - 1 short runs (no long run, ≤25% of peak week). **Rules follow the sources:**
  every coaching rule maps to approved sources in `docs/plan-rules-sources.md`; change a rule only
  when the sources (knowledge base) say so, and list unsourced defaults there.
- No medical diagnoses, no invented paces without a recent race result. For pain, illness or health
  concerns, tell the runner to see a qualified professional.
- Nutrition: general, cited guidance only (fueling ranges come from sources, not memory). Medical
  diets, allergies beyond avoidance, pregnancy, or any sign of disordered eating (restriction,
  weight-loss pressure, guilt around food) means: be supportive, skip numbers, refer to a doctor
  or registered dietitian.
- Women-tested evidence: every source records `female_evidence` (female_specific, sex_reported,
  mixed_unreported, mostly_male, not_applicable, unknown). For female runners, prefer women-tested
  sources and say plainly when guidance rests mostly on studies of men. Don't rate a source higher
  than what was actually checked; use `unknown` when unsure.
- Gear: recommend from the runner's stated preferences plus cited reviews. Never invent reviews;
  disclose any affiliate link.

## Secrets and privacy
- Secrets only in `.env` (gitignored), the OS keychain, or on the server the secrets folder. Never
  read, print, log, or commit tokens, passwords or API keys. `.env.example` holds names only.
- Server secrets: `load_env` (`mara_coach/env.py`) also reads systemd credentials: each file in
  `$CREDENTIALS_DIRECTORY` (`LoadCredential=`) becomes an env var named after the file, loaded
  before `.env`, never overriding a var already set, never logged.
- `data/`, `exports/`, `plans/`, `*.fit`, `*.gpx`, `*.db`, `export.zip` are gitignored. Test fixtures
  are synthetic only (`tests/fit_builder.py` generates FIT bytes in memory).
- Never paste real activity/health data into commits, PR text, issues or docs.

## Working agreements for Claude
- Small, reviewable increments. Write or update tests first for any rules/dedup/units change.
- Run `uv run pytest` after every code change; keep `ruff` and `mypy --strict` clean.
- Before adding a dependency, check its license (MIT/BSD/Apache OK; AGPL/GPL not OK) and say why.
  Note: `garmin-fit-sdk` is under Garmin's FIT Protocol License (used as a dependency, not vendored).
- `yihong0618/running_page` (MIT) is fine as a reference; credit adapted code in `NOTICE.md`.
- Ask before anything that needs network auth or real credentials. Don't `git commit` or `git push`
  unless Sydney asks or the work is part of a plan she agreed to.
- Process lives in `CONTRIBUTING.md`: branch names (`feature/ fix/ docs/ chore/`), the PR template,
  and **who merges**. Sydney agrees the plan; agents may then merge their own PRs when CI is green,
  a second agent reviewed the diff, no dependency is added and any guarded path's extra check is
  done. Source and knowledge approvals, COROS writes, secrets, dependencies and the checks
  themselves stay hers. Off-plan work waits for her batch review.

## Layout
- `src/mara_trainer/` — `cli.py`, `db.py`, `dates.py`, `plan_rules.py`, `summaries.py`, `imports.py`, `backup.py` (DB snapshot),
  `fueling.py` (fueling log), `body.py` (body check / niggle log), `gaps.py` (source-gap backlog + ranking), `dashboard.py` (local progress page: `build_data` panels list + `render_html`), `hr_pace.py` (heart rate at a fixed pace, from FIT records), `coros_workouts.py` (plan week to COROS workouts), `reports.py` (plan brief / summary / plan check shared by the CLI and the tools), `migrations/`
  (all tables, including the coach's `sources`, `athlete_profile`, `fuel_log`, `niggle_log` and `source_gaps`)
- `src/mara_coach/` — `cli.py` (entry point), `agent.py` (Claude API coach loop), `coros.py` (COROS sync over the official MCP), `env.py` (.env loader), `evals.py` (eval-set loader), `evals_runner.py` (offline scorer), `knowledge.py` (knowledge base), `slack_bot.py` (Slack DMs), `sources.py` (source
  registry), `profile.py` (runner profile), `tools.py` (tool functions + registry with JSON input
  schemas, reused by the future API agent), `weather.py` (Open-Meteo run-window forecast + optional NWS
  WBGT, named places, nothing stored), `evening_note.py` (evening pre-run note: tips, weekly encouragement lines); agent and Slack land here
- `knowledge/` — the knowledge base: one cited Markdown section per topic (README = format)
- `sources/seed.json` — proposed seed sources (links + metadata + our own one-line notes, no copied text)
- `evals/coach-questions.json` — synthetic eval questions + rubrics (no real athlete data)
- `tests/` — pytest; `fit_builder.py` (synthetic FIT), `plan_factory.py` (valid-plan generator)
- `examples/sample-plan.json` — synthetic plan that passes `validate-plan`
- `deploy/linux/` — server scripts and systemd units; `deploy/macos/` — LaunchAgent fallback
- `.claude/skills/{plan-builder,weekly-review,import-workouts,ask-coach,debrief,knowledge-audit,coros-run-planner,coros-sync}/SKILL.md` (`ask-coach` is
  the coach for now: answers questions from `coach tools call` + approved, cited sources)
- `docs/public-mvp-goal.md` (goal + roadmap), `docs/multi-user.md` (single-user assumptions; add a row
  when new code adds one), `docs/model-tiers.md` (model and cost decisions), `docs/hosting.md`
  (hosting options; decision due 2026-11-22, after a system audit), `docs/strava-requirements.md`,
  `docs/legacy-notes.md` (what was ported; plan-drafting reference)
- `plans/` — Sydney's personal plan JSON (gitignored)
