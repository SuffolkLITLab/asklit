# Weekly reflections with ordinary AskLits

A course is **one AskLit**, with a topic (prompt profile) and knowledge base for
each week. The hosted limit is **20 prompt profiles total**, including the
default and any hidden drafts. `BotConfig` in `asklit/hosted/schemas.py` also
caps visible keys and topic details at 20 each. The converter accepts 1–20
distinct week keys. Ten weeks fit without a limit change. The course shares
one participant feedback rubric across all profiles.

There is no reflection-specific runtime mode. The same three
optional capabilities are available to other AskLits:

- **Topic question and instructions**, under Instructions (prompts), supplies a
  participant-visible task plus optional topic-specific participant instructions.
  Shared participant instructions in the same Instructions tab apply to every topic, and the
  additional topic instructions appear in the same Instructions disclosure.
  Both support safe Markdown links: `[Reading](https://example.org/reading)`.
  The task is also passed to the AI; participant instructions and links are
  for people to read and are never sent to the model, fetched or indexed by
  this setting. To ground the AI in the readings, add documents to the topic’s
  connected knowledge base. Existing workspaces with a separate topic reading
  list are converted into editable topic instructions when loaded. Direct links use
  `https://host/organization/bot?topic=profile-key` (the older `?week=` spelling
  is accepted). Only published, participant-visible topics can be selected.
  Copy a topic link from Prompt settings after publishing.
- **Participant feedback**, under Instructions, defines optional assessment
  criteria. After an ordinary text-chat response, a second model call evaluates
  the participant's own messages against those criteria. It is advisory, not
  a grade. The core answer commits and becomes downloadable before the optional
  evaluation begins. A slow or unavailable evaluator (including exhausted
  allowance) cannot delay the reply, refresh recovery or PDF. Calls still
  count toward existing allowances and metering. With no rubric there
  is no additional inference. Interactive tools, guided forms and voice
  are not evaluated as ordinary text answers.
- **Keep a separate conversation for each topic**, under Appearance →
  Prompts shown to participants, is independent of voice, uploads and tools.
  The course converter explicitly turns these capabilities off; other bots
  may enable them independently. All public chats have direct PDF download by default, with a browser-print fallback in Conversation options. Each PDF is generated from the authorized, saved transcript after a
  completed answer, includes optional feedback and the participant-supplied
  name (optional, visible above chat), and is never stored on a web Machine. The name is sent only to the
  PDF endpoint, not the model, and is not stored in browser recovery. Opaque conversation capabilities are scoped to
  a bot and topic and can optionally be remembered on a private browser. The
  existing server expiry and access policy still apply; no additional
  instructor transcript access, student grading, or automatic Canvas upload
  is introduced. Ordinary AskLits keep voice, uploads, tools, and the print fallback. PDFs include persisted chat text, cited sources and automatic tool links, not separate guided form states or uploaded files. All public chats recover authorized server history after refreshing the same tab, including completed replies whose HTTP response was interrupted. Ordinary chats do not store transcripts or unlock credentials across browser sessions. Closing the tab ends ordinary browser recovery; additional remembering for downloadable transcripts is explicitly opt-in.

## Directions for participants

Open this week’s link and check the topic and question. Expand **Instructions**
for readings. Write your own reflection and respond to the coach. Enter your
name if you want it on the transcript. Reenter it after refreshing or changing
topics. Wait for feedback if you want it included.

Choose **Download transcript (PDF)**. If needed, open **Conversation options**
and choose **Print / save as PDF instead**. Check that your name, topic,
characters and last reply look right. Only then choose **I saved my transcript**
and submit the file as directed in the course. On a shared device, leave
remembering off, clear each discussion after saving and close the tab.

## Import a course from the existing student reflections repository

The ten keys below are examples. Confirm the spring 2027 syllabus order and
exact reading folder names before conversion. Run the converter on an authorized local checkout. It reads only the chosen
reading groups' metadata and PDF filenames, never old transcripts, credentials
or private account data. Select the approved hosted preset corresponding to the
current course model; verify that the actual provider, model ID and parameters
match before migrating. It must already exist in the operator's model catalog.

```sh
python scripts/convert_reflection_readings.py \
  --readings /path/to/student_reflections/readings \
  --week when-to-use-llms --week plain-language-rewriting \
  --week ai-evaluation-limits --week automation-bias \
  --week deterministic-branching --week form-usability-testing \
  --week weaver-document-automation --week legal-tech-event-reflection \
  --week usability-and-correctness --week peer-project-demo-reflection \
  --title 'Legal Tech for Small Firm Practice: Weekly Reflections' \
  --model-preset APPROVED_EXACT_EXISTING_MODEL_PRESET \
  --output weekly-reflections.yaml
```

1. Create a single new private draft AskLit and import the workspace YAML using
   the existing workspace import feature.
2. Under Knowledge bases, expand **Upload folders to existing knowledge bases**.
   Select the original `readings` folder. Review the proposed file-to-knowledge-base
   list; only files in the imported topic knowledge bases are included. YAML
   metadata and prompt.txt are excluded. The converter also writes an exact
   upload manifest next to the YAML for independent verification. Upload, wait
   for indexing, and ensure each topic is connected only to its own base.
3. Keep the assignment details, reading links, and classroom coaching prompt
   specific to each week. The template uses the same general participant-feedback
   rubric across the course. The existing Canvas course directions remain the
   authority on submission, attribution, and grading.
4. Choose unlisted, password-protected, or organization-restricted sharing
   as appropriate, and test fictional participants before publishing or copying
   links into Canvas. Do not publish real student names or migrate old chats.

The hosted API already uses a shared database. It does not need additional
database tables for these features: configuration is versioned with the
existing immutable published revision, feedback and source references are
stored with the assistant turn, and the PDF uses the existing bearer-protected
conversation. The database does not store the supplied PDF name.

## Rollout and validation

The hosted image installs `fonts-noto-core`. The PDF generator embeds a
subset of Noto Sans, with Noto Sans Mono or ReportLab Vera as local alternatives.
If any displayed text lacks a glyph, the server declines the PDF and the page
opens the print option. Browser print depends on device fonts. Verify the
preview, especially for complex scripts. A download click or a dismissed print
dialog keeps the unsaved warning active until the participant confirms saving.

The existing reflection app and its Canvas links should remain live until the
new coursework setup has passed the browser smoke, model equivalence,
knowledge-base indexing, provider privacy notice, and access review. Public
AskLit's existing retention policy is typically seven days. A private-browser
resume token is not a student account or identity verification; users on a
shared computer should turn off remembering, clear the discussion, and use
Canvas to submit the PDF.

Test with synthetic conversations first. The isolated concurrency regression
runs ten separate sessions, three exchanges and six correctly ordered PDF
messages each, with 60 fake-model calls, cross-token access denial, and
single-flight embedding initialization. The separate CI Chromium smoke tests
actual topic selection, download and browser reload with fake provider data.
Staging should still test real indexed readings on the actual Fly memory
allocation and a capped real-provider smoke. This does not authorize provisioning
or copying production credentials or changing the model. If the verified original
course model is not on the current AskLit host, the operator must add the exact
preset and a scoped server-only key, verify the provider disclosure, then repeat
the tests before cutover.
