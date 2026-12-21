# Embed AskLIT text chat

For Docassemble, install [docassemble.AskLIT](https://github.com/SuffolkLITLab/docassemble-AskLIT).
Other sites can serve a pinned copy of `asklit/hosted/static/asklit-widget.js`
and initialize it after the document body loads. Use HTTPS or localhost. Add
the embedding page’s exact origin to the hosted server’s comma-separated
`ASKLIT_CORS_ORIGINS`. Allow that server in the page’s connect-src policy.
The widget uses a shadow root with an inline stylesheet.

```html
<script src="/assets/asklit-widget.js"></script>
<script>
  const chat = AskLIT.mount({
    baseUrl: "https://asklit.suffolklitlab.org",
    botId: "YOUR_PUBLIC_BOT_ID",
    context: { question: "Who will be the guardian?" }
  });
  // On navigation, pause while the next snapshot loads.
  chat.pause();
  chat.setContext({
    interview: "Estate planning",
    question_id: "trustee",
    question: "Who would you like to name as trustee?",
    fields: [{ label: "Name", type: "text" }],
    answers: { Guardian: "Jim" }
  });
</script>
```

Use a published public bot. An optional `profile` selects a published prompt.
This widget supports text and source links. It does not implement unlock flows,
voice, uploads or interactive rule cards. Choose a bot designed for text Q&A.
Call `setContext(null)` for a screen without context, `open()` and `close()`
to change visibility, or `destroy()` when leaving the host session.

To defer loading session credentials and screen data until the first click,
call `AskLIT.launcher(async () => { const options = await loadOptions(); AskLIT.mount(options).open(); })`
with your own `loadOptions` function. The launcher disappears when the callback
succeeds and offers a retry on failure. Its `destroy()` method removes the button.

## Sharing and persistence

Users can chat without checking the sharing box. The default `consent: "opt-in"`
starts unchecked. Setting `consent: "notice"` starts checked. Only pass details
you are willing to share, including any names interpolated in screen text.
Settings and user consent apply to future messages. Clearing deletes the
conversation on AskLIT and resets the sharing choice.

Under “Sharing details, terms & privacy”, the widget links to `/terms` and `/privacy` on the AskLIT origin. It tells
users that AskLIT does not use messages or shared details to train AI and
does not keep a separate copy of the screen details. Before embedding a
custom deployment, check that its data practices match this disclosure.

By default the conversation lives in memory on this page. To resume, provide
an async `saveSession(value)` callback and pass the saved value back as
`session` on mount. Save only for the same user, host session, API origin,
bot, profile and consent mode. Before the first message or on expiry the value
can contain just the sharing choice, e.g. `{"share":false}`. An active
conversation also includes its ID and **secret bearer token**. Delete the mapping on null. Never put this
value in URLs, analytics or logs. The widget fetches history on opening.
Reloaded history contains text only. Multiple tabs do not synchronize live.

## Public API

`POST /api/public/conversations/{id}/messages` accepts an optional `context`
on text requests. See `ChatContext` in [schemas.py](../asklit/hosted/schemas.py)
for field limits. The serialized context including defaults is capped at 12,000
characters. Send strings for answer values. Reusing a request ID with different
context returns 409. Omit context for the existing behavior.

The server includes the screen question in document retrieval. It passes the
snapshot to the model as untrusted user data for this turn only. Author guidance
is a hint, never a privileged instruction. Keep trusted rules in the published
bot prompt. The snapshot is excluded from saved chat history, but users and
model replies may quote it. Review the retention policies of your AskLIT host
and model providers before processing personal information.

`GET /api/public/conversations/{id}/history` returns `bot_id` and `messages`
(role and content). It requires the same Authorization bearer capability as
sending a message and checks expiry and current bot access.
