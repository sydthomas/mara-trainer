# Changelog

All notable changes to this project. Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/);
versions follow [SemVer](https://semver.org/) (before 1.0: minor = features, patch = fixes).

## [Unreleased]

### Fixed
- Slack: a short plain ask to put runs on the watch ("put run on my watch", "send this week to coros", "add the long run to my watch") now pushes the week in code. Before, only "push my week" did, and other wordings reached the coach, which said it couldn't write to COROS. It's an allow-list (verb, a run/week object, the watch or COROS, nothing else); reports, questions, edits and take-backs go to the coach, and so does anything while an entry, a week, a debrief or the Sunday reply waits.

### Changed
- Coach: asking to shorten or skip a run now gets a cut (lower week total) by default instead of moving the miles to other days; new eval case `plan-shorten-one-run-is-a-cut`.

### Added
- Slack evening note: at 7pm the evening before each plan easy, workout or long run, one message with tomorrow's session, its morning forecast, a tip from the new `knowledge/tips.md` section (shown only once Sydney approves it, with its source, no repeat within 3 weeks) and an encouragement line. The lines come from one Claude Haiku call per version of the week, at most 2 a week (`COACH_NOTES_MODEL`, usage under `slack_notes`), are checked in code and fall back to fixed lines. No note on Sundays, while a yes/no question, a debrief or the check-in reply is waiting, after a yellow/red entry with no later green in the last 7 days, or in a lowered week. Live only, no migration.
- `coach dashboard`: a Block view (third tab) lists every week of the accepted plan grouped by phase: planned distance (from the week's sessions, so a lowered week shows its lowered total), planned long run and number of runs, and for weeks that have started the distance done, the longest run and yellow/red body-check marks. Weeks ahead show the plan only; no verdict words. `docs/hosting.md` shows how to build it on the server and open it on the laptop.
- Server-ready secrets: COROS sign-in can live in 0600 files in `COACH_SECRETS_DIR` (`COACH_SECRET_BACKEND=file`, default off macOS), `coach coros login --no-browser` signs in over an SSH tunnel, and systemd `LoadCredential=` files load as env vars.
- Source gaps: when no approved source covers a question, the coach still says so and logs the topic with `log_source_gap` to a private, ranked backlog (`coach gaps list|log|close`, migration 012).
- DigitalOcean hosting: `coach backup` (integrity-checked SQLite snapshot), `deploy/linux/` (bootstrap, hardened systemd units, nightly restic backups to B2, deploy with a startup check, laptop-to-server data move) and the runbook in `docs/hosting.md`; the LaunchAgent becomes the fallback.

### Changed
- Dashboard redesigned: dark, phone first, opens on Today (today's session and whether it's done,
  last sync, the week strip, weeks to race, weekly miles, milestones) with a switch to a Week view
  (one row per day). Long-run, fueling, HR-at-pace and body-log panels are no longer shown (their
  data is kept). Default window 12 weeks.

### Fixed
- Slack: "log it then <request>" saves the waiting body/fueling entry before the coach answers the request (explicit save + "then" only; corrections never save), and a waiting entry replaced by a new proposal or a sync's duplicate question gets a "wasn't saved" line.
- Server SSH is plain OpenSSH with keys only over Tailscale (bootstrap sets it); Tailscale SSH's periodic browser check blocked scripted runs.
- The coach's "today" (and the date it puts on body and fueling entries) is the runner's local date, not the server clock: on the UTC server it ran a day ahead every evening.
- Server setup starts the nightly backup timer right away (it was only enabled for the next boot).
- COROS sync no longer reports "0 new runs" when COROS rejects the sign-in: COROS sends that as a
  normal reply, which now raises "sign in again". `coach coros login` always opens a fresh browser
  sign-in instead of reusing a saved token COROS no longer accepts.

## [0.5.0] - 2026-11-17

### Added
- Slack: a lowered week can get sessions back. When she reports that a qualified professional
  who assessed her said she may run again, the coach can propose a restore (`propose_week` with
  restore): at most what the week had before it was lowered, never past days, saved on her yes.
  Without that, a lowered week stays lowered: code now refuses a plain rewrite that adds to it.
- Evals: a case can ask for a seeded lowered week (`"setup": "lowered_week"`).
- Dashboard: a "This week" panel (each day's planned session next to what was done; future days
  blank, missing is not zero) and marks on the weekly-distance chart for weeks with yellow or red
  body checks (same shapes as the body check log, with a legend and table column).
  Each colour has its own row and the marks have hover text.

### Changed
- Body check: when what she describes matches a reason to get assessed in the approved
  `health-referrals` section (gradual bone pain, one spot, sore to press, with walking, redness or
  warmth), the coach refers before more running and offers to lower the week, whatever colour she
  gave. No diagnosis, her colour is kept, no checklist quiz.
- Knowledge base: five sections updated from the 11 sources approved 2026-11-15 (single-run
  spikes and the 10% rule in `training`; bone-stress warning signs and clinician-managed return in
  `health-referrals`; cold-water immersion, HRV across the cycle and overtraining in `recovery`
  and `women`; weather and heart-rate drift in `race-week`). They wait for re-approval.
- Knowledge base: `cross-training`, `recovery` and `training` updated from the four sources
  approved 2026-11-17 (deep water running, post-run sauna, cold on a soft tissue injury, bone
  stress prevention); no sauna or cold dose is relayed. All 15 sections approved.
- Sources: four proposals for gaps (cross-training while injured, sauna, cold on an injury) and
  three eval cases from questions that got "no approved source" answers.

### Fixed
- Slack: a yes may name the watch ("yes and save to coros", "yes push it to my watch"); it is the
  same as a plain yes. When her reply to a waiting question goes to the coach instead, the bot
  now adds in code that the week or entry isn't saved yet and repeats the question, so a coach
  reply can't leave her thinking it was saved.

## [0.4.0] - 2026-11-15

### Added
- Slack: one message can ask for several things. The coach has two new tools, `sync_runs` and
  `get_weather`, so "log a niggle, sync my run, and what's Tuesday's weather" gets one answer.
  The Slack bot does the work with its existing read-only sync and forecast code; anywhere else
  (CLI, evals, tests) the tools answer "not available here" and make no request. A possible
  duplicate run is never imported this way, and the weather credit is added in code.
- Slack: a body entry and a fueling entry proposed in the same reply now wait together. The bot
  lists both; "yes" saves both, "yes 1" or "yes 2" saves one, "no" saves neither. A proposed
  week still needs its own yes.
- Forecast at any place by name, for one-off run locations: `coach weather --near "PLACE NAME"`
  and, in Slack, "weather in PLACE" / "weather at PLACE" / "weather near PLACE" (multi-word names
  and "City, Region" work). A name from `COACH_PLACES` still wins; anything else is looked up
  with Open-Meteo's geocoding API (only the typed name is sent). The reply shows the matched
  place's label so a wrong match is visible, coordinates are rounded to 2 decimals before the
  forecast request and never shown, and nothing is stored. Conditions only, no advice. (#53)

### Fixed
- Slack: a yes or no to a waiting save question may carry a few plain words ("yes log it",
  "ok save it please", "no thanks"). Before, only the bare word counted, so "yes log it" went to
  the coach and the entry was dropped. Anything longer still goes to the coach.
- The coach no longer tells the runner to answer "the app"; it says the entry is shown below
  and she can reply yes or no in the chat.

## [0.3.0] - 2026-11-12

### Added
- HR at pace and the body check log are now visible. `coach hr-pace` takes `--band-width` and
  prints a `trend` summary (last 4 weeks' mean heart rate in the band vs the 4 before; it says
  `enough_data: false` unless 3 of 4 weeks in each period have data). With enough data the live
  Sunday check-in in Slack ends with that one line and a fixed caveat (a trend from watch data,
  not a fitness score); otherwise there is no line. `coach dashboard` gains two panels: weekly
  heart rate at the usual pace and a timeline of body checks by date and status. No advice or
  interpretation anywhere. (#50)
- Body check / niggle log: `coach body log --status green|yellow|red` (optional context,
  location, swelling, pain 0-10, notes), `coach body show` and `coach body delete`. It stores the
  runner's own status as given; nothing in code rates an entry or says whether to run (#43).
- `coach dashboard`: a local progress page in one offline HTML file (weekly distance against the
  plan, long-run build-up, carbs per hour from the fueling log, milestones). The numbers stay on
  the laptop; a panel with nothing to show says "No data yet" instead of zeros. (#47)
- `coach hr-pace`: heart rate at one easy pace as a trend, read from the FIT files (per run, per
  week, 4-week rolling mean, with coverage counts and caveats). A description, not a fitness
  score; not yet in Slack or the coach. (#46)
- `coach weather [--date] [--hour] [--hours]`: the forecast for a run window from Open-Meteo
  (temperature, humidity, dew point, feels-like, rain, wind, UV; °F and mph beside SI). Conditions
  only, no advice; nothing is stored. Location comes from `COACH_LAT` / `COACH_LON`, rounded to 2
  decimals before the request. (#44)
- Slack: body check and niggle log. On long-run and workout days the bot asks green / yellow /
  red at 7am (queued on Slack, so it arrives while the laptop sleeps). A bare "green" is logged
  in code with no AI call. Yellow, red or "log a niggle" goes to the coach, which asks once for
  where, swelling and pain 0-10 and calls the new `propose_body_entry` tool (validates, never
  saves); the bot shows the entry and saves it on yes. The coach never clears the runner to run
  or reads a pain number as clearance: yellow comes up at Sunday's check-in, red gets a referral
  and an offer to lower the week (the existing `propose_week` cut). The week's yellow/red
  entries go into the Sunday check-in. New read tool `body_log`; four eval cases. (#51)
- `coach weather`: optional wet-bulb globe temperature per hour (`wbgt_c`, `wbgt_f`) from the US
  National Weather Service. It runs only when `COACH_NWS_CONTACT` is set (NWS asks for a contact
  in the User-Agent; it is sent there and shown nowhere). Outside the US, or when NWS has no WBGT,
  the values are null with a reason and the rest of the forecast is unchanged. A number only: no
  heat flags, no advice. `attribution` is now a list (Open-Meteo, plus NWS when used). (#48)
- Weather: named places and the forecast in Slack. `coach weather --place NAME` uses a place from
  the optional `COACH_PLACES` setting (`name:lat,lon;name:lat,lon`), rounded like the default; the
  output shows the name, never coordinates. In Slack, the live Sunday check-in ends with one
  conditions line per coming run (morning start, default location), and "weather" or "weather at
  NAME" answers for the next plan run with no AI call. Conditions only, fetched when the message
  is sent, never stored; a failed lookup leaves the lines out, and messages queued for when the
  laptop sleeps never carry a forecast. (#49)
- Slack: "sync my runs" pulls this week's COROS runs into the database in plain code (no AI, no
  API cost), asks before importing possible duplicates, and replies with the week's total. Also
  `coach coros login` (one-time sign-in, saved in the macOS keychain) and `coach coros sync`.
- Coach: writes the coming week after the Sunday check-in, with exact lifts, through a new
  `propose_week` tool. Guardrails check it, and the Slack bot saves it only on a yes; the previous
  plan stays archived.
- Knowledge: training notes now cover Venice Run Club's 2027 Level I and II LA Marathon plans.
- Knowledge: new `coaching-practice` section with evidence labels (Supported, Coaching experience),
  and 17 new sources covering coaching, injury, stretching, foam rolling and shoe rotation.
- Coach: adapts the current week any day. For illness or a warning sign it can shorten or rest
  sessions, never add. Saved weeks post a plain-text week card to copy into notes.
- Sources: 12 new proposals in the seed (not approved) on run-distance spikes and injury, bone
  stress, pain monitoring, cycle and HRV, overtraining, cold water, durability and race weather (#45).

### Changed
- Slack: Sunday is one conversation. The 6pm check-in syncs the week's COROS runs first (the 5pm
  reminder and the "push in Claude Code" nudge are gone). It asks how the week felt, and for the
  long-run debrief if Saturday's was missed; her reply through Monday logs that debrief (yes),
  then always gets a proposed week to say yes to.
- Slack: one yes saves the week and puts its runs on the COROS watch calendar ("save only" skips
  the watch; "push my week" sends the coming week anytime). Workouts come unchanged from the
  accepted plan; a day that already has a workout is skipped and listed, never doubled.
- `coach eval live` runs as a fictional runner in a throwaway database, so eval answers no longer
  mix in the real runner's profile and plan. Eval costs are in its report, not `coach usage`.

### Fixed
- Slack: answers arrive as new messages, so your phone notifies you (they used to edit the
  "On it..." message, and Slack doesn't notify on edits).
- Slack: a reply cut off by a bot restart is finished when the bot starts again (it used to
  stay stuck on "On it..."). The conversation and a waiting "Save it?" question survive
  restarts too, so a yes after a restart still saves.
- Slack: no 10am long-run check-in once that day's run is in the fuel log (it asked again
  after an early debrief).
- Coach: no longer says Strava data lives in Claude Code; offers COROS, FIT, GPX or Apple Health.
- Coach: says a reworked week hasn't passed validation, and names low energy availability
  (RED-S) for bone stress injuries, low bone density and missed periods.
- Coach: `show_plan` gives each session its date and weekday from code, and the accepted plan
  always reads as accepted. The coach had shifted a run by a day and called the plan a draft.
- Slack bot: exit after 5 minutes of repeating socket errors so launchd restarts it, instead of
  looping on broken sessions while it looks healthy.

## [0.2.0] - 2026-10-26

Evals, cost tracking, COROS sync, and a Slack coach that keeps working while the laptop sleeps.

### Added
- `coach eval live`: run the eval set against the live coach, save the report to
  `data/eval-runs/`, and show regressions and fixes vs the previous run; eval routine in
  CONTRIBUTING.md (#19).
- Usage and cost logging: one `api_usage` row per coach answer (channel, model, tokens, cost; no
  text), `coach usage` with a 30-day projection, `coach eval live --model` to test a cheaper
  tier; decision record in `docs/model-tiers.md` (#20).
- `coros-sync` skill: pull the current training week's (Monday-Sunday) COROS runs as FIT files and
  import them, idempotently; Slack nudges at 5pm Sunday when planned runs are missing (#21).
- `deploy/macos/install.sh`: run the Slack bot as a LaunchAgent with auto-restart and keep-awake
  (hosting Option 0) (#25).
- Slack works while the laptop sleeps: fixed-time messages are queued on Slack's servers a week
  ahead (live versions replace them when awake), missed DMs are answered on wake, never twice;
  debrief context comes from the database, so it survives restarts (#26).
- Decision docs: `docs/multi-user.md` (single-user assumptions) and `docs/hosting.md` (options,
  costs, decision due 2026-11-15) (#22, #23).

### Changed
- All 14 knowledge sections approved, so the coach can use every topic (#24).
- The repo lives in `~/code/mara-trainer`: macOS privacy protection blocks background jobs from
  reading `~/Desktop` (#25).

### Fixed
- `coros-sync` downloads through `downloadActivityFitFiles`; URL + curl is blocked by permission
  settings and the date-range download errors on COROS's side. Found in the first live sync (#25).

## [0.1.0] - 2026-10-26

First tagged version: a working single-athlete coach.

### Added
- Deterministic core (`mara_trainer`): SQLite storage, FIT/GPX/Apple Health import with
  fingerprint dedup, timezone-aware summaries, plan guardrails and `coach validate-plan`.
- `coach pace`: Riegel race-time predictions from a recent race (#4).
- Runner profile, read-only coach tool layer, `ask-coach` skill (#5).
- Offline eval runner with rubric checks (#6).
- Fueling log (`coach fuel`), debrief skill, effort (RPE) per run (#9).
- `coach ask`: the coach on the Claude API, web fetch limited to approved source domains (#10).
- Knowledge base: 14 cited topic sections with checker and approval (#11).
- Slack bot: DM chat (#13), long-run debrief check-in (#14), Sunday weekly check-in (#15).
- COROS official MCP as the watch data source; `coros-run-planner` skill and `coach coros week`
  to put the coming plan week on the COROS calendar (#16).
- CI on every PR, pre-commit hooks, protected `main` (#16); PR template and CONTRIBUTING with a
  risk-based merge policy (#17).

### Changed
- Plan rules audited against the approved sources, with each rule mapped in
  `docs/plan-rules-sources.md` (#12).
- 13.1 mi entries snap to an exact half marathon; `validate_plan` limited to `plans/` and
  `examples/` (#8).

### Removed
- Strava integration: its 2026-06-01 API policy bars storing data or feeding it to AI apps (#16).

[Unreleased]: https://github.com/sydthomas/mara-trainer/compare/v0.5.0...HEAD
[0.5.0]: https://github.com/sydthomas/mara-trainer/compare/v0.4.0...v0.5.0
[0.4.0]: https://github.com/sydthomas/mara-trainer/compare/v0.3.0...v0.4.0
[0.3.0]: https://github.com/sydthomas/mara-trainer/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/sydthomas/mara-trainer/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/sydthomas/mara-trainer/releases/tag/v0.1.0
