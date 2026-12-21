# Hosted AskLit architecture

Implementation design, November 2026. The existing Streamlit scaffolder and
generated standalone apps remain independent deployment options.

## Decisions

- FastAPI serves a same-origin Jinja2 editor and JSON management/public APIs.
- PostgreSQL stores identities, organizations, membership, bots, immutable
  revisions, documents/chunks/vectors, sessions, conversations, jobs, and audit
  records. SQLAlchemy provides transactions and row locks. SQLite is supported for local development with serialized short transactions.
- A creator sees their own bots; organization administrators see all bots in
  their organization. Owners manage administrator roles; members cannot grant
  themselves access by supplying a different organization ID.
- Google and Microsoft work/school OIDC identities map to users by validated
  issuer + subject. Email is a display/contact attribute, never an identity or
  automatic account-linking key. Organization membership is explicit via
  expiring, single-use invitation links; an email domain alone grants no access.
- Authlib handles code exchange, signatures, audience, expiry, state and nonce.
  Entra tenant-independent issuers need explicit tenant-aware issuer validation.
  Login uses opaque, hashed database sessions in HttpOnly cookies; management
  mutations require CSRF tokens. Temporary OAuth state uses a signed cookie.
- Model presets are operator-controlled: browser configuration chooses a preset
  ID, never a credential, provider URL, Python module, repository or arbitrary
  executable. Server environment supplies credentials.
- Publish captures an immutable configuration and immutable document IDs.
  Draft edits, document removal and failed indexing cannot mutate published
  sources. Conversations pin a revision; unpublishing disables existing chats.
- Uploaded sources use random storage keys in shared persistent storage or a private Supabase bucket. Workers
  extract and embed documents; vectors and chunks live in PostgreSQL. Retrieval
  uses cosine plus keyword ranking over a bounded corpus (2,000 chunks per bot),
  avoiding a separate vector service initially. A pgvector adapter is a future
  scale optimization, not an authorization boundary.
- Durable jobs use PostgreSQL row locks with SKIP LOCKED. Claiming and status
  updates are transactional. Workers have bounded job lifetimes; interrupted
  billed work is failed rather than silently replayed. Evaluation captures its
  configuration and source IDs at enqueue time. Indexing is idempotent.
- Calls reserve organization-wide daily allowances under a database row lock,
  including preview, public chat and rubric grading. Public chat has its own host-wide allowance, separate from authoring. Concurrent conversation
  writes are serialized, request IDs prevent duplicate completed turns, and
  timeouts fail closed. Public session creation is separately rate-limited.
- Public conversations expire and are purged; avoid putting message text or
  credentials in access/audit logs. Sources and answers are rendered as text.

## Frontend chain

CourtFormsOnline already has `output: 'export'`. A client component gets a
published bot's display metadata, POSTs to create a conversation, then POSTs
messages with an opaque conversation capability in an Authorization header.
The token stays in memory, not URLs or local storage. No Next.js API route,
server action, runtime secret or third-party cookie is required. CORS allows
configured frontend origins; it is not treated as access control. All billable
requests are POSTs and the server resolves the bot definition itself.

Existing generated pages can pass a stable bot ID into the component. A generic
statically exported `/asklit/` page can read `?bot=ID` client-side, so publishing
a new bot does not require regenerating dynamic Next.js routes. Public metadata
must omit prompts, private files, model credentials and unpublished revisions.

## Compatibility and editor

The editor supports the scaffolder's Knowledge, Prompt, Chat, Evaluate and
Export workflow with durable drafts, optimistic edit versions, publication
history/rollback and organization management. Workspace YAML v1 imports remain
supported; missing files are listed for reupload. Credentials and unsupported
custom endpoints are not imported into hosted configuration. Export supports
workspace YAML and a standalone Streamlit bundle built from hosted sources.
Core extraction, prompt assembly, deterministic/rubric grading and bundle
generation are reused rather than rewriting the existing Streamlit UI.

## Validation

Test creator/admin/outsider access on every resource; stale saves; immutable
publication and rollback; SSO issuer/identity and session/CSRF validation; upload
limits and unsupported formats; failed jobs; shared quotas; conversation
capabilities and duplicate turns; malicious config fields; import/export
compatibility; public metadata; static Next.js builds. Exercise concurrency
against PostgreSQL (SQLite cannot verify SELECT FOR UPDATE or SKIP LOCKED).
Run the existing scaffold/export/security tests and browser checks of the new
editor. Live provider credentials and an internet-facing HTTPS callback are
deployment prerequisites, not embedded development authentication bypasses.

## Decision rules in Studio

In **Instructions (prompts)**, select **Use tools** for ready-made calculations
and lookups or **Use rules** to write a decision table or copy one from the
organization library. Each switch reveals a setup button and a tab. Switching
a feature off hides its tab and keeps your selections and tables. Save to
update Preview and publish to update the participant experience. Both switches
apply across all prompts. Save and ask a question in **Preview** to test
automatic selection. For example, with the income converter enabled, ask
“What is $500 weekly per month?” To run a particular tool directly, open
**Preview → Tools and rules · Test manually**. Participants can also open
**Tools and rules** themselves. Each guided card appears in its own chat turn.
The questions, edits and result stay in that turn while the conversation is open.
Form answers stay separate from the model conversation and saved transcript.
Reloading clears guided answers and results. The PDF includes ordinary chat
and automatic tool results. Service-based speech playback uses a saved chat
turn, so participants switch to text for guided follow-ups. Browser voice can
read those follow-ups directly.

In text chat, including transcribed messages, the model can request one
attached tool per turn. Studio checks access, the saved version and current
organization grants again after the model responds. Calendar arithmetic,
monthly income conversion, directory searches, Court Forms Online searches and
the federal poverty guideline lookup can run automatically with complete
inputs quoted from the current question. The answer comes directly from
the tool. The guideline lookup sends the year, geographic area and household
size to HHS. Links from tool results stay separate from retrieved citations.

When inputs are missing, Studio asks for them in the main chat. The same
message box accepts answers, questions about the current field and follow-ups.
**Open as form** displays all applicable questions in one editable view,
including defaults, earlier answers and optional fields. Conditional fields
appear as their dependencies change. **Back to chat** keeps completed edits.
**Check my answers** submits the visible fields together. A completed lookup
also offers the form with its original inputs for another run.

Chat answers ordinary questions directly. A participant can ask to apply a
rule to their situation or explicitly say “Run” followed by the rule title.
Questions about a term or how a check works can stay in chat. When a rule is
active, **Pause rule** returns the message box to general chat. A separate
question recognized by the field explanation model also pauses the rule
and sends that question to ordinary chat. The earlier answers stay in the
browser. Choose **Resume rule** on the earlier message to continue in the
same session. Reloading clears those answers.

If the model returns an unusable selection, Studio can recover an explicit
request by title. A general reply in ordinary prose stays in chat. Ambiguous
requests for multiple tools can open the chooser. Only verified input from
a strict tool request can trigger automatic execution. Direct commands that
skip model inference count toward the conversation turn limit and leave the
daily model-call allowance unchanged.

For ZIP lookups, Studio shows the address before asking permission to send it
to the Census Bureau. Participants can type yes or no or select an option
in the form. Editing the address or retrying a failed lookup requires fresh
permission. Manual tools take typed answers directly. Only the initial chat
request and explicit explanation questions can reach the model for these
tools. Start a lookup from **Tools and rules** to enter an address privately.

For a simple applicability test, open **Rules → Start with an example** and
choose [Chapter 93A multiple damages](../examples/ma-93a-multiple-damages.yaml).
The example assumes a consumer prevailed against a repair shop that made no
settlement offer. It uses the court’s findings under
[M.G.L. c. 93A, § 9(3)](https://malegislature.gov/Laws/GeneralLaws/PartI/TitleXV/Chapter93A/Section9).
In **Test this rule**, try **Yes, No, No** for the first row, **No, Yes, Yes**
for the second row, and **No, Yes, No** for ordinary damages.

Authors can attach up to eight tables to an AskLit. They define typed
facts, the question to ask if a fact is missing, ordered rows, and an answer
for no match. Each row gives one answer. Choose **Any** to leave a fact
unrestricted, or select a cell to set its conditions. To enter a range, choose
**Add another comparison** in the same cell. The first matching row wins.
**Otherwise** supplies the answer if every row fails. **Test this rule**
highlights the matching row and shows the answer without a model call.

Choose **Rules → Draft rule with AI** to describe a complete table. Include
the criteria and what to say for each outcome. **Generate draft** sends
your description to the selected drafting model. If it asks a question,
type your reply below the question and choose **Send answer**. The model
receives the original description and all replies in this dialog. You can
edit earlier answers before sending another reply. Review the
questions, calculations, row order and fallback, then choose **Add to editor**.
Test boundary cases before saving. Studio validates the structure and FEEL
syntax. If validation fails, Studio can send the draft and validation feedback
to the same model for one correction. This additional call counts toward
the usual quotas and budget. Studio validates the corrected draft before
showing it. Authors verify that the logic reflects their intended policy.

For **Describe a row** and **Revise with AI**, the drafting model receives
the description, fact definitions and current conditions. Authors supply
the answer. Both workflows default to `gpt-6.1-terra` when available
and otherwise use the host default. The drafting model selection leaves the
chat model unchanged. Use fictional or general descriptions.

Participants can ask what a question means while a check is in progress.
The model receives the tool title, current field wording and options, the question and up to
four recent exchanges about that field. The browser keeps form values,
pending confirmations and permission choices separate from this discussion.
Tool explanations use the chat model. For authored rules, explanations use
the host’s rule drafting model when both models use Bedrock in the same AWS
region. Otherwise they use the chat model. Each question counts against
the usual usage limits. Moving to a new check clears the discussion.

In public chat and Studio Preview, **Tools and rules** starts a check against
the published revision or saved draft, respectively. Participants can
choose **Start in chat** or **Open as form**. For tools that support AI
extraction, direct typed answers advance immediately. Dictated answers and
AI suggestions are reviewed in chat. The server evaluates confirmed facts
and returns the first matching row or authored fallback. Tool follow-ups
are kept in the current page, separate from the saved conversation and PDF.

Saving the draft makes a rule available in that AskLit. In an organization
workspace, owners, admins and approved authors can also choose **Share with
my organization** to put a copy in the library. Admins can replace an entry.
Other authors can copy a rule into their own AskLit. Existing copies and
published revisions stay independent. Studio exports attached rules in
workspace YAML. Turn off tools and rules before exporting to Streamlit.
The Studio draft keeps the disabled configuration. Decision rules run in Studio text chat and transcribed voice.

## Built-in lookups and prompt dates

Authors can opt into the federal poverty guideline lookup under **Tools → Benefits**. The lookup defaults to the current UTC year and the lower 48 states and DC.
Specify Alaska, Hawaii or a different year in the question to override these defaults.
Choose **Open as form** to edit the geographic area and year together. The lookup checks the official HHS API by year,
geographic zone, and household size. It verifies the returned inputs because
the API may default unsupported inputs. If the API cannot verify the result,
the service uses a published table only for the exact requested year. Without
either source the lookup reports the requested year as unavailable.
Explicit income comparisons with the federal poverty level (FPL) prompt for annual income. The optional comparison uses annual household income locally
on the server. HHS receives the year, geographic zone and household size.

Rules can use `fpl(household_size, 2026, "MA")` to calculate the annual guideline
with the same local `poverty_guideline` function as the FPL tool. This works
independently of the chat tool setting. Omitting the state selects the lower 48
and DC. Omitting the year as well selects the current UTC year. Pin the year
for reproducible results. Only 2026 is currently installed. Missing data stops
the check. No household information leaves the server for this lookup.
Existing published revisions keep the retired example until republished.

Use `{{today}}` in an author’s prompt to insert the UTC date at response time
or `{{today:America/New_York}}` for a specified IANA time zone. The value uses
ISO date format. No model or external clock service determines the date.
Participant messages and retrieved documents are not interpolated. Use an
explicit local time zone when a deadline can turn on a date boundary.


In **Rules → Start with an example**, try [Library loan periods](../examples/library-loans.yaml)
to see one question feed a three-row lookup table. Enter `DVD` to get 7 days
or `map` to try the fallback. Other options include the Chapter 93A example, the
[two-question SNAP example](../examples/ma-snap-simple-2026-10.md) or the
[full SNAP calculation](../examples/ma-snap-feel-2026-10.md).
Studio adds an editable copy to the current draft. Both SNAP examples use
fictional inputs for Massachusetts households in October 2026.

### Authoring FEEL calculations

Each question has a label for the decision table and a variable name for
formulas. Renaming a variable updates its table conditions automatically.
Edit any formulas or answers that refer to the old name.

**Lookup tables** store exact matches with a rule. Each table has a unique
name and up to 64 rows pairing unique text keys with numeric or text results.
Use `lookup("rates", period)` or provide a default as a third argument.
The FEEL worker checks literal table names and keeps the tables separate
from user-supplied facts. Tables travel with the saved rule, including
workspace exports and library copies. Public rule cards omit their contents.

Under **Calculated facts (FEEL)**, select **Add calculated fact**, give the
result a variable name and type, and write its expression. For example, if `weekly_pay` is an input,
`decimal(weekly_pay * 52 / 12, 2)` can supply a number to the decision
table. For a calendar example, a date input `event_date` plus
`duration("P2Y")` gives the date two calendar years later. Each calculation can read the confirmed input facts
and previously listed calculations. Try values in **Test this rule** to see
the calculated value and the resulting answer.

In a row answer or **Otherwise**, use `{{variable_name}}` to display a number,
text, date or yes/no value. The SNAP example uses `${{estimated_benefit}}` to
put a dollar sign before the calculated number. Studio validates names when saving and inserts values
once as plain text. Put arithmetic in **Calculated facts (FEEL)**.

AskLIT runs FEEL using [@bpmn-io/feelin](https://github.com/bpmn-io/feelin). The [Studio FEEL guide](../asklit/hosted/static/feel.html) covers
numeric and text operations, comparisons, Boolean conditions, ranges, lists,
contexts and temporal calculations. Decision rows compare numbers, text,
Booleans and dates. Other results remain typed for later expressions and
are displayed as text in the calculation trace. The worker permits simple
field names and positive literal list positions. It excludes author functions,
dynamic calls, clock calls, list comprehensions and DMN import. Unknown names are rejected; an invalid, missing or
mismatched calculation stops the check.
The underlying engine uses JavaScript numbers; use explicit `decimal(..., n)`
rounding or integer minor units where exact comparisons matter, and test
both sides of policy cutoffs.

For local hosted development, install Node.js 24 with npm. `./run_all.sh`
installs the FEEL dependencies. To run tests without starting Studio, run
`npm ci --prefix asklit/hosted/feel_runtime --ignore-scripts` first. The hosted
Dockerfile and CI install the pinned dependencies. The worker receives only a
bounded JSON request and runs without app credentials. On an uncached
`fpl` call, the worker returns the arguments to Python. The server resolves
the local table entry and reruns the calculation with that numeric result.
All passes share one two-second deadline and a per-run cache of up to four
distinct lookups. Validation and skipped branches perform no lookups.

### Approved tools and organization sharing

There are three separate paths:

| Who | What they can do |
| --- | --- |
| Deployment operator | Register and deploy a reviewed, versioned Python callable and manage organization-specific restrictions. |
| AskLIT author | Write deterministic decision tables and FEEL expressions. In **Tools → Calculations and lookups**, attach one of the packaged tools approved for their organization. |
| Participant | Supply and confirm answers to an attached check on the AskLIT they can access. They cannot supply code, select a callable, or run an unapproved tool. |

The **Tools** tab links authors to the host for new tools and approvals.
Set `ASKLIT_TOOL_REQUEST_EMAIL` to your Studio support inbox. The default
is `litlab@suffolk.edu`. Include the organization, an example request, the
required inputs and the expected output, using fictional data.

The shipped built-in checks remain separate options. New operator tools are
registered in [the source registry](../asklit/hosted/tool_registry.py);
deployment config chooses registry IDs, never modules, Python strings or
URLs. A tool should have a stable versioned key, a public question schema,
a bounded deterministic callable that validates its inputs, and tests. The
example adds calendar days to a date.
Do not register a callable that exposes credentials, performs external writes,
or relies on caller-controlled URLs. The registry runs Python with the application’s privileges. Register only reviewed deployment code.

Configure approvals using immutable organization and user IDs, not names:

```env
ASKLIT_ORG_TOOL_GRANTS='{"example-org-id":["calendar_days_v1"]}'
ASKLIT_ORG_FEEL_PUBLISHERS='{"example-org-id":["approved-author-id"]}'
```

All active workspaces, including Contributed, have approval for every
installed registry tool by default. This applies in development and production.
New tools become available when deployed. Authors choose which tools to
enable on each AskLIT. **Find local resources** requires an uploaded directory.
Address lookup still requires participant permission before sending an address.

An explicit organization entry in `ASKLIT_ORG_TOOL_GRANTS` replaces the default
list. Use `[]` to disable all registry tools for that organization. Approvals
saved in Admin take precedence over the environment, including for newly
installed tools. To revoke an approval through the environment, keep the
organization entry and remove the tool ID. Removing the entire entry restores
the default list unless Admin has a saved override.

Rule sharing uses separate permissions. The Contributed workspace has no
shared rule library. A named AskLIT owner
with an explicit publisher grant can add a new decision table to their own
organization’s library. Only organization admins can replace an existing
entry. Other authors in that organization can make independent copies;
these don't change when the library entry changes. A publisher grant
controls future publication, not copies already made.

Tools must be attached in Studio and published as part of the AskLIT
revision. The authorization is checked again when showing or running a
check. After the updated settings reach the running app, removing a tool
grant disables it even on an existing published AskLIT, without republishing
the bot. An exported workspace does not carry those attachments to a
different organization or deployment. FEEL cannot call registry tools
as subroutines. New tools collect answers in chat by default. Only add reviewed
read-only tools to `AUTOMATIC` in `chat_tools.py` after testing their input
validation and privacy requirements.

#### Review grants in the operator dashboard

Platform operators can use **Admin → Organizations → Manage organization**
to approve or revoke installed tools and to approve or revoke rule sharing
for individual ordinary members. These controls do not install or edit
Python. Only platform operators can change these approvals.

A dashboard change saves in the database. Before an organization has an
explicit dashboard tool list, its environment grant or the registry default applies. After the first
change, the dashboard list takes precedence, even when empty. For author
sharing, an explicit decision about a membership overrides the corresponding
environment grant. The defaults, overrides, and audit records are scoped to
the organization.

Tool revocation takes effect on subsequent requests without restarting.
It turns the tool off for existing published revisions but does not remove
the configured attachment. Reapproval restores it for revisions that still
have it attached. Revoking a member's rule-sharing grant prevents future
sharing; it does not remove library entries or existing imported FEEL copies.

Before rolling back to a release that does not read dashboard overrides,
reconcile its environment grants against the current approvals. An earlier
release would otherwise use its environment values and could restore a
revoked grant. Downgrading the schema drops these overrides.

### Resource, income, and ZIP tools

The [resource guide](resource-directory.md) explains the three resource tools.
`community_211_v1` selects directory links locally and searches the public Connecticut 211 form for supported topics and locations. `municipal_311_v1`
checks a fixed Open311 endpoint selected by municipality. Each worker caches up to
256 catalogs, refreshing on access in the next hourly window. Both support automatic
selection and guided questions. `resource_directory_v1` searches an organization's uploaded listings.

Platform operators can upload the public directory under **Admin → Organizations
→ Manage organization** or beside **Find local resources** in **Tools**. Start from the [sample directory](../examples/ma-public-resource-directory.csv)
and follow the [CSV and Open311 JSON instructions](resource-directory.md). Use only public
contact information. Each upload replaces the organization’s directory,
including listings used by published AskLits. The directory belongs to
the organization and stays there when authors export a workspace. Approve
the tool and upload listings to enable it. The lookup matches the city or
town and kind of help. For same-name towns in different states, include the
state consistently in the directory and search text.

The income converter multiplies a recurring payment by the number of
payments per year and divides by 12. It displays the monthly average without
passing it to a decision table.

The address lookup sends only the exact reviewed street address to
the U.S. Census Bureau, only after affirmative permission. No AI suggestion
or voice provider runs for that check. Declining in the UI sends no request.
Use USPS to confirm the suggested ZIP code for delivery. The provider is
fixed in code, requests are bounded, and timeouts give a USPS link instead
of a guess. The retired town lookup never grants access to the address lookup.
Remove `place_zip_v1` from older deployment settings. Studio ignores that
ID in old grants and drops it from drafts on save.

To run the pure lookup benchmark against 3,000 synthetic resources:
`python -m scripts.benchmark_resource_directory`.

See [hosted tool behavior and configuration](hosted-tools.md) for the calculators, court and legal lookups, Court Forms Online and printable drafts.
