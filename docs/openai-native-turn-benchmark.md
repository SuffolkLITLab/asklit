# OpenAI Realtime automatic turn detection benchmark

December 2, 2026. This experiment prioritizes fast responses, using concurrent
microphone sending and provider-event receiving. The native path is enabled by default in code as of December 3, 2026, and
has not been deployed. An explicit false environment override restores manual detection. Gemini's separate experiment remains unchanged.

## Results and choice

All 28 real calls succeeded: 24 comparisons (six clips × four modes), plus two
additional paired manual/300 ms repeats of Joanna's short question. The server
VAD configuration remains at 500 ms. The 300 ms comparison did not establish a
reliable speed improvement, and semantic VAD's additional waiting does not fit
the preference for fast responses.

| Configuration | Short-question first-audio latency | Short-question calls |
| --- | ---: | ---: |
| Current manual handling | 1.22–1.77 s | 4 |
| Server VAD, 500 ms | 1.31–1.45 s | 2 |
| Server VAD, 300 ms | 1.29–1.63 s | 4 |
| Semantic VAD, high eagerness | 1.37–1.71 s | 2 |

These overlapping ranges do **not** establish that native OpenAI detection is
faster than the current implementation. Unlike the Gemini result, the evidence
here supports comparable short-question responsiveness. The small sample and
unequal repeat counts are insufficient for production percentile claims.

Both server-VAD configurations and current manual handling cut off all four
hesitation cases. Semantic VAD preserved both two-second-pause questions and the
filled hesitation, but cut off the four-second pause. Its delay after the full
preserved utterance was 1.68 s and 3.49 s for the two paused questions and 3.32 s
for the filled hesitation. That variable waiting is why it is available as an
experiment rather than selected by default.

The implementation change fixes the sequential receive path: native provider
events, errors, and turn completion are now processed while audio is being sent.
It delegates end detection to OpenAI and prevents duplicate responses when Done
races an automatic commit. It does not claim a demonstrated latency improvement
or resolution of Dwight's reported failure.

[Raw results](benchmarks/openai-native-turns-2026-12-02.json) retain all synthetic
transcripts and timings, including repeats. No auth, quota, billing, or connection
failure occurred in these 28 calls. Metered estimated cost was $0.20896. A final
metadata check confirmed the test bot was archived and had never been published.

## Method

The comparison uses the same six synthetic clips as the [Gemini benchmark](gemini-native-turn-benchmark.md):
short complete questions in Polly Joanna and Matthew voices, a two-second
mid-question pause in both voices, a four-second pause, and a filled hesitation.
The 16 kHz source clips are resampled to 24 kHz PCM for OpenAI, streamed in paced
32 ms blocks. Manual input stops at the browser controller's measured endpoint,
aligned to complete 16-bit samples. Native input continues until the provider
commits the turn or the clip ends.

The real `gpt-realtime-2.1` provider runs with the app host's existing credential,
budget reservations, and usage accounting. Tests use a dedicated unpublished
benchmark bot owned by an approved platform administrator, archived after each
case. Existing bots, permissions, credentials, and deployed code are unchanged.
The proposed functions execute in an isolated namespace on the host. The prompt
requests a five-word answer, or a request to finish an incomplete question.

Configurations: current manual handling; server VAD with 500 ms silence; semantic
VAD with high eagerness; and a faster server-VAD comparison at 300 ms. Native modes
use `create_response=false` and `interrupt_response=false`: the receiver explicitly
requests one response on the committed event, so mandatory document lookup and
parallel input transcription retain their existing behavior. This still uses a
fresh provider connection per exchange and does not add full interruption handling.

Latency measures the end of the complete source utterance to the server's first
audio callback. It excludes connection setup and browser transport/playback.
Negative values in the raw results indicate a cutoff before the source utterance
finished. These synthetic, short-context calls do not reproduce a Windows browser,
real microphone, long conversation history, or Dwight's earlier failure.

## Verification

Unit tests cover both native modes, early provider replies while microphone input
remains open, explicit Done, automatic/manual commit races without duplicate
responses, document lookup before playback, accounting for both responses,
transcription, sender and receiver failures, and cancellation cleanup. Capability
negotiation is independently gated for OpenAI and Gemini. Uploaded OpenAI recordings
retain manual behavior even when the native flag is enabled. Browser-controller
tests verify that the provider capability suppresses the local silence cutoff
while preserving Done.

Validation: 158 focused Python tests and all 21 browser/UI tests passed. The
broader hosted run excluding `test_uploads.py` passed 325 tests with 4 skipped.
That file was excluded because its converter cannot initialize Landlock/libseccomp
in this environment; its 14 environment failures were reproduced during the
preceding Gemini work, including outside the outer execution sandbox. Converter
code was not changed. A fully green upload-inclusive run remains dependent on a
host with that sandbox available.
