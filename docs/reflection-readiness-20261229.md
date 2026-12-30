# Draft PR #67 launch review · 29 December 2026

**Hold the course cutover.** The hosted flow works locally with fictional
materials. The ten week keys in [the guide](weekly-reflections.md) do not
match the 11 directories in the available student_reflections checkout.
Do not infer the spring assignments from folder order. No course links,
production records or live conversations changed.

## Evidence from 7859a5b and the local follow-up

Used temporary SQLite databases, local object storage, loopback Chromium,
injected completions and embeddings. No model credentials or live services.
The Python run covered the hosted reflection, transcript browser, sharing
and API modules (65 tests). The hosted Node suite passed 70 tests.
To repeat with hosted dependencies and Chromium installed, use a clean
environment with ASKLIT_TEST_DATABASE_URL unset.

```sh
ASKLIT_BROWSER_QA=1 python -m pytest -q tests/hosted/test_{reflection_mode,transcript_browser,sharing,api}.py
node --test tests/hosted/*.test.cjs
```

- In an additional temporary course fixture, converted and imported the ten
  example keys, uploaded ten different synthetic PDFs all named guide.pdf
  and ran the indexing worker. Each coach request included only its own
  reading marker, prompt and task. All ten evaluations used the same rubric.
  Publishing 20 visible profiles succeeded. The converter rejected 21 and
  the hosted update returned HTTP 422 for 21.
- Opened all ten direct links at 375 × 812 and revisited each via the
  selector. One unique message per week returned with no other week's text.
  Reopening a tab recovered only the opted-in week via the legacy week link.
  Unchecking removed local persistence. Serialized browser storage measured
  3,281 characters for ten sessions plus one remembered copy, with no name
  or message markers. The ten tiny source objects totaled 14,217 bytes.
  These measurements do not predict production capacity.
- Reviewed the 430 × 900 and 1280 × 800 layouts. Long labels can truncate
  on phones, so start labels with the week number. The task stays visible.
  The follow-up removes duplicate feedback status and identical instruction
  blocks. The optional name clears on topic changes and reload.
- Ten independent Chromium contexts sent three tenant-intake reflections
  each. Each PDF had six ordered role labels and its own markers and name.
  A separate concurrent API test counted 60 mock calls. Also exercised an
  interrupted reply, pending evaluation, password unlock, revoked access,
  hidden topics, cross-token denial and public metadata filtering.
- Baseline extraction produced squares in multilingual text. After the fix,
  pdffonts reported embedded, subsetted Noto Sans Mono with a Unicode map.
  Poppler recovered “Zoë Nguyễn Δίκη Ольга” and mixed-language chat.
  Chinese and Arabic triggered a clear print fallback with the original
  name in the print DOM. Chromium print PDF extraction checked a Latin name,
  topic and turn order. Simulated cancelled downloads and dismissed print
  dialogs retained the warning. Native save dialogs were not automated.

## Before release

1. Obtain the approved ten-week manifest, prompts, readings and shared
   rubric. Match folder keys and upload manifest to the syllabus. Verify
   every published link against the intended question and indexed readings
   as a participant before replacing any Canvas link.
2. Verify the exact model preset, provider disclosure, access policy,
   retention and allowances for coaching plus feedback. Remembered links
   to conversations are bearer credentials. Anyone sharing that browser
   profile may resume an opted-in discussion.
3. In separately authorized staging, verify the built image's Noto Sans,
   actual course indexing, worker memory, database and storage under load.
   Test native save, cancellation and print preview on student devices with
   the required languages and fonts. Confirm model quality and cost under
   separate approval. Keep the existing reflection service available.
