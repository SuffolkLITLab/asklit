# Gemini automatic turn detection benchmark

December 2, 2026. Prioritize fast responses. Keep the 800 ms native setting for
this prototype; do not use the 2.5-second setting as the general default.
Native turn detection is enabled by default in code as of December 3, 2026.
It has not yet been deployed; an explicit false environment override restores
manual turn detection.

## Results

24 successful real Gemini calls: six synthetic speech cases, each tested with
four configurations. For the two ordinary short questions, measured time from
speech ending to first audio at the server was:

| Configuration | Joanna | Matthew |
| --- | ---: | ---: |
| Current browser cutoff + manual Gemini activity markers | 1.53 s | 1.40 s |
| Native detection, 800 ms, low start/end sensitivity | 0.99 s | 1.08 s |
| Native detection, provider defaults | 1.03 s | 1.12 s |
| Native detection, 2500 ms, low start/end sensitivity | 2.70 s | 2.81 s |

The 800 ms prototype was 0.32–0.53 seconds faster on these two clips. This is a
small controlled comparison, not a production percentile or latency guarantee.

Both fast native configurations and the current approach cut off the two-second
mid-question pause in both voices. They also cut off the four-second pause and
an “um” hesitation. The 2500 ms configuration preserved both two-second-pause
questions and the filled hesitation, but still cut off the four-second pause.
It delayed ordinary replies too much for the desired experience.

Automatic detection improves responsiveness in this sample; it does not establish
semantic understanding of when someone has finished their thought. Choosing the
fast setting accepts that pauses may end a turn. Full interruption handling is a
separate change, not part of this prototype.

## Method and limits

- Model: `gemini-3.8-live`, using the app host's existing credential and usage
  accounting. No credentials were exported. No bot configuration or deployed
  application code changed. Synthetic calls created usage records only.
- Proposed provider functions ran in an isolated namespace on the app host.
  The default-native comparison omitted the explicit sensitivity, padding, and
  silence fields; other native runs used low start/end sensitivity, 200 ms
  prefix padding, and their specified silence duration. All used `NO_INTERRUPTION`.
- Polly Joanna and Matthew clips were 16 kHz mono PCM, paced at 32 ms per block.
  Complete question: “What matters most to you?” Paused question: “I would like
  to understand [pause] what matters most to you in resolving this dispute.”
  Filled hesitation: “My main concern is [1 s] um [1.5 s] whether we can agree
  on a fair payment schedule.” Each clip included trailing silence.
- Manual input stopped at the endpoint previously measured by replaying the
  actual browser controller. Native input continued until the provider responded
  or the clip ended. Responses were constrained to five words for comparison.
- Latency starts at the end of the complete source utterance and ends at the
  server's first audio callback. Negative values in the raw data mean the model
  responded before the complete source utterance finished. They are cutoffs,
  not exceptionally fast successful answers.
- Network connection setup, browser transport/playback, real microphones,
  long conversation history, and document retrieval were not part of this live
  timing comparison. This does not reproduce Dwight's Windows browser session
  or establish the cause of his earlier failure.
- Initial manual calibration calls used an odd PCM byte count and received
  provider close code 1007. The harness was corrected to truncate on a complete
  16-bit sample boundary. The table and raw results exclude those invalid runs
  and use the latest successful run per case/configuration. All 24 corrected
  comparisons succeeded; no auth, quota, or billing failure was observed in them.

[Raw results](benchmarks/gemini-native-turns-2026-12-02.json) include only synthetic
transcripts and timing metadata.

## Implementation checks

The native path receives provider events concurrently with microphone input and
advertises its capability to the browser, which then defers its silence cutoff
to Gemini. Explicit Done speaking sends `audioStreamEnd`; Stop and the 30-second
input limit remain active. Each exchange still uses a fresh provider connection.

Tests cover responses while input is still open, explicit input completion,
sender/receiver failures, cancellation cleanup, document lookup before playback,
capability negotiation, and retention of the manual path for uploaded audio and
Extended Thinking. Nova and GPT are unchanged.

Validation: 137 focused Python tests and all 19 browser-controller/UI tests pass.
The full hosted suite reports 315 passed, 4 skipped, and 14 upload-test failures:
the document converter cannot initialize its required Landlock/libseccomp sandbox
in this environment. The same 14 failures persist when rerun outside the outer
execution sandbox. No converter code was changed; a fully green hosted run still
requires a host with the conversion sandbox available.
