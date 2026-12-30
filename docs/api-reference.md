# Timbrescope: API reference

Generated from the code by `scripts/gen_api_reference.py`; don't edit it by hand (tests/test_docs.py checks it).
How to use the API, the safety rules and worked examples are in [api.md](api.md).

## Endpoints

All under `http://127.0.0.1:8403` (or the port in `~/.timbrescope/api.json`), every one needing `Authorization: Bearer <token>`. 168 in all.
Body lists the fields each one's JSON body takes: any other is refused (400 `bad_request`, naming it), and nothing is done.

| Method | Path | Body | What it does |
|---|---|---|---|
| GET | `/api/v1` |  | This list: the API's version and every endpoint. |
| GET | `/api/v1/state` |  | The whole app state; ?after=REV&timeout=S waits until it changes. |
| GET | `/api/v1/status` |  | The analyzer: connected, demo, serial, rate, ranges, armed, output on. |
| POST | `/api/v1/connect` | `demo`, `rate` | Connect: {demo?: bool, rate?: 48000/96000/192000}. 409 settings_not_back if the settings from before a test sequence have not been put back. |
| POST | `/api/v1/disconnect` | none | Leave the analyzer at rest and let go of it. |
| GET | `/api/v1/calibration` |  | The calibration read from the analyzer, dB per range and channel. |
| GET | `/api/v1/schema` |  | Every setting: type, values, default, unit, label, help topic, kind. |
| GET | `/api/v1/windows` |  | What each window costs at a transform length: ?n= (points, 64 to 1,048,576), ?rate= (Hz: each width in Hz too), ?name= (one window; left out, every one). {n, rate, binHz, recommended, windows: [{name, window, recommended, mainLobeBins, mainLobeHz, enbwBins, enbwHz, betweenBinsDb, worstInBinDb, highestSideLobeDb, sideLobeAtBins, sideLobeAtHz}]}. The first ask at a long length takes a second or two a window. |
| GET | `/api/v1/settings` |  | All settings, by group. |
| PATCH | `/api/v1/settings` | a settings group, {group: {key: value}} (see Settings): `session`, `path`, `analyzer`, `thd`, `fr`, `noise`, `tvf`, `tvl`, `imp`, `xtalk`, `zout`, `wave`, `imd`, `maxout`, `cmrr`, `wf`, `pop`, `trend`, `limits`, `gen`, `dac`, `nmod`, `oob`, `lowlevel`, `jtest`, `impulse` | Change settings: {group: {key: value}}. Returns settings and changes, and dacPlan (the converter run's plan for those settings). While a test sequence runs, only view settings and the project's labels can be changed, and analyzer.idle only to Off (409 busy); nearly every other request that writes is refused then too. |
| POST | `/api/v1/settings/revert` | `measurement`, `kind`, `group`, `key` | Put one measurement's settings back to those of the run on show: {measurement, kind: 'run' (what waits for the next run) / 'applied' (the analysis settings) / 'all' (every change)}, or {measurement, group, key}: that one setting. Refused for a run that a test sequence's step made (409 run_of_sequence). |
| POST | `/api/v1/settings/put-back` | none | Put back the settings from before a test sequence, if that failed when the sequence ended (the state's settingsNotBack). Returns {settings, changes, needs}; 409 settings_not_back if it fails again, 409 nothing_to_put_back if they are in force. |
| POST | `/api/v1/settings/undo` | none | Take back the last change to the settings (graph views aren't steps). |
| POST | `/api/v1/settings/redo` | none | Make again the change last undone. |
| POST | `/api/v1/settings/defaults` | `keys` | Put settings back to a new project's: {keys: ['thd.fft', ...]}. |
| GET | `/api/v1/hookup` |  | The hookup checks for the current wiring, and whether they're confirmed. With ?recipe=<id>, the answer also has recipe, which says what a run of that sequence would play and stop for: {id, name, before, lead, plan, blocked: null or {step, code, words}, rounds, levels, rests, steps: [{round, step, plays: dac / analyzer / nothing, neverAboveDbv, search, probe, rewired, putBack, load, hookup, load2}]}. Only the steps that will run are listed. It takes the same options as the run: levels=<JSON object>, every=<a level's name, true or false>, only=<step numbers from 0, such as 1,2>. What the run would refuse in them is refused here too. blocked says why the run would certainly be refused, or stop before a step plays. plan is a digest to send with the run (POST /recipes/{id}/run). |
| POST | `/api/v1/hookup/confirm` | `checks`, `key`, `by` | Confirm the hookup: {checks: [true, ...] (one for each check of GET /hookup, in order), key: GET /hookup's key, read with those checks (409 hookup_changed if the hookup has changed since), by: 'who confirmed it, and how'}. Only after the person at the bench has confirmed it. |
| POST | `/api/v1/alerts/clear` | `kind` | Clear the sticky warnings: {kind?: clipped/dropped/glitch/ranged} (none: all of them). |
| POST | `/api/v1/hookup/revoke` | none | Withdraw the hookup confirmation (stops live and the idle tone). |
| POST | `/api/v1/run` | `measurement`, `show` | Run one measurement: {measurement: thd/fr/noise/tvf/tvl/xtalk/zout/cmrr/wave/imd/maxout/trend/pop/gen/imp/wf/dac/nmod/oob/lowlevel/jtest/impulse, show?: bool}. Returns the job. The window goes to the measurement's page unless show is false (left out: as the preference followRuns has it). |
| POST | `/api/v1/repeat` | `measurement`, `show` | Run one measurement again and again: {measurement}. Each pass replaces the results on show; cancel the job to stop, and the last pass is saved as a run. Returns the job (kind repeat, with cycle). show?: as for a run. |
| POST | `/api/v1/sequence` | `measurements`, `show` | Run several measurements one after the other as one job, each as its page is set: {measurements: [...], show?: bool}. Returns the job. The window goes to each measurement as its turn comes unless show is false. (Steps with settings, loads and questions of their own: a saved test sequence, POST /api/v1/recipes/{id}/run, job kind recipe.) |
| GET | `/api/v1/jobs/{jobId}` |  | A job: state, progress, run ids, results, error. |
| GET | `/api/v1/jobs/{jobId}/points` |  | The points of the sweep a job is running, as they are measured: ?after=N (the points you hold), ?series=S (the curve you hold them of). {measurement, series, xUnit, count, after, points: [{trace, x, L: {reading: value}, R: {...}}]}. The job's progress carries points and series, so a change in the state says when to ask. |
| GET | `/api/v1/jobs/{jobId}/wait` |  | Wait for a job to finish: ?timeout=S (default 120, at most 600). It answers sooner when the job stops to wait for the bench (state waiting), and with the job still running when the timeout passes. |
| POST | `/api/v1/jobs/{jobId}/cancel` | none | Cancel a job (it stops at the next step, outputs silent). |
| GET | `/api/v1/recipes` |  | Every sequence: the built-in ones, your own, and what is planned (kind planned: not to be run), each at its default levels; folder: the sequence folder; unreadable: [{file, error}], the files in it that can't be read as sequences. |
| POST | `/api/v1/recipes` | `name`, `about`, `needs`, `before`, `device`, `session`, `levels`, `every`, `everyFormat`, `steps`, `from`, `ifExists`; taken back and ignored (a sequence as GET gives it): `id`, `kind`, `file`, `order`, `made`, `changed`, `format`, `version`, `builtin`, `picks`, `beforeAsks`, `levelText`, `older`, `aboutTpl`, `needsTpl`, `beforeTpl` | Save a sequence of your own, as a file in the sequence folder: {name, about?, needs?, before? (what to know or set before it starts: shown on the Run sheet, never a stop), device?, session?, levels?, every?, everyFormat?, steps: [{meas, name?, settings?, load?, ask?, askAfterPrevious?, note?, limit?, onFail?, series?, switch?}] (each runs with the app's defaults and its settings; preset and base, of a file before 0.57.0, are read and never written: a preset's values are saved in the step, and the answer's older says what that changes), from?, ifExists?: rename (the default: the first free id) / refuse (409 recipe_exists when the name is taken) / replace}. A sequence as GET gives it may be sent back as it is: the fields that are the app's own (id, kind, file, order, made, changed, format, version, builtin, picks, beforeAsks, levelText, aboutTpl, needsTpl, beforeTpl, older) are taken and ignored. |
| POST | `/api/v1/recipes/check` | `recipe`, `original`, `editing`, `levels` | Check a sequence without saving it: {recipe, original?: an id or a sequence, editing?: the id being edited, levels?: {level: choice}} -> {ok, problem, problems, id, file, clash, changes, steps, picks, levelText, worked, text, older}. Needs no project. Each step's setup is what it runs with. older: for a sequence that names a preset, the steps as saving it would make them, and what that changes. |
| POST | `/api/v1/recipes/load-preset` | `step`, `preset` | A step of a sequence with a preset's values in place of its measurement's own settings: {step, preset: a name} -> {step, limitRemoved, text}. Saves nothing. The step's limit is removed if the preset changes it from a noise level to an SNR, or back. 404 no_preset. |
| POST | `/api/v1/recipes/import` | `path`, `ifExists`, `save`, `name` | Read a sequence file in as one of your own: {path, ifExists?: refuse (the default) / replace / rename, save?: true}. With save false, only read: {recipe, id, file, clash}. older: for a file that names a preset, what saving it changed, as in the check. name is not taken (the sequence keeps the name its file gives) and is ignored. |
| GET | `/api/v1/recipe-runs` |  | The open project's runs of sequences, oldest first: which sequence, when, how it ended, each step's outcome. |
| GET | `/api/v1/speaker` |  | The project's own loudspeaker impedance, for the response Output impedance predicts into it. |
| PUT | `/api/v1/speaker` | `points`, `name`, `path`, `run` | Set the project's loudspeaker impedance (what Into a loudspeaker predicts the response into): {points: [[Hz, ohms, degrees]]}, {path} to a ZMA-style text file, or {run} naming an Impedance run; {name?}. |
| DELETE | `/api/v1/speaker` | none | Remove the project's loudspeaker impedance. |
| GET | `/api/v1/parts` |  | The bench's own parts: loads with their power ratings, dividers with what they take. |
| PUT | `/api/v1/parts` | `loads`, `dividers` | Replace the parts list: {loads: [{name?, ohms, watts}], dividers: [{name?, db, maxV}]}. |
| GET | `/api/v1/limits` |  | The project's limits beyond each measurement's own: rules on any reading, and limit curves. |
| PUT | `/api/v1/limits/rules` | `rules` | Replace the limits on readings: {rules: [{meas, reading, under?, nth?, channel?, min?, max?, margin?}]}. |
| PATCH | `/api/v1/limits/rules` | `index`, `was`, `rule`, `project` | Add, change or remove one limit on a reading, as the list stands now: {rule} adds it; {index, was, rule} changes the rule that was `was` (rule null removes it; a rule left out is 400 bad_limit); project?: the path of the project the edit was made in, 409 project_changed where another is open; 409 limit_changed where that rule was changed meanwhile. |
| PUT | `/api/v1/limits/curve/{measurement}` | `name`, `points`, `path` | Set the limit curve of the frequency response (fr) or the frequency sweep (tvf): {name?, points: [[Hz, lowest, highest]]} or {path} to a text file of such lines. |
| DELETE | `/api/v1/limits/curve/{measurement}` | none | Remove a measurement's limit curve (fr or tvf). |
| GET | `/api/v1/baseline` |  | The connected analyzer's own readings as the Analyzer baseline sequence last saved them, for the sample rate and wiring in use. |
| POST | `/api/v1/path/measure` | `what`, `by` | Measure the attenuator after the outputs or the divider before the inputs, alone in the loop: {what: 'pad' / 'divider', by?}. The figure goes into the path settings and the project saves the reading. |
| POST | `/api/v1/analyzer/relock` | `by` | Time this unit's clock relock at the rate in use (the rate changed away, held there 10 s with the outputs silent, and back, THD+N read until steady; a minute or two, the analyzer busy throughout, Outputs off stops it: 409 relock_stopped; no tone: 409 no_tone; an input past its limit: 409 input_limit): {by?}. Saved with the baseline; the wait after a change of sample rate follows the longest figure at the rate on Measured. The characterisation's rate-wait step times the same figure. |
| DELETE | `/api/v1/baseline` | none | Forget the connected analyzer's baseline for the rate and wiring in use. |
| POST | `/api/v1/analyzer/characterise` | `by`, `steps`, `baseline`, `confirm`, `level`, `check384`, `wiring` | Characterise the analyzer for DAC work, as a job (202): its own noise per range and capture rate, harmonics, low frequencies, modulation distortion, range steps, channels and polarity, the bench rewired at each prompt (POST /jobs/{id}/continue; the polarity prompt takes a choice, check or skip). {by?: who started it, steps?: the step keys to run (GET /analyzer/characterisation lists them; left out, every step marked default), baseline?: unbalanced or balanced (the analyzer's baseline for analogue readings read in the same job, where the bench is in that loopback), confirm: {key, checks} of the characterisation's own hookup at level as GET /analyzer/characterisation's sheet.levels gives it, read out to the person at the bench, level?: 0, 10 or 16.5, dBV, the level chosen on the sheet (0 left out), check384?: true to read the 384 kHz check with nothing playing on the shorted inputs, by the check's own code (left out: false; read only where steps hold shorted), wiring?: unbalanced or balanced, the inputs the DAC characterisation is for, each step read on that wiring's loopback and swap and saved for it alone (left out: unbalanced; since 0.51.0)}. Every part is read at 48, 96 and 192 kHz in one job, each prompt once, and the analyzer put back at its rate however it ends. In order: a part that plays (loopback, swap, rate-wait, the baseline) while the signal comes from a DAC is 409 dac_source_set (the shorted inputs and the polarity alone are not); no confirm is 400 confirm_needed (the only way to start one); a level the sheet doesn't offer 400 bad_request; one above an open project's ceiling 409 level_above_ceiling (close the project, or raise its ceiling on its Project page: never changed here); an analyzer whose serial can't be read 409 unit_unknown; another key 409 hookup_changed; a check not confirmed 400 hookup_incomplete; nothing to run 400 nothing_ticked. No project is needed. Starting withdraws the page's hookup. The job stops at once if the source becomes a DAC, the open project's ceiling drops under its level, or the analyzer opened again after a change of rate is another one. Each part saved per rate beside the unit's baselines when it is finished (one that can't be saved stops the job); the job's result says how it ended (ending: endingLead, then endingRates, a line per rate) with each rate's readout (readouts). |
| POST | `/api/v1/analyzer/characterise/prepare` | none | Before the characterisation sheet asks for anything to be disconnected: the outputs are disarmed and the page's hookup withdrawn at once (logged), live mode and the tone kept between runs stop, and it answers (as GET /analyzer/characterisation does) only once nothing plays any more; 409 still_playing if that takes longer than a few seconds (the sheet then doesn't open). 409 busy while a job runs. |
| GET | `/api/v1/analyzer/characterisation` |  | The analyzer's own figures for the connected unit: {rate, wiring, figures (the characterisation saved at the capture rate and input wiring in use; null: none saved, words say why), steps: [{key, ask, needs, default, do, reads}], connected, unit {label}, wirings (per wiring: state current, outOfDate, skipped, none or notBuilt, made, rates, words, short, action), readout, baseline, baselines, others (other units with figures saved, by label), hookup {key, checks, lead} (the characterisation's own), sheet {parts, options, stages}, and since 0.37.0 charRates, chars (per wiring and kind, a state per rate, each from that rate's own record), check384 (the 384 kHz line), dacJudged (the state at the rate DAC measurements capture at) and readouts (each rate's), and since 0.51.0 stepsBalanced (the steps as the balanced procedure asks for them) and readoutsByWiring (each wiring's readouts by rate)}. The unit's serial is never in it. |
| GET | `/api/v1/analyzer/check384` |  | Whether the 384 kHz sample rate is offered for the analyzer connected, and the analyzer's own 384 kHz check that decides it: {available, case (noAnalyzer, notChecked, partMissing, failed, notJudged, otherFirmware, passed), words (the case in twelve words at most, as the greyed control says it), why (two or three sentences), checkedAt (the date of the check it rests on, when available), connected, parts: [{key (quiet or dac), name, hint, state (none: not saved, or saved in a shape this version can't read; failed: saved but not whole or not passed; notJudged: part of a recording may be missing; otherFirmware; passed), made, madeWords (its day, in words), firmware, rows: [{id, figure, where, input, at384, at192, readUnit (the unit of at384 and at192), value (the figure judged), unit (its unit), limit, verdict (pass, fail, not read or not judged)}], notes, head, steps, reads}], tolerances: [{name, figure, value, unit, from}], notMeasured (what the check does not measure, in words), figureHints ({figure: its hint}), running (the check's job when it is the program's latest job, else null: its state says whether it still runs)}. While a part runs or waits the settings can't be changed (409 busy). GET /state's capture384 begins as this does, its parts a dict {quiet, dac} of each part's state. Saved for the unit (its serial, never in it), not for a project. |
| GET | `/api/v1/analyzer/check384.csv` |  | The analyzer's own 384 kHz check as CSV: one row per figure (part, figure, where, input, at_384_khz, at_192_khz, read_unit, figure_judged, unit, limit, verdict: the figure as read at each rate in read_unit, the figure judged in unit, its limit in words, pass, fail, not read or not judged), then a row for each thing it does not measure. |
| POST | `/api/v1/analyzer/check384/export` | `path` | Write the analyzer's own 384 kHz check out as a CSV file (as GET /analyzer/check384.csv gives it): {path} -> {path, bytes}; a path that is a folder, or can't be written, 400 bad_path. |
| POST | `/api/v1/analyzer/check384` | `part`, `by` | Run one part of the analyzer's own 384 kHz check, as a job (202) whose first prompt says what to connect (POST /jobs/{id}/continue): {part: quiet (nothing playing: the inputs shorted; no project needed) or dac (with a DAC this computer plays to, by the DAC routes in force: a project, a digital Signal source, the DAC hookup confirmed and the DAC checked, as for any DAC test), by?: who started it}. The analyzer's outputs never play in it. Each part is saved for the unit, passed or failed, with the firmware it runs; the 384 kHz sample rate is offered once both have passed with that firmware. In order: another part 400 bad_request; no analyzer 409 not_connected; 409 rate_mismatch; a job running 409 busy; a serial that can't be read 409 unit_unknown; then for dac: 400 dac_source_needed, 409 no_project, 409 dac_hookup_not_confirmed, 409 dac_not_checked, a DSD format 400 bad_request. Starting quiet withdraws the page's hookup. |
| GET | `/api/v1/audio/devices` |  | The computer's audio output devices and what each offers: {devices: [{id, name, transport, channels, rates, formats, volume, mute, dop, about, transportAllowed}], source, demo}. The simulated DACs in demo mode; on a real analyzer the computer's audio output devices, each also with default, inUse and heldElsewhere, and default (the id of the computer's default output); none, with words saying why, where the program has no access to them. |
| GET | `/api/v1/dac` |  | The DAC as set up: {source, route, devices, device, open, readback, soleUse, computerPlays (how this computer plays test files: device, system, failed with audioWords, or simulated), checks: the last DAC check's path checks [{name, word, detail, figures}], checkedAt, runId, l1Dbfs, l2V, l1Why, l2Why (why L1 or L2 has no figure, as the check recorded it), gainDbVfs, ppm, driftPpmPerS, dsdOffsetDb, restorePending, silent, sentence, plan (what the next converter sweep, crosstalk sweep and Data logging will play: {points, parts}, {samples, spacingS, parts} or {refused})}; checkedWords when the device and format in force have no DAC check. |
| POST | `/api/v1/dac/check` | `show` | Run the DAC check (the dac measurement: the path checks, L1 and L2, the clock), as a job (202): {show?: bool}. Needs dac.source Audio device or Test files (400 dac_source_needed) and the DAC hookup confirmed (409 dac_hookup_not_confirmed). |
| POST | `/api/v1/dac/release` | none | Give the held audio device back: the stream stopped and closed, its rate, format, volume, mute and sole use put back as they were found. {released, device, restored, dac}. |
| POST | `/api/v1/dac/dismiss` | `device` | Dismiss the restore records saved from an earlier session for devices not attached (restorePending): nothing is put back for them. {device?: the device's id; left out, every one}. One another running session holds is never dismissed. {dismissed: [device ids], dac}. |
| POST | `/api/v1/dac/testfiles` | `path`, `measurements` | Write the test files of DAC measurements, each with its audible header, and their manifest: {path?: a folder (the project's recordings folder without one), measurements?: [dac, thd, ...] (left out: dac)}. Returns the manifest with folder, measurements and format. |
| POST | `/api/v1/dac/signal` | `spec` | A signal description read as sent, no hardware: {spec: {kind, rate, bits, level?, freq?, channels?, params?, dither?, zero?, seed?}}. Returns its description, period, lines, the four level figures (figures.db: rmsDbfs, peakFormulaDb, largestSampleDb, truePeakDb), notes, rounding, digest and asSent (THD+N, noise, its own strongest lines). |
| GET | `/api/v1/recipes/{id}` |  | One sequence, with its steps, at its default levels, or at those in ?levels=<JSON object> ({"level": "2v"}) or ?pick.<level>=<choice id or a number> (pick.level=2v); ?raw=1: as its file has it (levels, tokens and placeholders as written). |
| PUT | `/api/v1/recipes/{id}` | `name`, `about`, `needs`, `before`, `device`, `session`, `levels`, `every`, `everyFormat`, `steps`, `from`; taken back and ignored (a sequence as GET gives it): `id`, `kind`, `file`, `order`, `made`, `changed`, `format`, `version`, `builtin`, `picks`, `beforeAsks`, `levelText`, `older`, `aboutTpl`, `needsTpl`, `beforeTpl` | Replace one of your own sequences: the sequence, as POST /recipes takes it but without ifExists ({name, about?, needs?, before?, device?, session?, levels?, every?, everyFormat?, steps, from?}, and the app's own fields id, kind, file, order, made, changed, format, version, builtin, picks, beforeAsks, levelText, aboutTpl, needsTpl, beforeTpl, older taken and ignored); its id and file stay what they are (a built-in one can't be changed: copy it). older: for a sequence that names a preset, what saving it changed, as in the check. |
| DELETE | `/api/v1/recipes/{id}` | none | Delete one of your own sequences. |
| POST | `/api/v1/recipes/{id}/copy` | `name` | A copy of any sequence as one of your own, to change: {name?}. older: for a sequence that names a preset, what saving the copy changed, as in the check. |
| GET | `/api/v1/recipes/{id}/levels` |  | The levels a sequence runs at in the open project: {id, levels: those the project saves for it (chosen on its card, only those away from the default), picks: every level's, levelText: their words, every: the level it runs through in turn as its card's tick was left, or null, worked: what each entry from the project comes to, in words, series: what a run at every level would make of it as the project stands, {level, rounds, entries, skipped: [{entry, same, id, sameId}], unmet: [{entry, id}] (entries the project can't give yet: the run is refused until it does)}, or null}. Without a project, its defaults. |
| PUT | `/api/v1/recipes/{id}/levels` | `levels`, `every` | Save in the open project the levels a sequence is to run at, as chosen on its card: {levels: {level: choice id or a number in its own unit}, every?: a level's name, true or false}; a level not given is back at its default ({} forgets them); every is the card's tick Run at every level in turn, saved until changed (with every sent, levels may be left out). Saved in the project file per sequence id; a run that names no level, or no every, runs at these. Answers as GET. |
| POST | `/api/v1/recipes/{id}/run` | `show`, `levels`, `every`, `only`, `plan` | Run a sequence as one job (202). It waits wherever a step asks something: POST /jobs/{id}/continue. {show?: bool, levels?: {level: choice id or a number}, every?: a level's name or true, only?: [steps, from 0], plan?: recipe.plan from GET /hookup?recipe=<id>}. If plan is sent and the sequence has changed since that description was read, the run is refused, 409 plan_changed, and the hookup's confirmation ends. only (since 0.52.0) runs those steps alone, with the steps whose results they use, each in its place, through the same checks as a whole run (the window's Run again what failed); without it, the steps the project has saved as turned off (PUT /recipes/{id}/steps) don't run (every step off: 409 all_steps_off); a timed rest runs before the step after it; with every, the sequence runs at each entry of that level in turn, a round each, saved as a sequence run of its own (a step that doesn't follow the level runs once; an entry that comes to the same level as one before is left out); left out, every is as the project saves it for the sequence: the window goes to the Test sequences page as it starts, and stays there, unless show is false; a level not given runs at the one the project saves for the sequence (PUT /recipes/{id}/levels), else at its default. |
| GET | `/api/v1/recipes/{id}/steps` |  | Which steps of a sequence the open project has saved as turned off (since 0.52.0): {id, off: [steps, from 0], added: [], dependsOn: [{step, uses, words}]} (dependsOn: a step that uses another step's result, and which). |
| PUT | `/api/v1/recipes/{id}/steps` | `off` | Save in the open project the steps of a sequence turned off, its ticks on the Test sequences page (since 0.52.0): {off: [steps, from 0]} ([] turns every step on). A step that uses the result of one turned off is turned off with it: added lists those, and sending the earlier list undoes it. A timed rest has no tick (400). Saved in the project file per sequence id; a sequence file is never written. Answers as GET. |
| POST | `/api/v1/recipes/{id}/export` | `path` | Write a sequence out as a file of its own, to post or save: {path} -> {path, bytes}. |
| POST | `/api/v1/jobs/{jobId}/abort-step` | `step`, `round` | Abort this step (since 0.52.0): end the step of a test sequence now running, {step: its index, from 0, as the job's progress.index names it, round?: the round, as progress.recipe.round names it, required in a run at every level}, the outputs silenced at once and made sure of; it is saved as a Stop would save it (a sweep saved as far as it got, not graded), reads aborted, and the sequence goes on with the next step; a step that uses its result is skipped. On a timed rest it skips the rest. Taken only while the step measures or waits at its prompt: once its result is being saved, a second time, another step or another round, 409 step_changed; no step running: 409 not_running. A Stop (POST /jobs/{id}/cancel) still ends the whole sequence. |
| POST | `/api/v1/jobs/{jobId}/skip-rest` | `step`, `round` | Skip a timed rest counting down (since 0.52.0): {step: the rest's index, from 0, round? as for abort-step}; the sequence goes on at once. Another step, a rest already skipped or ended: 409 step_changed; not a rest: 409 not_resting. |
| POST | `/api/v1/jobs/{jobId}/continue` | `prompt`, `by`, `answer`, `choice` | A waiting job (state waiting, its prompt says what to do at the bench): carry on, {prompt, by?, answer?, choice?}. Only once the person at the bench has done it. prompt: the number of the prompt answered (the job's prompt.n, as shown to them): one no longer up is 409 prompt_changed and nothing carries on. by: who said so, and how; without a usable one it is recorded as the project's operator, else this computer's user. A plain Continue is never taken as an answer: a prompt whose needs is choice takes choice (the id of one of its choices), answer takes something typed in answer (its note names what), choice or answer either; without it the Continue is refused, 400 answer_needed, saying what is needed, and the prompt stays up. |
| POST | `/api/v1/live/start` | `measurement`, `show` | Start live mode, readings that keep updating until stopped: {measurement: thd/noise, show?: bool} (the window goes to its page unless show is false). |
| POST | `/api/v1/live/peak/reset` | none | Start live mode's peak hold again from the next block. |
| POST | `/api/v1/live/record` | `seconds` | Record the blocks that live mode analyses, one after another, to a WAV file in the project's recordings folder: {seconds}. pieces is the number of separate stretches in the file (1 means one piece). For a recording in one piece, use POST /capture. |
| POST | `/api/v1/live/record/stop` | none | Stop the recording now (it saves what it has). |
| POST | `/api/v1/capture` | `seconds`, `range`, `fill` | Record both inputs in one piece to a WAV file in the project's recordings folder, as a job (202). The analyzer only listens. Every frame that it delivers is written, and nothing is analysed. {seconds: 0.5 to 600, range?: the input range for the recording, in dBV (0, 6, 12, 18, 24, 30, 36 or 42; default: the current range), fixed during the recording and put back afterwards, fill?: true to write zeros for estimated losses too (default: false)}. Returns {path, seconds, of, done, closing, why, warning, lost: [{frame, frames, cause, estimated, filled, withinFrames, placeWithinFrames}], lostBefore, startedAt, frames, rate, inputRange, job}. GET /state has the same object as its capture field. The conditions are those of continuous mode when it only listens, and no hookup confirmation is needed. Refusals: 409 no_project, not_connected, busy, rate_mismatch, dac_live_not_offered. |
| POST | `/api/v1/capture/stop` | none | End the recording of the inputs now and save what was recorded. The answer comes once the file is closed, or after 10 s with done false and closing true if it is not closed by then. 409 not_recording if nothing is recording. |
| POST | `/api/v1/diagnostics/bundle` | none | One zip of logs, settings, recent runs, the analyzer's status and calibration and versions, for someone helping. |
| POST | `/api/v1/outputs/off` | none | Silence the analyzer now: cancels a running job, stops live and the tone kept between runs. |
| POST | `/api/v1/live/stop` | none | Stop live mode (the outputs go silent); its last view is held until a run, live or a save (POST /live/keep) takes its place. |
| GET | `/api/v1/live/latest` |  | The newest live result: ?after=SEQ (null when nothing newer); after a stop, the view held from it, live.stopped true. |
| POST | `/api/v1/live/keep` | none | Save the live view (its average) as a run; after a stop, the view held from it. |
| GET | `/api/v1/results/{measurement}` |  | The run on show for a measurement, analysed with the current settings (?graph=0: readings only). It waits while its recording is being read (an analysis again, a DAC tone's spectrum, the spectrum's columns for another axis); ?wait=0 answers at once with what is to hand, reading: what is being read and for what. |
| POST | `/api/v1/results/{measurement}/analysis` | `mode`, `regrade`, `run`, `wait` | How a page built on its presentation (Level & distortion) shows its run on show: {mode: "as measured" (its stored results and the grade saved with it) or "analysed again" (under today's analysis settings), regrade?: with "as measured", true grades it against today's limits (gradedNow, never saved; 409 regrade_needs_recalculate where it was graded by another rule), false shows the saved grade again, run: the run it is for, needed with regrade (400 without it; 409 not_on_show where that is not the run on show; a refusal leaves no regrade asked), wait?: false (answered at once while its recording is read, reading saying so; true, the default: once it is in)}; the results as GET gives them. |
| GET | `/api/v1/results/{measurement}/spectrum` |  | The spectrum of the run on show between ?fmin= and ?fmax= Hz (?wait=0: 409 still_reading or held_for_measurement at once while its recording is read), at the graph's full number of columns: every bin of a narrow stretch (thd, noise, gen, imd at one level). ?run= for another run; Level & distortion: ?analysis= (as measured, analysed again: the page's by default), and for a DAC run ?stimulus= (one tone, drawn from its raw capture for display). |
| GET | `/api/v1/results/{measurement}/readings` |  | The run on show's readings as rows of [reading, L, R] text, as the report prints them, and places: where a limit rule finds each row ({reading, under?, nth?}, or null) (?wait=0: at once, as GET /results?wait=0). |
| GET | `/api/v1/compare/{measurement}` |  | Runs of one measurement side by side (?wait=0: 409 still_reading or held_for_measurement at once while a run's recording is read): every reading, a column per run, and their difference (?runs=r0001,r0002; left out: the runs laid over the graph and the run on show; ?analysis=now/measured: each run analysed as the page is set now, the default, or as it was made; ?format=csv: the same table, its names and cells in the page's words as the window's table says them, a minus sign the hyphen-minus and no cell beginning with a plus sign). |
| POST | `/api/v1/compare/{measurement}/save` | `runs`, `analysis` | Write the side-by-side table of runs as a CSV into the project's reports folder: {runs?, analysis?: now/measured}. |
| GET | `/api/v1/results/{measurement}/plot.png` |  | A PNG of the run on show: ?view=&width=&height=&theme=; a DAC run that played several tones: ?stimulus= (the default tone by default), ?fitted=1 (its fitted tones as stems). |
| GET | `/api/v1/runs` |  | The open project's runs, oldest first: {runs: [...]}; ?suspect=1: only those marked suspect (flags). |
| GET | `/api/v1/runs/{runId}/audio.wav` |  | A run's recording as a WAV file (2 channels, 32-bit float, 1.0 = 1 V at the device, any gain before the inputs taken out), carrying its notes: ?part= (main, or another pair the run saved), ?normalise=1 or ?normalise=true (0, false or left out keeps the volts; any other value is refused, 400 bad_query), ?scale=range (1.0 for the input range's most at the device, the factor back to volts in the notes), ?serial=1 or ?serial=true (the unit's serial number in the notes, this once; any other value is refused, 400 bad_query). |
| POST | `/api/v1/runs/{runId}/audio` | `path`, `part`, `normalise`, `scale`, `serial` | Write a run's recording to a WAV file, its notes in a text file beside it: {path?, part?, normalise?, scale?, serial?} (the project's recordings folder without a path; scale volts or range; serial: the unit's serial number in the notes, this once). Returns {path, bytes, rate, frames, seconds, part, parts, peakV, fullScaleV, extDb, scale, voltsAtOne, inputRange, unitLabel, serialIncluded, unitLabelKept, unitLabelWords, notesPath}. |
| GET | `/api/v1/runs/{runId}/residual.wav` |  | What's left of a run, to be heard: a Level & distortion or Signal generator run's residual (the record less its fundamental, in the band), or an SMPTE / DIN IMD run's demodulated products; a WAV, 2 channels, 16 bits, raised to a comfortable level (the X-Gain-Db header says how far). 409 nothing_to_hear for other runs. |
| POST | `/api/v1/runs/{runId}/residual` | `path` | Write what's left of a run, to be heard, to a WAV file: {path?} (the project's recordings folder without one). Returns {path, bytes, what, rate, seconds, gainDb, rmsV}. |
| GET | `/api/v1/runs/{runId}/stretch` |  | A stretch of a Level & distortion, Signal generator or Noise & hum run's first block: ?from=&to= (ms). Returns {from, to, frames, window, binHz, levels, peaks, spectrum, waveform, blockMs}: the stretch's own spectrum, waveform and level. |
| POST | `/api/v1/tvf/testfile` | `path` | Write a WAV file of the stepped frequency sweep's tones, to play from an outside source (a computer through a DAC, a CD): {path?} (the project's recordings folder without one); its format and timing are the tvf.file* settings. Returns {path, bytes, rate, bits, tones, frequencies, seconds, toneS, gapS, dbfs, needS, short}. |
| GET | `/api/v1/runs/{runId}` |  | One run: the settings it was taken with, its results, its verdict. |
| GET | `/api/v1/runs/{runId}/data.csv` |  | A run's data as CSV (what a report's CSV holds): its details and notices; every reading as the window's All results gives it, one a row (reading, L, R, how it stands, table); its page's tables, each a block (table, title); its checks (check, word, detail, at) and each check's evidence, a record a row (evidence, name); every run's readings at full precision, a reading and channel a row, its number, unit and bound each in a column (their procedure, key and channel the ids; an analogue run's keys its figures' presentation ids); every point of its graphs; its words the window's, its numbers as they always were, every minus sign the hyphen-minus and no cell beginning with a plus sign (for programs and spreadsheets): ?analysis=now (as the window shows it, the default) or measured; a DAC run that played several tones: ?stimulus= adds the spectrum shown at that tone (the file named by it). |
| GET | `/api/v1/runs/{runId}/plot.png` |  | A PNG of one run as it was taken: ?view=&width=&height=&theme=; a DAC run that played several tones: ?stimulus=, ?fitted=1. |
| PUT | `/api/v1/runs/{runId}/annotations` | `annotations` | Replace a run's notes on its graph: {annotations: [{view, x, y, text}]}. |
| POST | `/api/v1/export/png` | `runId`, `measurement`, `view`, `theme`, `width`, `height`, `overlays`, `zoom`, `title`, `stamp`, `stimulus`, `analysis`, `fitted`, `kept`, `channels`, `axes` | Save a graph as a PNG in the project's reports/graphs folder: {runId? / measurement?, view?, theme: light/dark/bw, width?, height?, overlays?: [runId] or true (the window's), zoom?: {x0, x1, y0, y1}, title?, stamp?: true or text, analysis?: as measured/analysed again (Level & distortion), stimulus?, fitted?, kept?, channels? (a DAC run's tone, its fitted tones as stems, what the run saved of it, the channels drawn: L, R or LR; a picture of one tone draws no overlay), axes? (the window's axes: {x, y: {lo, hi, unit, ticks: [[value, words]]}} in data coordinates; each put into the picture's unit, or left as the picture draws it where the units can't be compared)}. |
| GET | `/api/v1/runs/{runId}/steps/([0-9]+)` |  | A stepped sweep's step (from 0): its spectrum and triggered waveform. |
| GET | `/api/v1/runs/{runId}/results` |  | One run analysed with the current analysis settings (as an overlay shows it; ?wait=0: 409 still_reading or held_for_measurement at once while its recording is read); ?analysis=measured: as it was made (an overlay on a page showing its own run as measured). |
| POST | `/api/v1/runs/{runId}/analyse` | `settings`, `keep` | Analyse a saved run again from its recording with its own settings, with no analyzer opened and nothing played: {settings?: {group: {key: value}}, analysis and view settings only (a capture setting is 400 capture_setting), keep?: true stores the result as a new run naming the run it came from}. |
| POST | `/api/v1/runs/{runId}/open` | `settings`, `wait` | Put a run on show (its page opens in the window): {settings?, wait?} (settings page, the default: analysed with the page's analysis settings; run: the page's analysis settings are first set to the run's own; refused (409 run_of_sequence) for a run made by a test sequence; wait false: answered at once while its recording is read, as GET /results?wait=0). |
| DELETE | `/api/v1/runs/{runId}` | none | Move a run and its recordings to the project's trash (it can be restored). |
| PUT | `/api/v1/runs/{runId}/note` | `note` | A run's note: {note} (free text; empty removes it). |
| POST | `/api/v1/runs/export` | `runIds`, `path`, `serial` | Write runs of the open project, recordings and all, to an archive another project can import: {runIds, path, serial?} (serial: true, the default, keeps the analyzer's serial number as the runs record it; false leaves it out, and any file that still holds it). Returns {path, bytes, runs, serialIncluded}. |
| POST | `/api/v1/runs/import` | `path`, `runIds`, `list` | Copy runs into the open project from a runs archive, a project's export or a project folder: {path, runIds?} (all without runIds); {path, list: true} only lists what is there. |
| PUT | `/api/v1/runs/{runId}/name` | `name` | A run's own name beside its number: {name} (60 characters; empty removes it). |
| GET | `/api/v1/presets` |  | Every measurement's presets: {presets: {measurement: [{name, made, settings, limit}]}}. |
| GET | `/api/v1/presets/{measurement}` |  | One measurement's presets. |
| PUT | `/api/v1/presets/{measurement}` | `name`, `settings`, `limit` | Save a preset: {name, settings?, limit?} (without settings: the measurement's settings in force and its limit). |
| POST | `/api/v1/presets/{measurement}/apply` | `name` | Apply a preset: {name}. Returns {changed, ignored}. |
| DELETE | `/api/v1/presets/{measurement}/{name}` | none | Delete a preset by name. |
| GET | `/api/v1/trash` |  | The project's trash: runs deleted, newest last. |
| POST | `/api/v1/trash/{runId}/restore` | none | Bring a run back from the trash. |
| DELETE | `/api/v1/trash` | none | Empty the trash: its runs are deleted for good. |
| PUT | `/api/v1/overlays/{measurement}` | `runIds` | Overlay earlier runs on a graph: {runIds: [...]} (at most 4). |
| GET | `/api/v1/view` |  | What the window shows: {page}. With no project open, page is projects (the Projects page) or analyzer (the Analyzer page). |
| PUT | `/api/v1/view` | `page` | Show a page in the window: {page: thd/fr/noise/tvf/tvl/xtalk/zout/cmrr/wave/imd/maxout/trend/pop/gen/imp/wf/dac/nmod/oob/lowlevel/jtest/impulse/project/recipes/analyzer/signal/projects}. With no project open, projects and analyzer are shown at once. Any other page is shown when a project is next opened; the answer gives the page shown now. With a project open, projects is refused (409 project_open): use POST /project/close. |
| POST | `/api/v1/window` | `command`, `args`, `timeout`, `done`, `ok`, `looks` | Ask the window to do something of its own, and hear how it then looks: {command, args?, timeout?}. command: looks (nothing but the answer); a menu command (run, once, stop, check, guide, explain, find, undo, redo, mono-toggle, layout-A/B/C/D, layout-next, theme-dark/light/auto/toggle, run-older, run-newer); topic-KEY (open a Guide topic), topic-close, page-PAGE; on the graph on show, in its own units: zoom {x0, x1, y0?, y1?}, zoom-back, zoom-reset, cursor {x}, cursor-clear, pin {x}, pin-remove {n}, pins-clear, marker {id}, marker-close, channel {channel: L/R, shown?}, snap {on?}, plot-height {px}; and dates {format: Auto/ISO/Day first/Month first}, descriptions {on?} (Show descriptions), fold {panel: 'page:Title', folded?}, tile {tile, shown?}, tiles-all, sort {table, column, descending?}. The window answers an ask with {done: n, ok, looks}. Returns {n, command, done, reason, window}: done false when no window is open (window null) or the command had nothing to do; window: {page, layout, theme, appearance, dates, mono, channels, snap, guide, topic, descriptions, folded, tiles, tilesOff, sort, plotHeight, graph: {kind, title, view, x, y, zoomed, markers, marker}, cursor: {x, readings}, pins: [{x, readings}]}. |
| POST | `/api/v1/window/front` | none | Bring the window to the front: back from the Dock if it was minimised, the app shown if it was hidden, the window in front of the others and the app made active (what opening Timbrescope.app while it runs asks for). Returns {window, front}: window false when there is none to show (headless, or the self-test's hidden one), and true for an app with a window from the moment its API answers, while it is still starting; front true once the window has done it, false when it couldn't within 3 s (it then does it as soon as it can, an app still starting once its window is open). |
| GET | `/api/v1/project` |  | The open project ({id, name, path, created, fields, runs}), or null if no project is open. |
| PATCH | `/api/v1/project` | a session setting (the Project page's fields): `name`, `dut`, `kind`, `device`, `model`, `serial`, `tubes`, `load`, `loadWatts`, `loadTol`, `rated`, `ratedUnit`, `ratedLoad`, `ceiling`, `rs`, `operator`, `notes` | Edit the open project's fields: {name?, dut?, device?, model?, serial?, tubes?, operator?, notes?, or any other of the session settings}. |
| GET | `/api/v1/projects` |  | The projects in the projects folder, the recent list, both combined as known (most recently opened first), and the preferences. |
| DELETE | `/api/v1/projects` | `projects` | Move projects that are not open to the Trash, runs and all (since 0.56.0): {projects: [{path: its folder, confirm: its name, who?: its identity, as known in GET /projects gives it (null matches no project)}]}. Returns {deleted: [paths], failed: [{path, name, code, say}]}: a project that can't be deleted is named there and the others are still deleted. 409 busy while anything measures, continuous mode included. |
| POST | `/api/v1/projects` | `name`, `fields`, `path`, `location`, `folder`, `template`, `shown` | Make a new project, with the default settings, and open it: {name, fields?: {dut, device, ...}, path?: its wiring, {mode, out?, in?} (if left out, the default wiring), location?: its folder, or folder?: the folder to put it in, template?: a template's name, shown? (since 0.56.0): what the form that asked for the wiring showed, {kind, dac, changed?}: 409 sequence_changed if that sequence is now for another kind of device}. With a template, the answer's ignored lists the settings of the template that were not used, each with the reason. |
| POST | `/api/v1/projects/open` | `path`, `reopen` | Open a project: {path}, its folder; or, since 0.54.0, {reopen: id}, with the id from reopen in GET /state, to open the project that Reopen offers. 409 project_open if a project is open; 409 offer_gone if the offer is no longer valid. |
| POST | `/api/v1/project/save-as` | `name`, `location`, `folder`, `includeRuns` | Copy the open project and continue in the copy: {name?, location? or folder?, includeRuns?: true}. |
| POST | `/api/v1/project/close` | `reopen`, `project` | Close the open project and show the Projects page: {reopen?: false, project?: the folder of the project to close}. If another project is open, nothing is closed (409 project_changed). With reopen true, which needs project, as the window's Close the project and characterise sends it, the Analyzer page is shown instead, and GET /state's reopen offers the project to be opened again (since 0.54.0). It answers when the outputs have stopped. If that takes more than a few seconds, the project stays open (409 still_playing). |
| DELETE | `/api/v1/project` | `confirm` | Close the open project and move its folder, with everything in it, to the Trash: {confirm: its name}. |
| DELETE | `/api/v1/projects/recent` | `path` | Take a project off the recent list (nothing on disk is touched): {path}, as the list gives it or one that comes to the same place (404 no_such_project: none on the list is there). |
| PATCH | `/api/v1/prefs` | a preference: `openLastAtStart`, `followRuns`, `resultLayout`, `checkForRelease` | App preferences: {openLastAtStart?: bool, followRuns?: bool (the window goes to whatever starts running; on unless turned off), resultLayout?: columns or ledger (the layout of the results on every measurement page), checkForRelease?: bool (GitHub is asked once, as the window opens, whether a newer version is out; on unless turned off)}. |
| POST | `/api/v1/dialog` | `start`, `kind`, `types`, `name` | Ask the person at the window to choose: {start?, kind?: folder/open/save/project (a project folder, or a project exported as a .zip), types?: ['Setups (*.json)'], name?} -> {path} (null if cancelled); for project, {path, folder: whether it is a folder} (since 0.56.0). Window only. |
| POST | `/api/v1/references` | `path`, `text`, `name`, `traces`, `f0`, `cycles` | Import a simulation from LTspice: {path} (a text export or a .raw file) or {text}, name?, traces? (names, for a .raw), and for a transient f0?, cycles?. An AC analysis is drawn on Frequency response; a transient is read for its harmonics and THD, shown on Level & distortion. |
| GET | `/api/v1/references/{refId}` |  | An imported simulation: {id, name, kind: ac/tran, traces: [{name, step, f, gain, phase}]}, or for a transient [{name, step, f0, cycles, vrms, dbv, dc, thd, thdPct, harmonics: [{n, hz, dbc, dbv, phase}], wave: {dt, v}}]. |
| PUT | `/api/v1/references/{refId}` | `shown`, `name` | Show or hide an imported simulation, or rename it: {shown?, name?}. |
| DELETE | `/api/v1/references/{refId}` | none | Delete an imported simulation. |
| PUT | `/api/v1/weighting` | `name`, `points`, `path` | The project's own weighting curve (Weighting: User): {name?, points: [[Hz, dB], ...]}, {path: a two-column text file} or {points: null} to clear it. |
| GET | `/api/v1/fr/correction` |  | What the frequency response takes out: the stored loopback calibration and the correction curve, {cal, curve}. |
| POST | `/api/v1/fr/calibration` | `runId` | Store a Frequency response run as the loopback calibration: {runId?} (the run on show unless named). |
| DELETE | `/api/v1/fr/calibration` | none | Forget the stored loopback calibration. |
| PUT | `/api/v1/fr/curve` | `name`, `points`, `path` | The project's correction curve: {name?, points: [[Hz, dB] or [Hz, dB, degrees], ...]}, {path: a text file of two or three columns} or {points: null} to clear it. |
| POST | `/api/v1/generator-reference` | `dbv`, `runId`, `measurement` | Set the generator reference, 0 dBrG (path.genRef): {dbv}, or {runId?, measurement?} to take the generator level a run used (default: the Level & distortion run on show). |
| GET | `/api/v1/setup` |  | The open project's setup: every setting but the device's name, serial, operator and notes, the DAC's audio device (dac.device), and the Generator's file (gen.file) where it is a path on this computer. noiseLimitAs (since 0.59.0) is {limit, level}: level is true if the noise limit was set as a level, and false if it was set as an S/N. |
| POST | `/api/v1/setup` | `setup`, `path`, `template`, `project`, `who` | Apply a setup to the open project: {setup: {...}}, {path: a .qa403setup.json file} or {template: a name}. Returns {applied, changed, also (since 0.56.0: the curves and limits that changed, by name), ignored, settings, changes}. Since 0.56.0, in all three forms: the hookup must be confirmed again; Open-circuit measurement is never turned on; the request is refused (409 busy) while a measurement runs, continuous mode included. project?, who? (since 0.56.0): the folder and identity of the project it is meant for, from project in GET /state (409 project_changed if another is open). With path and neither of them, it is meant for the project that is open when the request arrives. |
| POST | `/api/v1/setup/export` | `path` | Write the open project's settings to a file: {path}. The Project page's fields (session) and the demo device (analyzer.demoDevice) are not in the file (since 0.56.0). |
| GET | `/api/v1/templates` |  | The saved templates: [{name, from, made, path: the wiring a project made from it starts with, source: its Signal source, dacOutput: how the DAC's outputs are wired, if the source is a DAC}]. |
| POST | `/api/v1/templates` | `name` | Save the open project's setup as a template: {name}. |
| DELETE | `/api/v1/templates/{name}` | none | Delete a template by name. |
| POST | `/api/v1/project/export` | `path`, `serial` | Write the open project, runs and all, to a zip: {path, serial?} (serial: true, the default, keeps the analyzer's serial number as the project records it; false leaves it out, with the reports and any file that still holds it). Returns {path, bytes, serialIncluded}. |
| POST | `/api/v1/projects/import` | `path`, `folder` | Unpack a project zip into the projects folder (or {folder}) and open it: {path, folder?}. |
| GET | `/api/v1/log` |  | The open project's event log (the app's own with no project open): ?after=N; ?all=1 with the older entries archived beside the project. |
| POST | `/api/v1/report` | `format`, `runIds`, `scope`, `sections`, `views`, `marginDb`, `theme`, `title`, `recipeRun`, `series`, `analysis`, `tones`, `stimulus`, `selection` | Make a report: {format: pdf/csv/both, runIds? / scope?: shown/latest/all / recipeRun?: q id / series?: job id, sections?: {cover, summary, grades, contents, graph, harmonics, readings, checks, settings, notes, combined, log, record (off unless asked: a run's full record, every reading procedure by procedure and the confirmed checks' evidence; its CSV holds it always)}, views?: shown/all/[view]/{measurement: [view]}, analysis?: now/measured, marginDb?, theme?: light/bw, title?, tones?: default/shown/every (a run that played several tones: the default tone with the others in a table, the tone on screen, every tone), stimulus? (the tone on screen, or {measurement: tone}), selection? ({measurement: what the window's graph drew of the run on show: {runId, view, analysis, stimulus, kept, fitted, channels}}, taken whole)}. |
| GET | `/api/v1/files` |  | Download a file the app made (a report): ?path= (inside the projects folder or the open project). |
| POST | `/api/v1/reveal` | `path` | Show a file the app made in the Finder: {path} (inside the projects folder, the open project or the sequence folder). |
| POST | `/api/v1/selftest` | `mode`, `done`, `ok`, `steps`, `errors`, `beat`, `current`, `peek`, `visibility`, `userAgent` | The window posts its self-test result here (python -m app --smoke): {mode, done, ok, steps, errors?, beat?, current?, peek?, visibility?, userAgent?}. |
| POST | `/api/v1/selftest/reads` | `hold` | The self-test's hook, refused unless the app runs its self-test (python -m app --smoke): {hold: bool}. While held, a read of a run's recording waits before its result is shown, so the window can be watched meanwhile. |
| GET | `/api/v1/selftest` |  | The window's last self-test result, or null. |
| POST | `/api/v1/quit` | none | Quit the app: the analyzer is left at rest, the window closes. |
| GET | `/api/v1/quit/ask` |  | Whether quitting now would stop something, and the question the window puts first: {ask: true while a job runs or waits, live mode plays or the tone kept between runs plays, question: its words (null when nothing would stop), asked: the question the window is putting now, {n, question}, or null}. With the window, the red button, Cmd-W and Quit ask first; POST /quit, the signals and the headless app never do. |
| POST | `/api/v1/quit/answer` | `answer` | The person's answer to the question put before quitting (the state's quitAsk): {answer: quit (quit now, as POST /quit: the outputs go silent, a running job is saved as cancelled) / keep (keep running: the question goes away, nothing stops)}. |
| GET | `/api/v1/uninstall` |  | What the window shows before Timbrescope is uninstalled: {installed: whether this is the installed app (a checkout can't be uninstalled), refused: {code, say} while it can't be done now, else null, appStays: why the app itself can't be moved to the Trash, or null, projectsFolder: the name of the projects folder, which is not touched}. |
| POST | `/api/v1/uninstall` | `confirm`, `keepSettings` | Uninstall the installed app: {confirm: Timbrescope, keepSettings?: bool (its settings, its logs and what the window saved stay)}. The app quits, and moves itself and what it saved for itself to the Trash; projects, runs, reports and recordings are not touched. Refused (409) from a checkout (not_installed), and while a measurement or continuous mode runs, the outputs are on or an audio device is held (busy). |
| GET | `/api/v1/help` |  | The window's Guide: {topics: {key: {title, paras}}, guides, explain}. |

## Settings

Change them with `PATCH /api/v1/settings` and a body `{group: {key: value}}`; several at once is fine, and the whole patch is
checked before any of it applies. `kind` says what a change does after a run:

- **run**: needs a new acquisition. The window tints its row amber in the settings column (Next run) until the next run.
- **analysis**: worked out again at once from the run on show's stored recordings. The window tints its row blue (Applied).
- **view**: what is shown or checked (graph, limits). Not marked.
- **label**: describes the project. Not marked.

A value may be sent as its JSON type or as text (`"131072"`, `"-6"`, `"null"`). Levels in dBV at the device are capped at +0.0 dBV; a project that raises its ceiling (`session.ceiling`) lets a level set at the device's output go higher.

### `session`

| Key | Label | Values | Default | Unit | Kind | Matters when |
|---|---|---|---|---|---|---|
| `name` | Project name | text, up to 500 characters | `"Bench session"` |  | label | always |
| `dut` | Test configuration | "none", "device", "jig" | `"none"` |  | label | always |
| `kind` | Test sequence | text, up to 500 characters | `""` |  | label | always |
| `device` | DUT name | text, up to 500 characters | `""` |  | label | always |
| `model` | Model or build | text, up to 500 characters | `""` |  | label | always |
| `serial` | Serial number | text, up to 500 characters | `""` |  | label | always |
| `tubes` | Valve or op-amp types | text, up to 500 characters | `""` |  | label | always |
| `load` | Load impedance | 0 … 1000000 | `0.0` | Ω | label | dut == "device" |
| `loadWatts` | Load power rating | 0 … 10000 | `0.0` | W | label | dut == "device" |
| `loadTol` | Load impedance tolerance | 0 … 50 | `5.0` | % | label | dut == "device" |
| `rated` | DUT rated output | 0 … 10000 | `0.0` |  | label | dut == "device" |
| `ratedUnit` | DUT rated output unit | "W", "V", "mW" | `"W"` |  | label | dut == "device" |
| `ratedLoad` | Rated load impedance | -1 … 1000000 | `0.0` | Ω | label | dut == "device" and ratedUnit != "V" |
| `ceiling` | Generator level limit | 0 … 17.5 | `0.0` | dBV | label | dut != "jig" |
| `rs` | Jig series resistance | 0.1 … 10000000 | `1000.0` | Ω | label | dut == "jig" |
| `operator` | Operator | text, up to 500 characters | `""` |  | label | always |
| `notes` | Notes | text, up to 500 characters | `""` |  | label | always |

### `path`

| Key | Label | Values | Default | Unit | Kind | Matters when |
|---|---|---|---|---|---|---|
| `mode` | Signal path configuration | "Unbalanced", "Balanced", "Mixed" | `"Balanced"` |  | run | always |
| `out` | Generator output configuration | "Unbalanced", "Balanced" | `"Balanced"` |  | run | mode == "Mixed" |
| `in` | Analyzer input configuration | "Unbalanced", "Balanced" | `"Balanced"` |  | run | mode == "Mixed" |
| `chan` | Generator channels | "Left", "Right", "Both" | `"Both"` |  | run | always |
| `pad` | External attenuation | 0 … 60 | `0.0` | dB | run | always |
| `extL` | Probe / preamp gain (L) | -60 … 60 | `0.0` | dB | run | always |
| `extR` | Probe / preamp gain (R) | -60 … 60 | `0.0` | dB | run | always |
| `extMaxV` | Divider voltage rating (RMS) | 0 … 5000 | `0.0` | V | run | always |
| `genUnit` | Generator level unit | "dBV", "dBrG" | `"dBV"` |  | view | always |
| `genRef` | dBrG reference | -120 … 0 | `0.0` | dBV | view | always |

### `analyzer`

| Key | Label | Values | Default | Unit | Kind | Matters when |
|---|---|---|---|---|---|---|
| `rate` | Analyzer sample rate | 48000, 96000, 192000, 384000 | `48000` | Hz | run | always |
| `capture384` | 384 kHz sample rate | "Off", "On" | `"Off"` |  | run | always |
| `demo` | Demo mode | false, true | `false` |  | label | always |
| `demoDevice` | Demo device | "Loopback", "Line stage", "Push-pull amp", "Single-ended amp", "Feedback loop", "Loudspeaker driver" | `"Loopback"` |  | label | always |
| `idle` | Idle output | "Off", "Keep playing" | `"Off"` |  | view | always |
| `settle` | Range settling time | "Measured", 0.1, 0.3, 1.0, 2.0 | `"Measured"` | s | run | always |
| `outRange` | Generator output range | "Auto", -12, -2, 8, 18 | `"Auto"` | dBV | run | always |
| `relock` | Sample-rate settling time | "Measured", 0, 20, 45, 60 | `"Measured"` | s | run | always |
| `reconnect` | Automatic reconnection | "On", "Off" | `"On"` |  | view | always |

### `thd`

| Key | Label | Values | Default | Unit | Kind | Matters when |
|---|---|---|---|---|---|---|
| `wave` | Generator signal | "Sine", "Off: listen only" | `"Sine"` |  | run | always |
| `freq` | Generator frequency | 1 … 96000 | `1000.0` | Hz | run | wave == "Sine" |
| `round` | Round to FFT bin | "On", "Off" | `"On"` |  | run | wave == "Sine" |
| `level` | Generator level | -120 … 0 | `0.0` | dBV | run | wave == "Sine" and drive == "Generator" |
| `drive` | Level control | "Generator", "Output volts", "Output watts" | `"Generator"` |  | run | wave == "Sine" |
| `outV` | DUT output voltage (RMS) | 0.0001 … 100 | `1.0` | V | run | wave == "Sine" and drive == "Output volts" |
| `outW` | DUT output power | 0.00001 … 1000 | `1.0` | W | run | wave == "Sine" and drive == "Output watts" |
| `range` | Analyzer input range (dBV) | "Auto", 0, 6, 12, 18, 24, 30, 36, 42 | `6` | dBV | run | always |
| `fft` | FFT size | 1024, 2048, 4096, 8192, 16384, 32768, 65536, 131072, 262144, 524288, 1048576 | `131072` |  | run | always |
| `avg` | Averages | 1, 2, 4, 8, 16, 32, 64, 100 | `1` |  | run | always |
| `liveHop` | FFT overlap | "Faster", "Every block" | `"Faster"` |  | view | always |
| `liveSettle` | Continuous mode settling time | 0, 0.1, 0.25, 0.5, 1, 2, 5 | `0` | s | view | always |
| `avgType` | Averaging type | "Power", "Synchronous", "Exponential" | `"Power"` |  | analysis | avg > 1 |
| `xtalk` | Crosstalk | "On", "Off" | `"On"` |  | run | always |
| `release` | Analyzer attenuator release measurement | "Off", "Measure" | `"Off"` |  | run | wave == "Sine" |
| `snr` | SNR method | "Spectrum", "Measured" | `"Spectrum"` |  | run | wave == "Sine" |
| `band` | Measurement bandwidth | "20-20k", "22-22k", "10-24k", "20-30k", "20-80k", "Custom" | `"20-20k"` |  | analysis | always |
| `lo` | High-pass | 5 … 96000 | `20.0` | Hz | analysis | band == "Custom" |
| `hi` | Low-pass | 10 … 96000 | `20000.0` | Hz | analysis | band == "Custom" |
| `weight` | Weighting | "None", "A", "C", "468", "ARM", "RIAA", "RIAA inv", "User", "CCIR-RMS" | `"None"` |  | analysis | always |
| `weightUser` | Additional user weighting | "Off", "On" | `"Off"` |  | analysis | always |
| `win` | Window | "Rectangle", "Bartlett", "Hamming", "Hann", "Blackman-Harris", "Flat top", "Kaiser 5", "Kaiser 7", "Kaiser 14", "Equiripple" | `"Hann"` |  | analysis | always |
| `fund` | Fundamental | "Generator", "Strongest peak", "Typed" | `"Generator"` |  | analysis | always |
| `fit` | Resample to FFT bin | "Resample", "Window" | `"Resample"` |  | analysis | wave == "Off: listen only" |
| `fundHz` | Fundamental frequency | 1 … 96000 | `1000.0` | Hz | analysis | fund == "Typed" |
| `harm` | Maximum harmonic order | "H10", "H5", "Band" | `"H10"` |  | analysis | always |
| `hFrom` | Harmonic group minimum order | 2 … 20 | `2` |  | analysis | always |
| `hTo` | Harmonic group maximum order | 2 … 20 | `5` |  | analysis | always |
| `thdUnit` | Distortion unit | "dB", "%" | `"dB"` |  | analysis | always |
| `thdRef` | THD reference | "Fundamental (IEEE)", "Whole signal (IEC, AP)" | `"Fundamental (IEEE)"` |  | analysis | always |
| `notch` | THD+N notch | "\u00b110 Hz (QA40x)", "One octave (AES17-2015)", "AES17-2020, second-order" | `"\u00b110 Hz (QA40x)"` |  | analysis | always |
| `thdCount` | THD harmonic selection | "Clear harmonics", "Every harmonic bin" | `"Clear harmonics"` |  | analysis | always |
| `units` | Level unit | "dBV", "dBu", "V", "dBr", "W" | `"dBV"` |  | analysis | always |
| `dbrRef` | dBr reference | "Left level", "Typed" | `"Left level"` |  | analysis | units == "dBr" |
| `dbrVal` | dBr reference level | -200 … 60 | `0.0` | dBV | analysis | units == "dBr" and dbrRef == "Typed" |
| `extGain` | DUT gain (input-referred) | -100 … 100 | `0.0` | dB | analysis | always |
| `markers` | Harmonic markers | "On", "Off" | `"On"` |  | view | always |
| `peak` | Peak hold | "Off", "On" | `"Off"` |  | view | always |
| `view` | Graph | "Spectrum", "Bands", "Waveform", "Residual", "X\u2013Y", "Transfer", "Envelope", "Spectrogram" | `"Spectrum"` |  | view | always |
| `sgFrame` | Spectrogram FFT size | 256, 512, 1024, 2048, 4096, 8192 | `2048` | points | analysis | always |
| `sgColours` | Spectrogram colour map | "Rainbow", "Violet to yellow" | `"Rainbow"` |  | view | always |
| `sgRange` | Spectrogram range | 60, 90, 120, 150, 180, 200 | `150` | dB | view | always |
| `sgTop` | Spectrogram top of scale | "Peak", "Typed" | `"Peak"` |  | view | always |
| `sgTopLevel` | Spectrogram typed top of scale | -180 … 55 | `0.0` | dBV | view | sgTop == "Typed" |
| `sgAxes` | Spectrogram orientation | "Time across", "Frequency across" | `"Time across"` |  | view | always |
| `fscale` | Frequency scale | "Log", "Linear" | `"Log"` |  | view | always |
| `rta` | Octave resolution | "1", "3", "6", "12" | `"3"` |  | analysis | always |
| `rtaBase` | Octave base | "Base 10", "Base 2" | `"Base 10"` |  | analysis | always |
| `scopeMs` | Time span | "Auto", 1, 2, 5, 10, 20, 50, 100, 200, 500 | `"Auto"` | ms | analysis | always |
| `trig` | Scope trigger | "Tone", "Rising", "Falling", "Free" | `"Tone"` |  | analysis | always |
| `trigV` | Trigger level | -200 … 200 | `0.0` | V | analysis | trig in ("Rising", "Falling") |
| `trigCh` | Trigger source | "L", "R" | `"L"` |  | analysis | trig in ("Rising", "Falling") |
| `panes` | Second graph pane | "None", "Spectrum", "Bands", "Waveform", "X\u2013Y" | `"None"` |  | view | always |

### `fr`

| Key | Label | Values | Default | Unit | Kind | Matters when |
|---|---|---|---|---|---|---|
| `method` | Method | "Chirp", "Stepped", "Noise" | `"Chirp"` |  | run | always |
| `start` | Start frequency | 1 … 96000 | `10.0` | Hz | run | always |
| `stop` | Stop frequency | 10 … 96000 | `23000.0` | Hz | run | always |
| `level` | Generator level | -120 … 0 | `0.0` | dBV | run | drive == "Generator" |
| `emph` | Generator EQ | "None", "RIAA inv" | `"None"` |  | run | method != "Noise" |
| `emphTop` | Inverse RIAA high-frequency limit | "Unlimited", "3.18 \u00b5s pole", "Flat above 20 kHz" | `"Unlimited"` |  | run | method != "Noise" and g.get("emph") == "RIAA inv" |
| `target` | Target curve | "Flat", "RIAA", "RIAA + IEC 7950 \u00b5s" | `"Flat"` |  | analysis | always |
| `drive` | Level control | "Generator", "Output volts", "Output watts" | `"Generator"` |  | run | always |
| `outV` | DUT output voltage (RMS) | 0.0001 … 100 | `1.0` | V | run | drive == "Output volts" |
| `outW` | DUT output power | 0.00001 … 1000 | `1.0` | W | run | drive == "Output watts" |
| `range` | Analyzer input range (dBV) | "Auto", 0, 6, 12, 18, 24, 30, 36, 42 | `6` | dBV | run | always |
| `len` | Sweep length | 65536, 131072, 262144, 524288, 1048576 | `131072` |  | run | method == "Chirp" |
| `fade` | Sweep fade | 0, 1, 5, 10 | `5` | ms | run | method == "Chirp" |
| `sweeps` | Sweep averages | 1, 2, 4, 8, 16 | `1` |  | run | method == "Chirp" |
| `noise` | Noise colour | "Pink", "White" | `"Pink"` |  | run | method == "Noise" |
| `periodic` | Noise type | "Periodic", "Random" | `"Periodic"` |  | run | method == "Noise" |
| `nfft` | FFT size | 4096, 8192, 16384, 32768, 65536 | `16384` |  | run | method == "Noise" |
| `navg` | Averages | 4, 8, 16, 32, 64, 128 | `16` |  | run | method == "Noise" |
| `ppo` | Sweep points | "ISO3", "ISO", "1", "3", "6", "12" | `"ISO3"` |  | run | method == "Stepped" |
| `dwell` | Dwell time | 0.0, 0.1, 0.5, 1.0, 2.0 | `0.0` | s | run | method == "Stepped" |
| `ref` | Reference signal | "Generator", "Right input" | `"Generator"` |  | analysis | always |
| `loop` | Loop gain | "Off", "On" | `"Off"` |  | analysis | always |
| `loopInversion` | Loop inversion | "auto", "included", "excluded" | `"auto"` |  | analysis | loop == "On" |
| `smooth` | Smoothing | "None", "48", "24", "12", "6", "3" | `"24"` |  | analysis | always |
| `cal` | Path calibration | "Off", "On" | `"Off"` |  | analysis | always |
| `corr` | Correction curve | "Off", "On" | `"Off"` |  | analysis | always |
| `corrOn` | Correction channels | "Both inputs", "IN L", "IN R" | `"Both inputs"` |  | analysis | corr == "On" |
| `norm` | Gain normalisation | "1 kHz", "Absolute" | `"1 kHz"` |  | analysis | view == "Gain" |
| `normHz` | Reference frequency | 5 … 96000 | `1000.0` | Hz | analysis | always |
| `marks` | Spot frequencies | text, up to 500 characters | `"20, 100, 1k, 10k, 20k"` |  | analysis | always |
| `bwRef` | Bandwidth reference | "Passband median", "1 kHz" | `"Passband median"` |  | analysis | always |
| `delay` | Analyzer delay | "Removed", "Included" | `"Removed"` |  | analysis | view in ("Phase", "Group delay") |
| `view` | Graph | "Gain", "Phase", "Bode", "Group delay", "Phase delay", "Impulse", "Step", "Harmonics", "Nyquist", "Nichols", "Coherence", "Spectrogram" | `"Gain"` |  | view | always |
| `sgFrame` | Spectrogram FFT size | 256, 512, 1024, 2048, 4096, 8192 | `2048` | points | analysis | method == "Chirp" |
| `sgColours` | Spectrogram colour map | "Rainbow", "Violet to yellow" | `"Rainbow"` |  | view | always |
| `sgRange` | Spectrogram range | 60, 90, 120, 150, 180, 200 | `150` | dB | view | always |
| `sgTop` | Spectrogram top of scale | "Peak", "Typed" | `"Peak"` |  | view | always |
| `sgTopLevel` | Spectrogram typed top of scale | -180 … 55 | `0.0` | dBV | view | sgTop == "Typed" |
| `sgAxes` | Spectrogram orientation | "Time across", "Frequency across" | `"Time across"` |  | view | always |

### `noise`

| Key | Label | Values | Default | Unit | Kind | Matters when |
|---|---|---|---|---|---|---|
| `range` | Analyzer input range (dBV) | "Auto", 0, 6, 12, 18, 24, 30, 36, 42 | `0` | dBV | run | always |
| `fft` | FFT size | 1024, 2048, 4096, 8192, 16384, 32768, 65536, 131072, 262144, 524288, 1048576 | `32768` |  | run | always |
| `avg` | Averages | 1, 2, 4, 8, 16, 32, 64, 100, 200, 500, 1000 | `1` |  | run | always |
| `liveHop` | FFT overlap | "Faster", "Every block" | `"Faster"` |  | view | always |
| `avgType` | Averaging type | "Power", "Exponential", "Cross-correlation" | `"Power"` |  | analysis | avg > 1 |
| `floors` | Analyzer noise floor by range | "On", "Off", "Every range" | `"Off"` |  | run | always |
| `settleTime` | Analyzer input settling measurement | "Off", "Measure" | `"Off"` |  | run | floors == "Every range" |
| `outputs` | Generator noise floor | "Off", "Every range" | `"Off"` |  | run | always |
| `input` | Input termination | "Not stated", "Shorted", "Terminated", "Generator, silent" | `"Not stated"` |  | run | always |
| `inputOhms` | Source impedance | 0.1 … 10000000 | `600.0` | Ω | run | input == "Terminated" |
| `band` | Measurement bandwidth | "20-20k", "22-22k", "10-24k", "20-30k", "20-80k", "Custom" | `"20-20k"` |  | analysis | always |
| `lo` | High-pass | 5 … 96000 | `20.0` | Hz | analysis | band == "Custom" |
| `hi` | Low-pass | 10 … 96000 | `20000.0` | Hz | analysis | band == "Custom" |
| `weight` | Weighting | "None", "A", "C", "468", "ARM", "RIAA", "RIAA inv", "User", "CCIR-RMS" | `"None"` |  | analysis | always |
| `weightUser` | Additional user weighting | "Off", "On" | `"Off"` |  | analysis | always |
| `detector` | Detector | "RMS", "Quasi-peak", "Average" | `"RMS"` |  | analysis | always |
| `qpRead` | Quasi-peak statistic | "Mean", "Highest" | `"Mean"` |  | analysis | detector == "Quasi-peak" |
| `win` | Window | "Rectangle", "Bartlett", "Hamming", "Hann", "Blackman-Harris", "Flat top", "Kaiser 5", "Kaiser 7", "Kaiser 14", "Equiripple" | `"Hann"` |  | analysis | always |
| `mains` | Mains frequency | 50, 60 | `60` | Hz | analysis | always |
| `snrRef` | SNR reference level | -100 … 60 | `0.0` | dBV | analysis | always |
| `grade` | Noise limit metric | "Level", "S/N against the reference" | `"Level"` |  | analysis | always |
| `units` | Level unit | "dBV", "dBu", "V", "W" | `"dBV"` |  | analysis | always |
| `extGain` | DUT gain (input-referred) | -100 … 100 | `0.0` | dB | analysis | always |
| `density` | Spectral density | "Off", "On" | `"Off"` |  | view | always |
| `rtaBase` | Octave base | "Base 10", "Base 2" | `"Base 10"` |  | analysis | always |
| `view` | Graph | "Spectrum", "Bands", "Waveform", "Hum", "Spectrogram", "Envelope" | `"Spectrum"` |  | view | always |
| `fscale` | Frequency scale | "Log", "Linear" | `"Log"` |  | view | always |
| `rta` | Octave resolution | "1", "3", "6", "12" | `"3"` |  | analysis | always |
| `panes` | Second graph pane | "None", "Spectrum", "Bands", "Waveform", "Hum", "Spectrogram" | `"None"` |  | view | always |
| `peak` | Peak hold | "Off", "On" | `"Off"` |  | view | always |
| `sgColours` | Spectrogram colour map | "Rainbow", "Violet to yellow" | `"Rainbow"` |  | view | always |
| `sgRange` | Spectrogram range | 60, 90, 120, 150, 180, 200 | `150` | dB | view | always |
| `sgTop` | Spectrogram top of scale | "Peak", "Typed" | `"Peak"` |  | view | always |
| `sgTopLevel` | Spectrogram typed top of scale | -180 … 55 | `0.0` | dBV | view | sgTop == "Typed" |
| `sgAxes` | Spectrogram orientation | "Time across", "Frequency across" | `"Time across"` |  | view | always |

### `tvf`

| Key | Label | Values | Default | Unit | Kind | Matters when |
|---|---|---|---|---|---|---|
| `source` | Signal source | "The analyzer", "Outside source" | `"The analyzer"` |  | run | always |
| `steadiness` | External source type | "Digital (CD, file)", "Record", "Tape" | `"Digital (CD, file)"` |  | run | source == "Outside source" |
| `listen` | Acquisition timeout | 10 … 1800 | `120.0` | s | run | source == "Outside source" |
| `quiet` | Silence timeout | 1 … 60 | `5.0` | s | run | source == "Outside source" |
| `silence` | Silence threshold | -120 … 40 | `-50.0` | dBV | run | source == "Outside source" |
| `ref` | Reference frequency | 10 … 96000 | `1000.0` | Hz | analysis | source == "Outside source" |
| `fit` | Resample to FFT bin | "Resample", "Window" | `"Resample"` |  | analysis | source == "Outside source" |
| `fileRate` | Test file: sample rate | 44100, 48000, 96000, 192000 | `44100` | Hz | label | always |
| `fileBits` | Test file: word length | 16, 24 | `24` |  | label | always |
| `fileTone` | Test file: tone duration | 1 … 60 | `3.0` | s | label | always |
| `fileGap` | Test file: inter-tone interval | 0 … 10 | `0.5` | s | label | always |
| `fileLevel` | Test file: level | -60 … 0 | `-6.0` | dBFS | label | always |
| `emph` | Generator EQ | "None", "RIAA inv" | `"None"` |  | run | source == "The analyzer" |
| `emphTop` | Inverse RIAA high-frequency limit | "Unlimited", "3.18 \u00b5s pole", "Flat above 20 kHz" | `"Unlimited"` |  | run | g.get("emph") == "RIAA inv" |
| `start` | Start frequency | 1 … 96000 | `20.0` | Hz | run | source == "The analyzer" |
| `stop` | Stop frequency | 10 … 96000 | `20000.0` | Hz | run | source == "The analyzer" |
| `pts` | Sweep points | "ISO3", "ISO", "1", "3", "6", "12", "10", "31", "PPO", "N", "Custom" | `"ISO3"` |  | run | source == "The analyzer" |
| `perOct` | Points per octave | 1 … 96 | `24.0` |  | run | source == "The analyzer" and pts == "PPO" |
| `count` | Sweep points | 2 … 400 | `50.0` |  | run | source == "The analyzer" and pts == "N" |
| `list` | Frequencies | text, up to 500 characters | `"20, 50, 100, 200, 500, 1k, 2k, 5k, 10k, 20k"` |  | run | source == "The analyzer" and pts == "Custom" |
| `nest` | Nested sweep levels | text, up to 500 characters | `""` |  | run | source == "The analyzer" |
| `spacing` | Spacing | "Log", "Linear" | `"Log"` |  | run | source == "The analyzer" |
| `level` | Generator level | -120 … 0 | `0.0` | dBV | run | source == "The analyzer" and drive == "Generator" |
| `drive` | Level control | "Generator", "Output volts", "Output watts" | `"Generator"` |  | run | source == "The analyzer" |
| `outV` | DUT output voltage (RMS) | 0.0001 … 100 | `1.0` | V | run | source == "The analyzer" and drive == "Output volts" |
| `outW` | DUT output power | 0.00001 … 1000 | `1.0` | W | run | source == "The analyzer" and drive == "Output watts" |
| `range` | Analyzer input range (dBV) | "Auto", 0, 6, 12, 18, 24, 30, 36, 42 | `"Auto"` | dBV | run | always |
| `dwell` | Dwell time | 0.0, 0.1, 0.5, 1.0, 2.0 | `0.0` | s | run | source == "The analyzer" |
| `regulate` | Output regulation | "Off", "On" | `"Off"` |  | run | source == "The analyzer" and drive != "Generator" and emph != "RIAA inv" |
| `approach` | Generator level increments | "Normal", "Careful" | `"Normal"` |  | run | source == "The analyzer" and drive != "Generator" |
| `settle` | Settling tolerance | null, 0.1, 0.05, 0.01 | `0.05` | dB | run | source == "The analyzer" |
| `settleFloor` | Settling tolerance floor | -200 … 60 | `-100.0` | dBV | run | g.get("settle") is not None |
| `settleOn` | Settling timeout action | "Keep the last", "Keep the median try" | `"Keep the last"` |  | run | g.get("settle") is not None |
| `fft` | FFT size | 8192, 16384, 32768, 65536, 131072 | `32768` |  | run | always |
| `win` | Window | "Rectangle", "Bartlett", "Hamming", "Hann", "Blackman-Harris", "Flat top", "Kaiser 5", "Kaiser 7", "Kaiser 14", "Equiripple" | `"Hann"` |  | analysis | always |
| `band` | Measurement bandwidth | "20-20k", "22-22k", "10-24k", "20-30k", "20-80k", "Custom" | `"20-20k"` |  | analysis | always |
| `lo` | High-pass | 5 … 96000 | `20.0` | Hz | analysis | band == "Custom" |
| `hi` | Low-pass | 10 … 96000 | `20000.0` | Hz | analysis | band == "Custom" |
| `weight` | Weighting | "None", "A", "C", "468", "ARM", "RIAA", "RIAA inv", "User", "CCIR-RMS" | `"None"` |  | analysis | always |
| `weightUser` | Additional user weighting | "Off", "On" | `"Off"` |  | analysis | always |
| `floor` | Noise-floor trace | "On", "Off" | `"On"` |  | run | source == "The analyzer" |
| `avg` | Averages | 1, 2, 4, 8, 16 | `1` |  | run | always |
| `fftMode` | FFT size mode | "Fixed", "Adaptive" | `"Fixed"` |  | run | source == "The analyzer" |
| `dist` | Distortion unit | "dB", "%" | `"dB"` |  | view | always |
| `show` | Graph | "THD+N", "Level", "Gain", "Phase", "SNR", "Harmonics", "Even and odd", "THD, normalised", "Harmonics, normalised" | `"THD+N"` |  | view | always |

### `tvl`

| Key | Label | Values | Default | Unit | Kind | Matters when |
|---|---|---|---|---|---|---|
| `freq` | Generator frequency | 1 … 96000 | `1000.0` | Hz | run | always |
| `from` | Start generator level | -120 … 0 | `-40.0` | dBV | run | drive == "Generator" and plan != "Custom" |
| `to` | Stop generator level | -120 … 0 | `0.0` | dBV | run | drive == "Generator" and plan != "Custom" |
| `drive` | Level control | "Generator", "Output volts", "Output watts" | `"Generator"` |  | run | always |
| `fromV` | Start DUT output level | 0.0001 … 100 | `0.01` | V | run | drive == "Output volts" and plan != "Custom" |
| `toV` | Stop DUT output level | 0.0001 … 100 | `1.0` | V | run | drive == "Output volts" and plan != "Custom" |
| `fromW` | Start DUT output level | 0.00001 … 1000 | `0.01` | W | run | drive == "Output watts" and plan != "Custom" |
| `toW` | Stop DUT output level | 0.00001 … 1000 | `10.0` | W | run | drive == "Output watts" and plan != "Custom" |
| `step` | Step size | 0.1 … 20 | `2.0` | dB | run | always |
| `plan` | Sweep levels | "Steps", "Custom" | `"Steps"` |  | run | always |
| `list` | Level list | text, up to 500 characters | `"-40, -30, -20, -10, -6, -3, 0"` |  | run | plan == "Custom" |
| `nest` | Nested sweep frequencies | text, up to 500 characters | `""` |  | run | always |
| `stopAt` | THD+N stop threshold | "Off", 1, 3, 10 | `"Off"` | % | run | always |
| `range` | Analyzer input range (dBV) | "Auto", 0, 6, 12, 18, 24, 30, 36, 42 | `"Auto"` | dBV | run | always |
| `dwell` | Dwell time | 0.0, 0.1, 0.5, 1.0, 2.0 | `0.0` | s | run | always |
| `settle` | Settling tolerance | null, 0.1, 0.05, 0.01 | `null` | dB | run | always |
| `settleFloor` | Settling tolerance floor | -200 … 60 | `-100.0` | dBV | run | g.get("settle") is not None |
| `settleOn` | Settling timeout action | "Keep the last", "Keep the median try" | `"Keep the last"` |  | run | g.get("settle") is not None |
| `fft` | FFT size | 8192, 16384, 32768, 65536, 131072 | `32768` |  | run | always |
| `win` | Window | "Rectangle", "Bartlett", "Hamming", "Hann", "Blackman-Harris", "Flat top", "Kaiser 5", "Kaiser 7", "Kaiser 14", "Equiripple" | `"Hann"` |  | analysis | always |
| `band` | Measurement bandwidth | "20-20k", "22-22k", "10-24k", "20-30k", "20-80k", "Custom" | `"20-20k"` |  | analysis | always |
| `lo` | High-pass | 5 … 96000 | `20.0` | Hz | analysis | band == "Custom" |
| `hi` | Low-pass | 10 … 96000 | `20000.0` | Hz | analysis | band == "Custom" |
| `weight` | Weighting | "None", "A", "C", "468", "ARM", "RIAA", "RIAA inv", "User", "CCIR-RMS" | `"None"` |  | analysis | always |
| `weightUser` | Additional user weighting | "Off", "On" | `"Off"` |  | analysis | always |
| `floor` | Noise-floor trace | "On", "Off" | `"On"` |  | run | always |
| `avg` | Averages | 1, 2, 4, 8, 16 | `1` |  | run | always |
| `show` | Graph | "THD+N", "Output level", "Linearity", "Noise", "Noise modulation", "Gain", "Harmonics", "Even and odd" | `"THD+N"` |  | view | always |
| `dist` | Distortion unit | "dB", "%", "dBV" | `"dB"` |  | view | always |
| `xAxis` | X-axis | "As set", "Generator level", "Output level", "Output volts", "Output watts" | `"As set"` |  | view | always |

### `imp`

| Key | Label | Values | Default | Unit | Kind | Matters when |
|---|---|---|---|---|---|---|
| `start` | Start frequency | 1 … 96000 | `10.0` | Hz | run | always |
| `stop` | Stop frequency | 10 … 96000 | `23000.0` | Hz | run | always |
| `level` | Generator level | -120 … 0 | `-6.0` | dBV | run | always |
| `range` | Analyzer input range (dBV) | "Auto", 0, 6, 12, 18, 24, 30, 36, 42 | `"Auto"` | dBV | run | always |
| `len` | Sweep length | 65536, 131072, 262144, 524288, 1048576 | `131072` |  | run | always |
| `smooth` | Smoothing | "None", "48", "24", "12", "6", "3" | `"24"` |  | analysis | always |
| `rin` | Analyzer input impedance | 100000, 200000 | `100000` | Ω | analysis | always |
| `cin` | Shunt capacitance | 0 … 100000 | `0.0` | pF | analysis | always |
| `view` | Graph | "Impedance", "Phase", "R and X" | `"Impedance"` |  | view | always |

### `xtalk`

| Key | Label | Values | Default | Unit | Kind | Matters when |
|---|---|---|---|---|---|---|
| `start` | Start frequency | 1 … 96000 | `20.0` | Hz | run | always |
| `stop` | Stop frequency | 10 … 96000 | `20000.0` | Hz | run | always |
| `method` | Method | "Stepped", "Sweep" | `"Stepped"` |  | run | always |
| `pts` | Sweep points | "ISO3", "ISO", "1", "3", "6" | `"ISO"` |  | run | method == "Stepped" |
| `level` | Generator level | -120 … 0 | `0.0` | dBV | run | drive == "Generator" |
| `drive` | Level control | "Generator", "Output volts", "Output watts" | `"Generator"` |  | run | always |
| `outV` | DUT output voltage (RMS) | 0.0001 … 100 | `1.0` | V | run | drive == "Output volts" |
| `outW` | DUT output power | 0.00001 … 1000 | `1.0` | W | run | drive == "Output watts" |
| `range` | Analyzer input range (dBV) | "Auto", 0, 6, 12, 18, 24, 30, 36, 42 | `"Auto"` | dBV | run | always |
| `dwell` | Dwell time | 0.0, 0.1, 0.5, 1.0, 2.0 | `0.0` | s | run | method == "Stepped" |
| `fft` | FFT size | 8192, 16384, 32768, 65536, 131072 | `32768` |  | run | method == "Stepped" |
| `len` | Sweep length | 65536, 131072, 262144, 524288, 1048576 | `131072` |  | run | method == "Sweep" |

### `zout`

| Key | Label | Values | Default | Unit | Kind | Matters when |
|---|---|---|---|---|---|---|
| `side` | Impedance measured | "Output", "Input" | `"Output"` |  | run | always |
| `rs` | Series resistance (per leg) | 1 … 10000000 | `10000.0` | Ω | run | side == "Input" |
| `load2` | Second load | 0 … 1000000 | `4.0` | Ω | run | always |
| `openOk` | Open-circuit measurement | true, false | `false` |  | run | always |
| `start` | Start frequency | 1 … 96000 | `20.0` | Hz | run | always |
| `stop` | Stop frequency | 10 … 96000 | `20000.0` | Hz | run | always |
| `pts` | Sweep points | "ISO3", "ISO", "1", "3", "6" | `"ISO"` |  | run | always |
| `level` | Generator level | -120 … 0 | `-20.0` | dBV | run | drive == "Generator" |
| `drive` | Level control | "Generator", "Output volts", "Output watts" | `"Generator"` |  | run | always |
| `outV` | DUT output voltage (RMS) | 0.0001 … 100 | `1.0` | V | run | drive == "Output volts" |
| `outW` | DUT output power | 0.00001 … 1000 | `0.5` | W | run | drive == "Output watts" |
| `range` | Analyzer input range (dBV) | "Auto", 0, 6, 12, 18, 24, 30, 36, 42 | `"Auto"` | dBV | run | always |
| `dwell` | Dwell time | 0.0, 0.1, 0.5, 1.0, 2.0 | `0.0` | s | run | always |
| `fft` | FFT size | 8192, 16384, 32768, 65536, 131072 | `16384` |  | run | always |
| `rin` | Analyzer input impedance | 100000, 200000 | `100000` | Ω | analysis | always |
| `cin` | Shunt capacitance | 0 … 100000 | `0.0` | pF | analysis | always |
| `nominal` | Nominal load impedance | 0.1 … 1000000 | `8.0` | Ω | analysis | always |
| `dfForm` | Damping factor method | "Complex |Z|", "Scalar levels (AP)" | `"Complex |Z|"` |  | analysis | always |
| `spk` | Loudspeaker load model | "Off", "Simulated 8 \u03a9", "Simulated 4 \u03a9", "Imported" | `"Off"` |  | analysis | always |
| `show` | Graph | "Impedance", "Damping factor", "Phase", "R and X", "Into a loudspeaker" | `"Impedance"` |  | view | always |

### `wave`

| Key | Label | Values | Default | Unit | Kind | Matters when |
|---|---|---|---|---|---|---|
| `shape` | Waveform | "Square", "Triangle" | `"Square"` |  | run | always |
| `freq` | Generator frequency | 1 … 9600 | `1000.0` | Hz | run | always |
| `drive` | Level control | "Generator", "Output volts" | `"Generator"` |  | run | always |
| `vpp` | Generator level (Vpp) | 0.001 … 2.8284 | `1.0` | Vpp | run | drive == "Generator" |
| `outVpp` | DUT output voltage (Vpp) | 0.001 … 80 | `2.0` | Vpp | run | drive == "Output volts" |
| `range` | Analyzer input range (dBV) | "Auto", 0, 6, 12, 18, 24, 30, 36, 42 | `"Auto"` | dBV | run | always |
| `fft` | FFT size | 16384, 32768, 65536, 131072, 262144 | `65536` |  | run | always |
| `avg` | Averages | 1, 2, 4, 8, 16 | `4` |  | run | always |
| `view` | Graph | "One period", "Rising edge", "Falling edge" | `"One period"` |  | view | always |

### `imd`

| Key | Label | Values | Default | Unit | Kind | Matters when |
|---|---|---|---|---|---|---|
| `std` | IMD type | "SMPTE", "DIN", "CCIF", "DIM30", "DIM100", "Custom", "Multitone", "NPR", "Three-tone" | `"SMPTE"` |  | run | always |
| `f1` | Lower tone frequency | 10 … 96000 | `60.0` | Hz | run | std == "Custom" |
| `f2` | Upper tone frequency | 20 … 96000 | `7000.0` | Hz | run | std == "Custom" |
| `ratio` | Amplitude ratio | 0.1 … 20 | `4.0` | :1 | run | std == "Custom" |
| `kind` | IMD products | "Sidebands", "Difference" | `"Sidebands"` |  | run | std == "Custom" |
| `tf1` | Lower tone frequency | 20 … 96000 | `9000.0` | Hz | run | std == "Three-tone" |
| `tf2` | Middle tone frequency | 10 … 96000 | `10050.0` | Hz | run | std == "Three-tone" |
| `tf3` | Upper tone frequency | 10 … 96000 | `20000.0` | Hz | run | std == "Three-tone" |
| `tl2` | Middle tone level | -40 … 20 | `0.0` | dB | run | std == "Three-tone" |
| `tl3` | Upper tone level | -40 … 20 | `0.0` | dB | run | std == "Three-tone" |
| `lowTone` | SMPTE low tone | "As the standard", "Off the mains" | `"As the standard"` |  | run | std == "SMPTE" |
| `maxOrder` | Maximum IMD order | "Standard", "RP 120 (to 400 Hz)", "4 pairs (orders 2\u20135)", 2, 3, 5, 7, 9 | `"Standard"` |  | analysis | std in ("SMPTE", "DIN", "CCIF", "Custom", "Three-tone") |
| `sum` | IMD summation method | "Voltages", "Powers", "AM only (RP120)" | `"Voltages"` |  | analysis | std in ("SMPTE", "DIN", "CCIF", "Custom") |
| `ccifRef` | IMD reference | "Both, RMS", "Both tones", "One tone" | `"Both, RMS"` |  | analysis | std in ("CCIF", "Three-tone") or (std == "Custom" and kind == "Difference") |
| `mtHum` | Multitone hum inclusion | "Included", "Left out" | `"Included"` |  | analysis | std == "Multitone" |
| `mtDensity` | Tones per octave | 3, 6, 12 | `3` |  | run | std == "Multitone" and mtSpacing != "Number of tones" |
| `mtSpacing` | Multitone spacing | "Tones per octave", "Number of tones" | `"Tones per octave"` |  | run | std == "Multitone" |
| `mtCount` | Number of tones | 2 … 20000 | `31.0` |  | run | std == "Multitone" and mtSpacing == "Number of tones" |
| `mtExtra` | Multitone crosstalk and SNR | "On", "Off" | `"On"` |  | run | std == "Multitone" and mode == "Single" |
| `mode` | Measurement mode | "Single", "Sweep", "Frequency" | `"Single"` |  | run | always |
| `fStart` | Start frequency | 20 … 96000 | `1000.0` | Hz | run | mode == "Frequency" |
| `fStop` | Stop frequency | 40 … 96000 | `20000.0` | Hz | run | mode == "Frequency" |
| `fPts` | Sweep points | "ISO3", "ISO", "1", "3", "6" | `"ISO3"` |  | run | mode == "Frequency" |
| `drive` | Level control | "Generator", "Output volts", "Output watts" | `"Generator"` |  | run | always |
| `level` | Generator level (equivalent sine) | -120 … 0 | `-6.0` | dBV | run | mode != "Sweep" and drive == "Generator" |
| `outV` | DUT output voltage (equivalent sine) | 0.0001 … 100 | `1.0` | V | run | mode != "Sweep" and drive == "Output volts" |
| `outW` | DUT output power (equivalent sine) | 0.00001 … 1000 | `1.0` | W | run | mode != "Sweep" and drive == "Output watts" |
| `from` | Start generator level | -120 … 0 | `-40.0` | dBV | run | mode == "Sweep" and drive == "Generator" |
| `to` | Stop generator level | -120 … 0 | `0.0` | dBV | run | mode == "Sweep" and drive == "Generator" |
| `fromV` | Start DUT output level | 0.0001 … 100 | `0.01` | V | run | mode == "Sweep" and drive == "Output volts" |
| `toV` | Stop DUT output level | 0.0001 … 100 | `1.0` | V | run | mode == "Sweep" and drive == "Output volts" |
| `fromW` | Start DUT output level | 0.00001 … 1000 | `0.01` | W | run | mode == "Sweep" and drive == "Output watts" |
| `toW` | Stop DUT output level | 0.00001 … 1000 | `10.0` | W | run | mode == "Sweep" and drive == "Output watts" |
| `step` | Step size | 0.1 … 20 | `2.0` | dB | run | mode == "Sweep" |
| `stopAt` | IMD stop threshold | "Off", 1, 3, 10 | `"Off"` | % | run | mode == "Sweep" |
| `floor` | Noise-floor trace | "On", "Off" | `"On"` |  | run | mode == "Sweep" |
| `range` | Analyzer input range (dBV) | "Auto", 0, 6, 12, 18, 24, 30, 36, 42 | `"Auto"` | dBV | run | always |
| `fft` | FFT size | 32768, 65536, 131072, 262144 | `65536` |  | run | always |
| `dist` | Distortion unit | "dB", "%" | `"dB"` |  | view | mode != "Single" |
| `view` | Graph | "Spectrum", "Distortion against frequency" | `"Spectrum"` |  | view | std == "Multitone" and mode == "Single" |
| `mtRef` | Multitone TD+N reference | "All the tones", "Each tone" | `"All the tones"` |  | view | std == "Multitone" and mode == "Single" |

### `maxout`

| Key | Label | Values | Default | Unit | Kind | Matters when |
|---|---|---|---|---|---|---|
| `mode` | Measurement mode | "One frequency", "Across frequency", "Burst" | `"One frequency"` |  | run | always |
| `freq` | Generator frequency | 10 … 96000 | `1000.0` | Hz | run | mode != "Across frequency" |
| `start` | Start frequency | 1 … 96000 | `20.0` | Hz | run | mode == "Across frequency" |
| `stop` | Stop frequency | 10 … 96000 | `20000.0` | Hz | run | mode == "Across frequency" |
| `pts` | Sweep points | "ISO3", "ISO", "1", "3", "6" | `"ISO"` |  | run | mode == "Across frequency" |
| `metric` | Target metric | "THD+N", "THD" | `"THD+N"` |  | run | always |
| `target` | Target distortion | 0.1, 0.3, 0.5, 1, 2, 3, 5, 10 | `1` | % | run | always |
| `startLevel` | Start generator level | -80 … 0 | `-30.0` | dBV | run | always |
| `top` | Stop generator level | -80 … 17.5 | `0.0` | dBV | run | always |
| `range` | Analyzer input range (dBV) | "Auto", 0, 6, 12, 18, 24, 30, 36, 42 | `"Auto"` | dBV | run | always |
| `fft` | FFT size | 8192, 16384, 32768, 65536, 131072 | `16384` |  | run | always |
| `win` | Window | "Rectangle", "Bartlett", "Hamming", "Hann", "Blackman-Harris", "Flat top", "Kaiser 5", "Kaiser 7", "Kaiser 14", "Equiripple" | `"Hann"` |  | analysis | always |
| `band` | Measurement bandwidth | "20-20k", "22-22k", "10-24k", "20-30k", "20-80k", "Custom" | `"20-20k"` |  | analysis | always |
| `lo` | High-pass | 5 … 96000 | `20.0` | Hz | analysis | band == "Custom" |
| `hi` | Low-pass | 10 … 96000 | `20000.0` | Hz | analysis | band == "Custom" |
| `weight` | Weighting | "None", "A", "C", "468", "ARM", "RIAA", "RIAA inv", "User", "CCIR-RMS" | `"None"` |  | analysis | always |
| `weightUser` | Additional user weighting | "Off", "On" | `"Off"` |  | analysis | always |
| `hold` | Dwell time | 0, 1, 2, 5, 10, 30, 60 | `0` | s | run | always |
| `confirm` | Confirmation measurement | "Off", "On" | `"Off"` |  | run | always |
| `view` | Graph | "Search", "Burst waveform" | `"Search"` |  | view | always |

### `cmrr`

| Key | Label | Values | Default | Unit | Kind | Matters when |
|---|---|---|---|---|---|---|
| `start` | Start frequency | 1 … 96000 | `20.0` | Hz | run | always |
| `stop` | Stop frequency | 10 … 96000 | `20000.0` | Hz | run | always |
| `pts` | Sweep points | "ISO3", "ISO", "1", "3", "6" | `"ISO"` |  | run | always |
| `level` | Generator level | -120 … 0 | `-10.0` | dBV | run | always |
| `range` | Analyzer input range (dBV) | "Auto", 0, 6, 12, 18, 24, 30, 36, 42 | `"Auto"` | dBV | run | always |
| `dwell` | Dwell time | 0.0, 0.1, 0.5, 1.0, 2.0 | `0.0` | s | run | always |
| `fft` | FFT size | 8192, 16384, 32768, 65536, 131072 | `32768` |  | run | always |
| `method` | Method | "Balanced source", "IEC 60268-3, 10 \u03a9 imbalance" | `"Balanced source"` |  | run | always |

### `wf`

| Key | Label | Values | Default | Unit | Kind | Matters when |
|---|---|---|---|---|---|---|
| `source` | Signal source | "Outside source", "The analyzer" | `"Outside source"` |  | run | always |
| `carrier` | Carrier frequency | 3150, 3000 | `3150` | Hz | run | always |
| `duration` | Acquisition length | 7 … 120 | `30.0` | s | run | always |
| `level` | Generator level | -60 … 0 | `-10.0` | dBV | run | source == "The analyzer" |
| `rate` | Test flutter rate | 0.5, 1.0, 2.0, 4.0, 10.0, 20.0 | `4.0` | Hz | run | source == "The analyzer" |
| `depth` | Test flutter depth (peak) | 0 … 5 | `0.0` | % | run | source == "The analyzer" |
| `range` | Analyzer input range (dBV) | "Auto", 0, 6, 12, 18, 24, 30, 36, 42 | `"Auto"` | dBV | run | always |
| `standard` | Weighting standard | "IEC/DIN", "NAB", "JIS", "Unweighted" | `"IEC/DIN"` |  | analysis | always |
| `peak` | Peak detector | "2\u03c3 (95th percentile)", "2 \u00d7 standard deviation", "Highest peak", "Quasi-peak meter (IEC 60386 Method 2)" | `"2\u03c3 (95th percentile)"` |  | analysis | always |
| `split` | Wow and flutter split | "Flutter to 200 Hz (IEC, AMH)", "Flutter to 100 Hz (AES6)" | `"Flutter to 200 Hz (IEC, AMH)"` |  | analysis | always |
| `view` | Graph | "Deviation", "Spectrum" | `"Deviation"` |  | view | always |

### `pop`

| Key | Label | Values | Default | Unit | Kind | Matters when |
|---|---|---|---|---|---|---|
| `duration` | Acquisition length | 2 … 120 | `10.0` | s | run | always |
| `range` | Analyzer input range (dBV) | 0, 6, 12, 18, 24, 30, 36, 42 | `42` | dBV | run | always |
| `view` | Graph | "The pop", "Whole recording" | `"The pop"` |  | view | always |

### `trend`

| Key | Label | Values | Default | Unit | Kind | Matters when |
|---|---|---|---|---|---|---|
| `signal` | Generator signal | "Tone", "Listen" | `"Tone"` |  | run | always |
| `freq` | Generator frequency | 10 … 96000 | `1000.0` | Hz | run | signal == "Tone" |
| `level` | Generator level | -120 … 0 | `-10.0` | dBV | run | signal == "Tone" |
| `by` | Trigger mode | "Time", "By hand" | `"Time"` |  | run | always |
| `what` | Sweep variable | text, up to 500 characters | `""` |  | run | by == "By hand" |
| `duration` | Measurement duration | 2 … 86400 | `60.0` | s | run | by == "Time" |
| `every` | Logging interval | 0, 1, 2, 5, 10, 30, 60 | `0` | s | run | by == "Time" |
| `range` | Analyzer input range (dBV) | "Auto", 0, 6, 12, 18, 24, 30, 36, 42 | `"Auto"` | dBV | run | always |
| `fft` | FFT size | 8192, 16384, 32768, 65536, 131072 | `32768` |  | run | always |
| `win` | Window | "Rectangle", "Bartlett", "Hamming", "Hann", "Blackman-Harris", "Flat top", "Kaiser 5", "Kaiser 7", "Kaiser 14", "Equiripple" | `"Hann"` |  | run | always |
| `band` | Measurement bandwidth | "20-20k", "22-22k", "10-24k", "20-30k", "20-80k", "Custom" | `"20-20k"` |  | run | always |
| `lo` | High-pass | 5 … 96000 | `20.0` | Hz | run | band == "Custom" |
| `hi` | Low-pass | 10 … 96000 | `20000.0` | Hz | run | band == "Custom" |
| `weight` | Weighting | "None", "A", "C", "468", "ARM", "RIAA", "RIAA inv", "User", "CCIR-RMS" | `"None"` |  | run | always |
| `weightUser` | Additional user weighting | "Off", "On" | `"Off"` |  | run | always |
| `show` | Graph | "Level", "THD+N", "THD", "Frequency", "DC", "Balance" | `"Level"` |  | view | always |

### `limits`

| Key | Label | Values | Default | Unit | Kind | Matters when |
|---|---|---|---|---|---|---|
| `on` | Limit check | true, false | `false` |  | view | always |
| `thd` | THD+N limit | -200 … 0 | `-100.0` | dB | view | always |
| `fr` | Response tolerance (±) | 0.001 … 20 | `0.1` | dB | view | always |
| `noise` | Noise limit | -200 … 200 | `-110.0` | dBV | view | always |
| `tvf` | Frequency sweep THD+N limit | -200 … 0 | `-100.0` | dB | view | always |
| `tvl` | Level sweep THD+N limit | -200 … 0 | `-85.0` | dB | view | always |
| `wave` | Overshoot limit | 0 … 100 | `10.0` | % | view | always |
| `imd` | IMD limit | -200 … 0 | `-50.0` | dB | view | always |
| `xtalk` | Crosstalk limit | -200 … 0 | `-60.0` | dB | view | always |
| `pop` | Transient peak limit | 0.0001 … 200 | `1.0` | V | view | always |
| `wf` | Wow & flutter limit | 0.0001 … 10 | `0.1` | % | view | always |

### `gen`

| Key | Label | Values | Default | Unit | Kind | Matters when |
|---|---|---|---|---|---|---|
| `signal` | Waveform | "Sine", "Square", "Triangle", "Sawtooth", "Two tones", "White noise", "Pink noise", "Burst", "AM", "FM", "File" | `"Sine"` |  | run | always |
| `freq` | Generator frequency | 1 … 96000 | `1000.0` | Hz | run | signal not in ("White noise", "Pink noise", "File") |
| `level` | Generator level (equivalent sine) | -120 … 0 | `-10.0` | dBV | run | always |
| `f2` | Second tone frequency | 1 … 96000 | `7000.0` | Hz | run | signal in ('Two tones',) |
| `ratio` | Amplitude ratio | 0.01 … 100 | `1.0` | :1 | run | signal in ('Two tones',) |
| `on` | Burst length | 1 … 100000 | `10.0` |  | run | signal in ('Burst',) |
| `period` | Burst period | 2 … 1000000 | `1000.0` | cycles | run | signal in ('Burst',) |
| `down` | Interburst attenuation | "Silent", 10, 20, 35, 40 | `"Silent"` | dB | run | signal in ('Burst',) |
| `timing` | Attack and release timing criterion | "Within 1 dB", "ANSI S3.22", "Time constant" | `"Within 1 dB"` |  | analysis | signal == "Burst" and down != "Silent" |
| `modHz` | Modulation frequency | 0.1 … 20000 | `100.0` | Hz | run | signal in ('AM', 'FM') |
| `depth` | Amplitude modulation (AM) depth | 0 … 100 | `50.0` | % | run | signal in ('AM',) |
| `deviation` | Frequency modulation (FM) deviation | 0 … 20000 | `100.0` | Hz | run | signal in ('FM',) |
| `file` | File | text, up to 500 characters | `""` |  | run | signal in ('File',) |
| `phaseR` | Interchannel phase | 0 … 360 | `0.0` | ° | run | always |
| `polR` | Right channel | "Normal", "Inverted" | `"Normal"` |  | run | always |
| `noiseTop` | Generator noise bandwidth | "20 kHz", "The band's top", "0.45 \u00d7 the rate" | `"20 kHz"` |  | run | signal in ('White noise', 'Pink noise') |
| `duration` | Generator duration | 1 … 3600 | `5.0` | s | run | always |
| `range` | Analyzer input range (dBV) | "Auto", 0, 6, 12, 18, 24, 30, 36, 42 | `"Auto"` | dBV | run | always |
| `fft` | FFT size | 1024, 2048, 4096, 8192, 16384, 32768, 65536, 131072, 262144, 524288, 1048576 | `131072` |  | run | always |
| `avg` | Averages | 1, 2, 4, 8, 16, 32, 64, 100 | `1` |  | run | always |
| `avgType` | Averaging type | "Power", "Synchronous", "Exponential" | `"Power"` |  | analysis | avg > 1 |
| `band` | Measurement bandwidth | "20-20k", "22-22k", "10-24k", "20-30k", "20-80k", "Custom" | `"20-20k"` |  | analysis | always |
| `lo` | High-pass | 5 … 96000 | `20.0` | Hz | analysis | band == "Custom" |
| `hi` | Low-pass | 10 … 96000 | `20000.0` | Hz | analysis | band == "Custom" |
| `weight` | Weighting | "None", "A", "C", "468", "ARM", "RIAA", "RIAA inv", "User", "CCIR-RMS" | `"None"` |  | analysis | always |
| `weightUser` | Additional user weighting | "Off", "On" | `"Off"` |  | analysis | always |
| `win` | Window | "Rectangle", "Bartlett", "Hamming", "Hann", "Blackman-Harris", "Flat top", "Kaiser 5", "Kaiser 7", "Kaiser 14", "Equiripple" | `"Hann"` |  | analysis | always |
| `fund` | Fundamental | "Generator", "Strongest peak", "Typed" | `"Strongest peak"` |  | analysis | always |
| `fundHz` | Fundamental frequency | 1 … 96000 | `1000.0` | Hz | analysis | fund == "Typed" |
| `harm` | Maximum harmonic order | "H10", "H5", "Band" | `"H10"` |  | analysis | always |
| `hFrom` | Harmonic group minimum order | 2 … 20 | `2` |  | analysis | always |
| `hTo` | Harmonic group maximum order | 2 … 20 | `5` |  | analysis | always |
| `thdUnit` | Distortion unit | "dB", "%" | `"dB"` |  | analysis | always |
| `units` | Level unit | "dBV", "dBu", "V", "dBr", "W" | `"dBV"` |  | analysis | always |
| `dbrRef` | dBr reference | "Left level", "Typed" | `"Left level"` |  | analysis | units == "dBr" |
| `dbrVal` | dBr reference level | -200 … 60 | `0.0` | dBV | analysis | units == "dBr" and dbrRef == "Typed" |
| `extGain` | DUT gain (input-referred) | -100 … 100 | `0.0` | dB | analysis | always |
| `markers` | Harmonic markers | "On", "Off" | `"On"` |  | view | always |
| `peak` | Peak hold | "Off", "On" | `"Off"` |  | view | always |
| `view` | Graph | "Spectrum", "Bands", "Waveform", "Residual", "X\u2013Y", "Transfer", "Envelope", "Spectrogram", "Recovery" | `"Spectrum"` |  | view | always |
| `fscale` | Frequency scale | "Log", "Linear" | `"Log"` |  | view | always |
| `rta` | Octave resolution | "1", "3", "6", "12" | `"3"` |  | analysis | always |
| `rtaBase` | Octave base | "Base 10", "Base 2" | `"Base 10"` |  | analysis | always |
| `scopeMs` | Time span | "Auto", 1, 2, 5, 10, 20, 50, 100, 200, 500 | `"Auto"` | ms | analysis | always |
| `trig` | Scope trigger | "Tone", "Rising", "Falling", "Free" | `"Tone"` |  | analysis | always |
| `trigV` | Trigger level | -200 … 200 | `0.0` | V | analysis | trig in ("Rising", "Falling") |
| `trigCh` | Trigger source | "L", "R" | `"L"` |  | analysis | trig in ("Rising", "Falling") |
| `panes` | Second graph pane | "None", "Spectrum", "Bands", "Waveform", "X\u2013Y" | `"None"` |  | view | always |
| `sgFrame` | Spectrogram FFT size | 256, 512, 1024, 2048, 4096, 8192 | `2048` | points | analysis | always |
| `sgColours` | Spectrogram colour map | "Rainbow", "Violet to yellow" | `"Rainbow"` |  | view | always |
| `sgRange` | Spectrogram range | 60, 90, 120, 150, 180, 200 | `150` | dB | view | always |
| `sgTop` | Spectrogram top of scale | "Peak", "Typed" | `"Peak"` |  | view | always |
| `sgTopLevel` | Spectrogram typed top of scale | -180 … 55 | `0.0` | dBV | view | sgTop == "Typed" |
| `sgAxes` | Spectrogram orientation | "Time across", "Frequency across" | `"Time across"` |  | view | always |

### `dac`

| Key | Label | Values | Default | Unit | Kind | Matters when |
|---|---|---|---|---|---|---|
| `source` | Signal source | "Analyzer outputs", "Audio device", "Test files" | `"Analyzer outputs"` |  | run | always |
| `device` | Playback device | text, up to 500 characters | `""` |  | run | source == "Audio device" or (source == "Test files" and player == "This computer") |
| `player` | Playback mode | "This computer", "I play them" | `"This computer"` |  | run | source == "Test files" |
| `conversion` | Player conversion | "None", "Resampled or converted" | `"None"` |  | run | source == "Test files" and player == "I play them" |
| `format` | Format | "PCM", "DSD" | `"PCM"` |  | run | source in ("Audio device", "Test files") |
| `rate` | PCM sample rate | 44100, 48000, 88200, 96000, 176400, 192000, 352800, 384000, 705600, 768000 | `48000` | Hz | run | format == "PCM" |
| `bits` | Word length | 16, 24 | `24` | bits | run | format == "PCM" |
| `inputBits` | DUT input word length (0: not entered) | 0 … 32 | `0` | bits | run | format == "PCM" |
| `dsdRate` | DSD rate | 2822400, 3072000, 5644800, 6144000, 11289600, 12288000 | `2822400` | Hz | run | format == "DSD" |
| `transport` | DSD transport | "DoP" | `"DoP"` |  | run | format == "DSD" |
| `dsdFile` | DSD file format | "DSF", "DSDIFF" | `"DSF"` |  | run | format == "DSD" |
| `dither` | Dither | "Triangular", "Off" | `"Triangular"` |  | run | format == "PCM" |
| `zero` | Digital zero | "Dither alone (AES17)", "All-zero codes", "Both" | `"Both"` |  | run | format == "PCM" |
| `profile` | DSD modulator | "Quiet", "High level" | `"Quiet"` |  | run | format == "DSD" |
| `modDither` | Modulator dither | "As profiled", "Off" | `"As profiled"` |  | run | format == "DSD" |
| `seed` | Random seed | 0 … 2147483647 | `1` |  | run | always |
| `level` | Generator level | -140 … 0 | `-1.0` | dBFS | run | always |
| `threeTones` | Three-tone frequencies | "9, 10.05 and 20 kHz", "8.6, 9.725 and 19.313 kHz" | `"9, 10.05 and 20 kHz"` |  | run | format == "PCM" |
| `bandEdge` | Upper band-edge frequency | 10000 … 96000 | `20000.0` | Hz | analysis | always |
| `capture` | Analyzer sample rate | 192000, 384000 | `192000` | Hz | run | always |
| `acquisitionS` | Acquisition length | 0.25 … 60 | `1.4` | s | run | always |
| `settleS` | Settling time | 0 … 30 | `2.0` | s | run | source == "Audio device" or (source == "Test files" and format == "PCM" and player == "This computer") |
| `checks` | Signal path checks | "All", "Rate, level and continuity" | `"All"` |  | run | always |
| `fullScaleV` | Rated full-scale output (0: not entered) | 0 … 100 | `0.0` | V | label | always |
| `output` | DUT output configuration | "Unbalanced", "Balanced" | `"Unbalanced"` |  | label | always |
| `control` | DUT volume control | "No volume control", "Fixed (line) mode", "At maximum" | `"No volume control"` |  | label | always |
| `emphasis` | DUT de-emphasis | "Not stated", "No emphasis control", "Off, as the maker recommends", "On, as the maker recommends", "Off (supplementary)", "On (supplementary)" | `"Not stated"` |  | label | always |
| `shows` | DUT filter, mode and firmware | text, up to 500 characters | `""` |  | label | always |
| `shownFilter` | DUT filter | text, up to 500 characters | `""` |  | label | always |
| `shownMode` | DUT mode | text, up to 500 characters | `""` |  | label | always |
| `shownFirmware` | DUT firmware | text, up to 500 characters | `""` |  | label | always |
| `shownRate` | DUT sample rate | text, up to 500 characters | `""` |  | label | always |
| `shownFormat` | DUT audio format | "Not asked", "PCM", "DSD" | `"Not asked"` |  | label | always |
| `volume` | DUT volume setting | text, up to 500 characters | `""` |  | label | always |
| `supply` | DUT power supply | text, up to 500 characters | `""` |  | label | always |
| `mainsV` | Mains voltage (0: not entered) | 0 … 300 | `0.0` | V | label | always |
| `computer` | Computer earthing | "Earthed", "Mains, no earth pin", "On battery", "Not stated" | `"Not stated"` |  | label | always |
| `warmupMin` | Warm-up time (0: not entered) | 0 … 240 | `0.0` | min | label | always |
| `temperatureC` | Room temperature (0: not entered) | 0 … 60 | `0.0` | °C | label | always |
| `notchQ` | Notch Q | 1.2, 1.41, 3.0 | `3.0` |  | analysis | always |
| `gateExcessNs` | Clock wander limit | 1 … 100000 | `100.0` | ns | analysis | always |
| `gateMarginDb` | Clock error margin | 0 … 40 | `10.0` | dB | analysis | always |
| `formats` | Sequence formats | text, up to 500 characters | `""` |  | run | always |
| `view` | Graph | "Checks", "Levels", "Compression", "Spectrum", "Clock" | `"Checks"` |  | view | always |

### `nmod`

| Key | Label | Values | Default | Unit | Kind | Matters when |
|---|---|---|---|---|---|---|
| `what` | Test | "Signal modulation (6.4.4)", "Low-level noise modulation (6.4.5)", "Both" | `"Both"` |  | run | always |
| `view` | Graph | "Signal modulation", "Noise modulation" | `"Signal modulation"` |  | view | always |

### `oob`

| Key | Label | Values | Default | Unit | Kind | Matters when |
|---|---|---|---|---|---|---|
| `what` | Test | "Out-of-band noise", "Images", "Filter response", "One high tone", "Peaks and headroom", "Impulse and step", "Compression against frequency", "All" | `"Out-of-band noise"` |  | run | always |
| `view` | Graph | "Spectrum", "Images", "Filter", "Impulse", "Peaks" | `"Spectrum"` |  | view | always |

### `lowlevel`

| Key | Label | Values | Default | Unit | Kind | Matters when |
|---|---|---|---|---|---|---|
| `what` | Test | "Low-level tone", "Staircase", "Tone on an offset", "Idle tones", "Truncation", "All" | `"Low-level tone"` |  | run | always |
| `offsetPlan` | DC offset mode | "1/2, 1/4 and 1/8 of full scale", "One offset" | `"1/2, 1/4 and 1/8 of full scale"` |  | run | what in ("Tone on an offset", "All") |
| `offset` | DC offset | -1 … 1 | `0.5` | of full scale | run | what in ("Tone on an offset", "All") and offsetPlan == "One offset" |
| `toneAt` | Low-level tone frequency | "1 kHz", "Near 1 kHz, clear of mains and USB lines" | `"1 kHz"` |  | run | what in ("Low-level tone", "All") |
| `view` | Graph | "Waveform", "Staircase", "Offsets", "Autocorrelation", "Spectrum" | `"Waveform"` |  | view | always |

### `jtest`

| Key | Label | Values | Default | Unit | Kind | Matters when |
|---|---|---|---|---|---|---|
| `bits` | Word length | 24, 16 | `24` | bits | run | always |
| `view` | Graph | "Spectrum", "Sidebands", "Skirt" | `"Spectrum"` |  | view | always |

### `impulse`

| Key | Label | Values | Default | Unit | Kind | Matters when |
|---|---|---|---|---|---|---|
| `window` | Time window | 0.001 … 15 | `1.0` | s | run | always |
| `levels` | Ringing levels | text, up to 500 characters | `"-40, -60, -80, -100"` |  | analysis | always |
| `sweeps` | Sweep averages | 1, 2, 4, 8, 16 | `1` |  | run | always |
| `direction` | Sweep direction | "Up", "Down" | `"Up"` |  | run | always |
| `start` | Start frequency | 5 … 200 | `20.0` | Hz | run | always |
| `level` | DAC peak level | -60 … -1 | `-20.0` | dBFS | run | always |
| `length` | Sweep length | 0 … 120 | `0.0` | s | run | always |
| `view` | Graph | "Envelope", "Envelope, linear time", "Impulse", "Step" | `"Envelope"` |  | view | always |

## Errors

Every refusal is JSON, `{"error": {"code", "message", ...}}`, with the status below. The message is written to be shown
to a person and says what to do; the code is for a script. Gathered from the code: each code with its status and the
first message that goes with it, or the usual one where the first is a rarer case (… stands for what is filled in when it is said).

| Code | Status | For example |
|---|---|---|
| `above_ceiling` | 400 | Above the … dBV ceiling at the device. |
| `above_output` | 400 | Through the … dB attenuator after the outputs the analyzer can give the device |
| `all_steps_off` | 409 | Every step of … is turned off: tick a step to run. |
| `ambiguous_series` | 409 | … names … series in this project (its job id was used again |
| `analysis_failed` | 500 | Couldn't analyse …: … |
| `answer_needed` | 400 | Job …'s prompt needs a choice, and a plain Continue isn't taken as |
| `bad_analysis` | 400 | analysis is "now" (as the window shows the run) or "measured" (as it was made). |
| `bad_annotations` | 400 | annotations is a list of at most 40 …. |
| `bad_archive` | 400 | Couldn't read runs from …: … |
| `bad_calibration` | 400 | Run … holds too little to calibrate from. |
| `bad_command` | 400 | command is one of: |
| `bad_curve` | 400 | points is a list of [Hz, dB]. |
| `bad_file` | 400 | Couldn't read a sequence from …: …. |
| `bad_format` | 400 | format is pdf, csv or both |
| `bad_host` | 403 | This server answers only http://127.0.0.1 and http://localhost. |
| `bad_json` | 400 | The request body isn't taken: …. |
| `bad_level` | 400 | every names a level the sequence offers: …. |
| `bad_limit` | 400 | A limit curve belongs to the frequency response (fr) or the frequency sweep (tvf). |
| `bad_location` | 400 | Couldn't make the project there: … |
| `bad_margin` | 400 | marginDb is a number of dB. |
| `bad_measurement` | 400, 404 | No measurement …: |
| `bad_origin` | 403 | Cross-origin API calls are refused. |
| `bad_page` | 400 | page is |
| `bad_part` | 400 | what is 'pad' (the attenuator after the outputs) or 'divider' (the gain before the inputs). |
| `bad_parts` | 400 | …. |
| `bad_path` | 400 | Couldn't put … in place: …. What was there before couldn't all be |
| `bad_plan` | 400 | …: … |
| `bad_query` | 400 | … must be a whole number. |
| `bad_range` | 400 | fmin and fmax in Hz, fmin below fmax. |
| `bad_recipe` | 400 | …: … |
| `bad_request` | 400 | demo is true (the simulated analyzer) or false (the real one). |
| `bad_scale` | 400 | scale is one of …, not …. |
| `bad_scope` | 400 | scope is shown, latest or all (one sequence run: recipeRun; a series: series) |
| `bad_section` | 400 | sections are … |
| `bad_signal` | 400 | The test files couldn't be made: … |
| `bad_stimulus` | 400 | Run … has no level … |
| `bad_stretch` | 400 | from and to are milliseconds into the block: ?from=10&to=30 |
| `bad_theme` | 400 | theme is light, dark or bw. |
| `bad_view` | 400 | … has no view …: one of … |
| `bad_views` | 400 | views is "shown", "all", a list of views, or …. |
| `builtin_recipe` | 409 | A built-in sequence can't be changed: copy it, and change the copy. |
| `busy` | 409 | A measurement is running (job …): wait for it or cancel it before you …. |
| `cannot_undo` | 409 | That change can't be … as things stand: …. … |
| `capture_only` | 409 | 384 kHz is capture only: … plays a signal, so it can't run at this |
| `capture_setting` | 400 | … (…) says what was captured: a saved capture can't be changed after the fact, so analysing it again can't give it a new value. Make a new run with the setting you want. |
| `confirm_name` | 400 | To delete the project and everything in it, send its name as |
| `confirm_needed` | 400 | A characterisation starts only on its own sheet's confirmation: |
| `dac_device_busy` | 409 | Another session has this device open, or sole use of it is held by another program. |
| `dac_device_gone` | 409 | No device with the identifier … is attached. |
| `dac_file_not_heard` | 409 | File …, …, was not heard: … |
| `dac_file_too_long` | 409 | The sweeps, marks and silences of the test file last …, but one recording at … holds …. Choose fewer sweep averages, a shorter time window or a shorter sweep. |
| `dac_format_not_offered` | 400 | … does not accept DSD over DoP: choose PCM, or a device that offers DSD. |
| `dac_hookup_not_confirmed` | 409 | Confirm the DAC hookup before anything plays to the DAC: |
| `dac_live_not_offered` | 409 | Continuous mode isn't offered for a DAC fed from a digital source. |
| `dac_no_person` | 409 | Test files are played by someone at the bench, file by file, when asked: this run has no one to ask, so it can't use them. |
| `dac_not_built` | 409 | Playing through the computer's audio output waits for its bench trial with a real DAC: it is not built yet. Test files work now. |
| `dac_not_checked` | 409 | The DAC has not been checked: |
| `dac_older_test_files` | 409 | The test file played for … was written with other settings (…). The run was stopped. Write the test files again and play the new ones. Stop your player now. |
| `dac_path_not_exact` | 409 | The path to the DAC can't be made exact: … (condition names the one that failed: rate, format, volume, sole_use or transport). |
| `dac_peak_over_limit` | 409 | … would put … V peak on IN …. The limit is 40 V peak. The figure comes from the DAC's full-scale voltage as … measured it. … Lower the DAC's output level, or put an attenuator after the DAC and enter its loss under Probe / preamp gain on the Signal path page. Then run the DAC check again. |
| `dac_refused` | 409 | The DAC's path refused: … (condition is the refusal behind it, one with no code of its own here). |
| `dac_source_needed` | 400 | … measures a DAC fed a digital signal: under Signal source, choose Audio device or File playback (the analyzer's own outputs play nothing in it). |
| `dac_source_set` | 409 | … plays from the analyzer's outputs, which the DAC hookup leaves |
| `demo` | 409 | The simulated analyzer has no clock to relock: nothing to measure. |
| `dop_not_locked` | 409 | The DAC did not lock to the DoP stream: the DSD it carries was not decoded. |
| `empty_sequence` | 400 | measurements is the list to run, in order: …. |
| `files_in_the_way` | 409 | The test files weren't written: |
| `hookup_changed` | 409 | The hookup changed since its checks were read (…). Read the checks from GET /hookup out again and confirm them. |
| `hookup_incomplete` | 400 | Confirm all … checks (a list of true values, in order). |
| `hookup_not_confirmed` | 409 | Confirm the hookup before anything plays: GET /api/v1/hookup, then POST /api/v1/hookup/confirm. |
| `input_limit` | 409 | … just before this confirmation, more than the analyzer's |
| `internal` | 500 | The recording of the inputs couldn't start: …. |
| `invalid_setting` | 400 | No setting …. |
| `jig_connected` | 409 | The Project page says the impedance jig is connected: only Impedance |
| `label_setting` | 400 | … (…) is a label saved with the run (what was measured, with what, by whom), not a way of reading the capture: recalculating doesn't change it. |
| `level_above_ceiling` | 409 | … is above the open project's |
| `level_unmet` | 409 | …: … |
| `method_not_allowed` | 405 | … … |
| `no_baseline` | 404 | No baseline is saved for this analyzer at this sample rate and wiring. |
| `no_level` | 409 | Run … has no single generator level to take. |
| `no_preset` | 404 | No preset … for …. |
| `no_project` | 409 | Open or create a project before you …: POST /api/v1/projects |
| `no_range` | 409 | … has no input range recorded with it, so it can't be scaled to the range: export it in volts. |
| `no_recipe` | 404 | No sequence …. |
| `no_recording` | 409, 500 | Couldn't read …'s recordings: … |
| `no_reference` | 404 | No reference … in this project. |
| `no_run` | 404, 409 | No run … in this project. |
| `no_spectrum` | 400, 409 | A spectrum belongs to thd, noise, gen and imd (at one level). |
| `no_stretch` | 400 | A stretch is read from Level & distortion, Signal generator and Noise & hum runs; … is …. |
| `no_such_file` | 404 | No such file in the projects folder or the open project. |
| `no_such_job` | 404 | No job …. |
| `no_such_measurement` | 409 | … is a run of …, which this version of the program doesn't analyse. |
| `no_such_project` | 404 | No project at …. |
| `no_such_recipe_run` | 404 | No sequence run … in this project: GET /api/v1/recipe-runs lists them. |
| `no_such_run` | 404, 409 | No run … in this project. |
| `no_such_series` | 404 | … is not a run at every level in turn: it ran the sequence run |
| `no_such_setting` | 400 | …: there is no such setting. |
| `no_template` | 404 | No template …. |
| `no_tone` | 409 | The tone did not arrive on IN …, so the clock was not timed. |
| `no_tones` | 400 | No frequency of the sweep is below … kHz, the most a … kHz file holds. |
| `no_window` | 409 | There is no window to show a dialog in (the app is headless): give the path. |
| `not_a_pad` | 409 | The loop reads … dB of gain, not attenuation: is the attenuator in it? |
| `not_a_self_test` | 409 | Only the self-test holds the reads of a recording (python -m app --smoke). |
| `not_a_setup` | 400 | This does not contain project settings (format qa403-setup). |
| `not_available` | 409 | The 384 kHz sample rate is greyed out: |
| `not_connected` | 409 | Not connected to an analyzer: connect first (POST /api/v1/connect). |
| `not_deleted` | 500 | The project … is closed, but it couldn't be moved to the Trash |
| `not_found` | 404 | No API endpoint …. GET /api/v1 lists them. |
| `not_in_sequence` | 400 | … …: run it on its own |
| `not_in_trash` | 404 | … isn't in the trash. |
| `not_live` | 400, 409 | Continuous mode is for Level & distortion (thd) and Noise & hum (noise); run the others with POST /api/v1/run. |
| `not_ltspice` | 400 | Couldn't read it as an LTspice AC analysis or transient: … |
| `not_on_show` | 409 | Run … is not the run shown on … |
| `not_recording` | 409 | Nothing is recording. |
| `not_repeatable` | 400 | … …: Repeat is for |
| `not_resting` | 409 | Step … is not a timed rest counting down: Abort this step ends it. |
| `not_running` | 409 | No step of a test sequence is running in that job. |
| `not_saved` | 500 | The change couldn't be saved in the project (…): nothing |
| `not_stepped` | 400 | … isn't a stepped sweep: previews are for the frequency and level sweeps. |
| `not_supported` | 501 | Showing files works on macOS only. |
| `not_waiting` | 409 | Job … isn't waiting for anything (it is |
| `notes_in_the_way` | 409 | … beside … is not an export's notes, so it isn't written over: choose |
| `nothing_live` | 409 | Nothing from continuous mode to save. |
| `nothing_on_show` | 404, 409 | No … run is shown to go back to. |
| `nothing_ticked` | 400 | Nothing to measure: tick a step of the characterisation (steps) |
| `nothing_to_import` | 400 | There are no runs in …. |
| `nothing_to_put_back` | 409 | The settings from before the sequence are in force: there is nothing to put back. |
| `nothing_to_report` | 409 | The runs of … are no longer in the project (deleted, or in its trash). |
| `offer_gone` | 409 | Reopen is no longer available. |
| `outside_project` | 409 | … was not moved to the trash, because …. |
| `pad_in_the_way` | 400 | The input's impedance is read through the series resistor from the analyzer's own outputs: |
| `plan_changed` | 409 | The sequence has changed since the hookup sheet was shown. Read the sheet again. |
| `project_changed` | 409 | The project was closed or opened again while … was being analysed: nothing was saved, so that no run saved since is written over. Analyse it again in the project now open. |
| `project_open` | 409 | The Projects page is shown only when no project is open. |
| `prompt_changed` | 409 | Job …'s prompt changed since it was read: prompt … |
| `rate_mismatch` | 409 | The analyzer runs at … kHz but the Analyzer page says |
| `recipe_exists` | 409 | A sequence of yours is already called “…” (…). Change the name, or overwrite it. |
| `recording` | 409 | Already recording. |
| `recording_lost` | 409 | Part of a recording may be missing, so the sample-rate settling time was not measured. |
| `regrade_needs_recalculate` | 409 | Run … was graded by another rule than today's (its noise level or its S/N against |
| `relock_stopped` | 409 | The relock measurement was stopped (the outputs turned off, or the |
| `run_gone` | 409 | Run … was deleted while the report was made: nothing was written. |
| `same_project` | 400 | That is the project that's open: its runs are here already. |
| `step_changed` | 409 | Step … is no longer measuring or waiting (it was aborted already, |
| `step_unfit` | 409 | …: … |
| `still_playing` | 409 | The app could not confirm within … s that the outputs had stopped, |
| `still_reading` | 409, 503 | Run …'s recording is still being read after |
| `superseded` | 409 | A newer request of the same kind for this page took this one's place |
| `too_big` | 400 | That file is too big to read. |
| `too_large` | 413 | Request body too large. |
| `too_many` | 409 | … has 40 presets already: delete one first. |
| `too_many_runs` | 400 | At most eight runs side by side. |
| `too_short` | 400 | The stretch holds … frames: 64 at least (… ms at … kHz), within the block's … ms. |
| `unauthorised` | 401 | Send the token from ~/.timbrescope/api.json as 'Authorization: Bearer <token>'. |
| `unit_unknown` | 409 | The analyzer's serial can't be read, so what it reads can't be saved |
| `wav_in_the_way` | 409 | … in the recordings folder is not an export's WAV, so it isn't written over: give |
| `wrong_bench` | 409 | … is for |
| `wrong_measurement` | 400 | Run … isn't a … run. |
