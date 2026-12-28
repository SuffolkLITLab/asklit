"use strict";
const $ = (id) => document.getElementById(id);
const botId = $("public-chat").dataset.botId;
let attachments = [];
let metadata,
  accessToken = "",
  session = null,
  retry = null,
  busy = false,
  csrf = "";
// Ordinary chat recovery is limited to this tab. Server history is canonical;
// only the opaque session capability and display flags need browser storage.
let transcript = [],
  saved = true;
function chatStoreKey() {
  const params = new URLSearchParams(location.search);
  const topic = params.get("topic") ?? params.get("week");
  return "asklit-chat:" + botId + (topic ? ":" + topic : "");
}
let currentFeedback = null, reflectionPending = false;
const accessStoreKey = "asklit-access:" + botId;
function rememberAccess() {
  // Never persist passwords or organization access grants across browser sessions.
  try {
    if (accessToken) sessionStorage.setItem(accessStoreKey, accessToken);
    else sessionStorage.removeItem(accessStoreKey);
  } catch {}
}
function storedAccess() {
  try { return sessionStorage.getItem(accessStoreKey) || ""; } catch { return ""; }
}
function reflectionKey() {
  return "asklit-transcript:" + botId + ":" + $("chat-profile").value;
}
function storedReflection() {
  try {
    const key = reflectionKey();
    return JSON.parse(sessionStorage.getItem(key) || localStorage.getItem(key) || "null");
  } catch { return null; }
}
function removeReflectionStorage() {
  const key = reflectionKey();
  try { sessionStorage.removeItem(key); } catch {}
  try { localStorage.removeItem(key); } catch {}
}
function rememberReflection() {
  // Persist only the opaque capability and small display flags, never the
  // transcript or student's name. The authorized server history is canonical.
  if (!session) { removeReflectionStorage(); return; }
  const value = JSON.stringify({session, saved, count: transcript.length, remembered: $("reflection-remember").checked});
  try { sessionStorage.setItem(reflectionKey(), value); } catch {}
  try {
    if ($("reflection-remember").checked) localStorage.setItem(reflectionKey(), value);
    else localStorage.removeItem(reflectionKey());
  } catch {}
}
let feedbackGeneration = 0;
function reflectionFeedback(feedback) {
  const generation = ++feedbackGeneration;
  currentFeedback = feedback || null;
  $("reflection-feedback-panel").hidden = !feedback;
  const label = feedback?.available
    ? (feedback.complete ? "Looks complete" : "Keep developing your response") : feedback?.pending ? "Preparing feedback…" : "Feedback unavailable";
  $("reflection-feedback-status").textContent = feedback?.available ? label : "";
  $("reflection-feedback-summary").textContent = "Advisory feedback" + (feedback ? " · " + label : "");
  if (!feedback) $("reflection-feedback-panel").open = false;
  $("reflection-feedback-rationale").textContent = feedback?.rationale || "";
  $("reflection-feedback-followup").textContent = feedback?.suggested_followup || "";
  if (feedback?.pending && session) {
    // This is independent of the chat busy state and the PDF button.
    const {id, token} = session;
    const messageCount = transcript.length;
    const valid = () => feedbackGeneration === generation && session?.id === id && transcript.length === messageCount;
    (async () => {
      for (let attempt = 0; attempt < 15 && valid(); attempt++) {
        await new Promise(resolve => setTimeout(resolve, 2000));
        if (!valid()) return;
        try {
          const result = await request(`/api/public/conversations/${id}/history?full=true`, "GET", undefined, token);
          if (!valid() || result.messages.length !== messageCount) return;
          if (!result.participant_feedback?.pending) {
            reflectionFeedback(result.participant_feedback || null);
            return;
          }
        } catch (error) {
          if (!valid()) return;
          if (error.status === 403 || error.status === 404) return reflectionFeedback(null);
        }
      }
      if (valid()) {
        $("reflection-feedback-summary").textContent = "Advisory feedback · Still preparing";
        $("reflection-feedback-rationale").textContent =
          "Advisory feedback is taking longer than usual. Your discussion is available; refresh later for feedback.";
      }
    })();
  }
}
function renderTopicDetails() {
  const active = !!metadata?.transcript_download_enabled;
  const selected = metadata.profiles.find(p => p.key === $("chat-profile").value);
  $("topic-intro").hidden = !(selected?.details?.question || selected?.details?.readings?.length);
  $("topic-title").textContent = selected?.label || "Topic";
  $("topic-question-text").textContent = selected?.details?.question || "";
  $("transcript-resume-options").hidden = !active;
  $("chat-download").textContent = "Download transcript (PDF)";
  $("topic-title").hidden = active && !$("chat-profile-label").hidden;
  $("public-chat").classList.toggle("discussion-layout", active);
  $("chat-question").placeholder = active ? "Share your thoughts…" : "";
  if (active) {
    $("student-instructions").open = false;
    $("conversation-secondary-actions").append($("chat-clear"));
  } else {
    $("chat-send").querySelector(".actions").append($("chat-clear"));
  }
  if (!metadata?.participant_feedback_enabled) reflectionFeedback(null);
  $("reflection-retention").textContent = "Use only on a private browser. Discussions expire after " +
    metadata.retention_days + " days. Download the transcript before leaving.";
  const list = $("topic-readings");
  list.replaceChildren();
  for (const reading of selected?.details?.readings || []) {
    try {
      const url = new URL(reading.url);
      if (!["https:", "http:"].includes(url.protocol)) continue;
      const li = document.createElement("li"), link = document.createElement("a");
      link.href = url.href; link.textContent = reading.label;
      link.target = "_blank"; link.rel = "noopener noreferrer";
      li.append(link); list.append(li);
    } catch {}
  }
  const instructions = $("student-instructions");
  const resources = $("topic-resource-list");
  resources.hidden = !list.children.length;
  if (active) {
    // Keep the selected prompt visible; put supporting context together in
    // one disclosure, without losing the original course instructions.
    $("topic-intro").after(instructions);
    instructions.append(resources);
    const hasQuestion = !!selected?.details?.question;
    if (hasQuestion) instructions.append($("chat-opening"));
    else $("guided-privacy").before($("chat-opening"));
    instructions.hidden = !metadata.student_instructions && !list.children.length &&
      !(hasQuestion && metadata.welcome);
    $("student-instructions-summary").textContent = list.children.length ? "Instructions and reading links" : "Instructions";
    $("topic-intro").hidden = !hasQuestion;
  } else {
    $("chat-content").prepend(instructions, $("chat-opening"));
    $("topic-intro").append(resources);
    instructions.hidden = !metadata.student_instructions;
    $("student-instructions-summary").textContent = "Instructions";
  }
  if (active) {
    $("chat-voice-toggle").hidden = true;
    $("chat-voice-panel").hidden = true;
    $("chat-download").disabled = busy || reflectionPending || transcript.length < 2;
  }
}
async function restoreReflection() {
  reflectionPending = false;
  const value = storedReflection();
  if (!value?.session?.id || !value.session.token) return;
  session = value.session;
  saved = value.saved === true;
  $("reflection-remember").checked = value.remembered === true;
  setBusy(true);
  try {
    const path = `/api/public/conversations/${session.id}/history`;
    let result = await request(path, "GET", undefined, session.token);
    for (let i = 0; result.pending && i < 15; i++) {
      $("chat-status").textContent = "Your reply is being prepared…";
      await new Promise(resolve => setTimeout(resolve, 1000));
      result = await request(path, "GET", undefined, session.token);
    }
    if (!result.transcript_download_enabled || result.bot_id !== botId || result.profile !== $("chat-profile").value)
      throw Object.assign(new Error("This saved conversation does not match the week."), {status: 404});
    transcript = result.messages.map(m => ({role: m.role, text: m.content, sources: m.sources || []}));
    if (value.count !== transcript.length) saved = false;
    const log = $("chat-messages");
    log.setAttribute("aria-busy", "true");
    log.replaceChildren();
    for (const m of transcript) append(m.role, m.text, m.sources);
    log.removeAttribute("aria-busy");
    reflectionFeedback(transcript.length ? result.participant_feedback : null);
    reflectionPending = result.pending;
    $("chat-status").textContent = result.pending ? "A reply is still in progress. Reload shortly before downloading." : "";
    if (result.pending) {
      setBusy(false);
      $("chat-download").disabled = true;
      return;
    }
    rememberReflection();
  } catch (e) {
    if ([403, 404].includes(e.status)) {
      removeReflectionStorage();
      session = null;
      transcript = [];
      $("chat-status").textContent = "The saved discussion is no longer available. Start a new one.";
    } else {
      reflectionPending = true;
      report(e);
      $("chat-status").textContent = "Could not restore the conversation. Reload to try again.";
    }
  } finally {
    setBusy(false);
  }
}
async function downloadTranscript() {
  if (busy || reflectionPending || !session || transcript.length < 2) return;
  setBusy(true);
  try {
    const blob = await request(`/api/public/conversations/${session.id}/transcript-pdf`,
      "POST", {student_name: $("reflection-student-name").value}, session.token, false, true);
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url; a.download = "transcript-" + $("chat-profile").value + ".pdf";
    document.body.append(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 60000);
    // Browser download is initiated after the full authorized PDF arrives.
    saved = true; persist();
    $("chat-status").textContent = "PDF download started. Check the downloaded file.";
  } catch (e) {
    report(e);
    $("conversation-options").open = true;
    $("chat-status").textContent = "If the download is unavailable, use Print / save as PDF instead.";
  }
  finally { setBusy(false); }
}
$("reflection-remember").addEventListener("change", rememberReflection);

function persist() {
  if (metadata?.transcript_download_enabled) return rememberReflection();
  try {
    sessionStorage.setItem(chatStoreKey(), JSON.stringify({
      session, saved, count: transcript.length, profile: $("chat-profile").value,
    }));
  } catch {}
}
function remember(question, result) {
  transcript.push({ role: "user", text: question });
  // A restored question has no active form to receive the next answer.
  const text = result.guided_check || result.tool_picker
    ? "Guided check started. Open Tools and rules to start a new check."
    : result.answer;
  transcript.push({ role: "assistant", text, sources: result.sources || [],
    tool_title: result.tool_title, tool_links: result.tool_links, tool_used: result.tool_used });
  saved = false;
  $("chat-download").disabled = $("chat-print").disabled = busy || reflectionPending || transcript.length < 2;
  if (metadata?.participant_feedback_enabled) reflectionFeedback(result.participant_feedback || null);
  persist();
}
function forgetTranscript() {
  transcript = []; reflectionPending = false; reflectionFeedback(null);
  saved = true;
  $("chat-download").disabled = $("chat-print").disabled = true;
  $("print-transcript").replaceChildren();
  if (metadata?.transcript_download_enabled) { removeReflectionStorage(); reflectionFeedback(null); }
  else try { sessionStorage.removeItem(chatStoreKey()); } catch {}
}
async function restore() {
  if (metadata?.transcript_download_enabled) return restoreReflection();
  let value;
  try { value = JSON.parse(sessionStorage.getItem(chatStoreKey()) || "null"); } catch {}
  if (!value?.session?.id || !value.session.token) return;
  if ([...$("chat-profile").options].some(o => o.value === value.profile)) {
    $("chat-profile").value = value.profile;
    renderTopicDetails();
    renderStarters();
  }
  session = value.session;
  saved = value.saved === true;
  reflectionPending = false;
  setBusy(true);
  try {
    const path = `/api/public/conversations/${session.id}/history?full=true`;
    let result = await request(path, "GET", undefined, session.token);
    for (let i = 0; result.pending && i < 15; i++) {
      $("chat-status").textContent = "Your reply is being prepared…";
      await new Promise(resolve => setTimeout(resolve, 1000));
      result = await request(path, "GET", undefined, session.token);
    }
    if (result.bot_id !== botId || result.profile !== $("chat-profile").value)
      throw Object.assign(new Error("This saved conversation does not match this topic."), {status: 404});
    // Older browser caches included the transcript; use only matching legacy
    // presentation fields, never unverified text or hidden citations.
    const old = Array.isArray(value.messages) ? value.messages : [];
    transcript = result.messages.map((m, i) => {
      const cached = old[i];
      const matching = cached?.role === m.role && cached?.text === m.content;
      return {role: m.role, text: m.guided_check_started
        ? "Guided check started. Open Tools and rules to start a new check." : m.content,
        sources: m.sources?.length ? m.sources : metadata.show_citations !== false && matching ? cached.sources || [] : [],
        tool_title: m.tool_title ?? (matching ? cached.tool_title : undefined),
        tool_links: m.tool_links ?? (matching ? cached.tool_links : undefined),
        tool_used: m.tool_used ?? (matching ? cached.tool_used : undefined)};
    });
    if (metadata?.participant_feedback_enabled) reflectionFeedback(result.participant_feedback);
    const log = $("chat-messages");
    log.setAttribute("aria-busy", "true");
    log.replaceChildren();
    for (const m of transcript)
      AskLitChecks.showTool(append(m.role, m.text, m.sources), {...m, answer: m.text}, $("public-rule-check"));
    log.removeAttribute("aria-busy");
    // The browser might have reloaded before receiving the last response.
    if (transcript.length !== (value.count ?? old.length)) saved = false;
    reflectionPending = !!result.pending;
    $("chat-download").disabled = reflectionPending || !transcript.length;
    if (metadata.uploads?.enabled) {
      attachments = await request(`/api/public/conversations/${session.id}/attachments`, "GET", undefined, session.token);
      renderFiles();
    }
    $("chat-status").textContent = result.pending ? "A reply is still in progress. Reload shortly to recover it." :
      session.revision_id !== metadata.rule_snapshot && metadata.rule_checks?.length
        ? "This conversation uses an earlier version. Choose Clear conversation to chat with the updated tools and rules." : "";
    persist();
  } catch (e) {
    if ([403, 404].includes(e.status)) {
      session = null;
      forgetTranscript();
      $("chat-messages").replaceChildren();
      attachments = [];
      $("chat-status").textContent = "The saved conversation is no longer available. Start a new one.";
    } else {
      // Keep the capability but prevent a new turn until history is verified.
      reflectionPending = true;
      report(e);
      $("chat-status").textContent = "Could not restore the conversation. Reload to try again.";
    }
  } finally { setBusy(false); }
}
function buildPrintable() {
  if ($("print-document")) return;
  const root = $("print-transcript");
  const add = (tag, text, className) => {
    const el = document.createElement(tag);
    el.textContent = text;
    if (className) el.className = className;
    root.append(el);
    return el;
  };
  root.replaceChildren();
  if (!transcript.length) return;
  add("h1", metadata.title);
  add("p", "Organization: " + metadata.organization.name + " · AskLit ID: " + metadata.id);
  add("p", "Saved " + new Date().toLocaleString());
  const name = $("reflection-student-name").value.trim();
  if (name) add("p", "Participant: " + name);
  add("p", "This AskLit uses AI and can make mistakes. Check important information.", "print-note");
  for (const m of transcript) {
    const block = document.createElement("div");
    block.className = "print-message";
    const who = document.createElement("strong");
    who.textContent = m.role === "user" ? "You" : "AskLit";
    const body = document.createElement("p");
    body.textContent = m.text;
    block.append(who, body);
    AskLitChecks.showTool(block, m);
    const sources = metadata.show_citations === false ? [] : m.sources || [];
    if (sources.length) {
      const list = document.createElement("p");
      list.className = "print-sources";
      list.textContent = "Sources: " + sources.map(x => AskLitSources.label(x) + (AskLitSources.resourceUrl(x.url) ? ` — ${AskLitSources.resourceUrl(x.url)}` : "")).join("; ");
      block.append(list);
    }
    root.append(block);
  }
  if (metadata?.participant_feedback_enabled && currentFeedback) {
    add("h2", "Advisory feedback");
    add("p", currentFeedback.rationale || "");
    if (currentFeedback.suggested_followup) add("p", currentFeedback.suggested_followup);
  }
}
$("chat-download").onclick = downloadTranscript;
$("chat-print").onclick = () => { if (transcript.length && !busy && !reflectionPending) window.print(); };
// Also covers Ctrl+P / the browser's Print menu. The browser cannot tell us
// whether the PDF was actually saved or the dialog cancelled.
window.addEventListener("beforeprint", buildPrintable);
window.addEventListener("afterprint", () => {
  if ($("print-document")) return;
  if (transcript.length) { saved = true; persist(); }
  $("print-transcript").replaceChildren();
});
window.addEventListener("beforeunload", event => {
  if (transcript.length && !saved) {
    event.preventDefault();
    event.returnValue = "";
  }
});
async function request(
  path,
  method = "GET",
  body,
  token = "",
  authenticated = false,
  asBlob = false,
  playback = null,
) {
  const response = await fetch(path, {
    method,
    credentials: authenticated ? "same-origin" : "omit",
    headers: {
      ...(body && !(body instanceof FormData) ? { "Content-Type": "application/json" } : {}),
      ...(playback ? { Accept: "application/x-ndjson" } : {}),
      ...(token ? { Authorization: "Bearer " + token } : {}),
      ...(authenticated && csrf ? { "X-CSRF-Token": csrf } : {}),
    },
    body: body instanceof FormData ? body : body ? JSON.stringify(body) : undefined,
  });
  if (playback && response.ok && response.headers.get("content-type")?.includes("application/x-ndjson"))
    return AskLitVoice.readVoiceStream(response, playback);
  const value = response.ok && asBlob ? null : await response.json().catch(() => ({}));
  if (!response.ok) {
    const error = new Error(
      typeof value.detail === "string"
        ? value.detail
        : "The request could not be completed.",
    );
    error.status = response.status;
    error.code = value.code;
    throw error;
  }
  return asBlob ? response.blob() : value;
}
const ASKLIT_OVERVIEW_URL = "https://assemblyline.suffolklitlab.org/docs/asklits/overview/";
function renderFooter(container, text) {
  const value = text || "";
  const match = value.match(/Made with AskLit/i);
  if (!match) {
    container.textContent = value;
    return;
  }
  const index = match.index;
  const link = document.createElement("a");
  link.href = ASKLIT_OVERVIEW_URL;
  link.target = "_blank";
  link.rel = "noopener noreferrer";
  link.textContent = match[0];
  container.replaceChildren(
    document.createTextNode(value.slice(0, index)),
    link,
    document.createTextNode(value.slice(index + match[0].length)),
  );
}
function showMetadata(data) {
  metadata = data;
  $("instructor-access").hidden = !data.instructor_notes_available;
  $("instructor-text").textContent = "";
  $("instructor-result").hidden = true;
  $("chat-title").textContent = data.title;
  document.title = data.title + " · AskLit";
  $("chat-publisher").textContent = "Organization: " + data.organization.name;
  $("chat-identifier").textContent = "AskLit ID: " + data.id;
  $("chat-report").href = "mailto:litlab@suffolk.edu?subject=" + encodeURIComponent("Report AskLit " + data.id);
  $("chat-status").textContent = "";
  $("unlock").hidden = !(data.locked && data.access_mode === "password");
  $("org-unlock").hidden = !(
    data.locked && data.access_mode === "organization"
  );
  $("chat-content").hidden = data.locked;
  $("guided-privacy").hidden = !data.rule_checks?.length;
  AskLitChecks.mount($("public-rule-check"), data.rule_checks || [], data.rule_snapshot,
    (body) => request(`/api/public/bots/${botId}/rule-check`, "POST", body, accessToken),
    String(data.rule_snapshot) + ":" + accessToken,
    data.voice?.enabled !== false && data.voice?.browser !== false &&
      data.voice?.listen_mode !== "service" && data.voice?.speak_mode !== "service"
      ? {lang: () => $("chat-voice-lang").value, beforeStart: () => chatVoice.stop()}
      : null);
  if (data.locked) return;
  $("student-instructions").hidden = !data.student_instructions;
  $("student-instructions").open = !data.transcript_download_enabled;
  $("student-instructions-text").textContent = data.student_instructions || "";
  $("chat-opening").textContent = data.welcome;
  renderFooter($("chat-footer"), data.footer);
  $("chat-profile").replaceChildren();
  for (const profile of data.profiles) {
    const option = document.createElement("option");
    option.value = profile.key;
    option.textContent = profile.label;
    $("chat-profile").append(option);
  }
  {
    const params = new URLSearchParams(location.search);
    const week = params.get("topic") ?? params.get("week");
    if (week !== null) {
      if (!data.profiles.some(p => p.key === week)) {
        $("chat-content").hidden = true;
        $("chat-status").textContent = "This topic is not available. Check the link.";
        return;
      }
      $("chat-profile").value = week;
    }
  }
  $("chat-profile-label").hidden = data.profiles.length < 2;
  $("chat-attach").hidden = !data.uploads?.enabled;
  $("chat-upload-note").hidden = !data.uploads?.enabled;
  $("chat-file").accept = data.uploads?.extensions.join(",") || "";
  chatVoice.setPolicy(data.voice || { browser: true, paid: false });
  renderTopicDetails();
  renderStarters();
  if (!transcript.length) restore();
}
function renderStarters() {
  $("chat-starters").replaceChildren();
  const profile = metadata.profiles.find(
    (p) => p.key === $("chat-profile").value,
  );
  for (const text of profile?.conversation_starters || []) {
    const b = document.createElement("button");
    b.type = "button";
    b.className = "secondary";
    b.textContent = text;
    b.onclick = () => {
      $("chat-question").value = text;
      $("chat-question").focus();
    };
    $("chat-starters").append(b);
  }
}
function report(error) {
  $("chat-error").textContent = error.message;
}
async function unlock(password, organization = false) {
  const result = await request(
    `/api/public/bots/${botId}/access`,
    "POST",
    { password },
    "",
    organization,
  );
  accessToken = result.token;
  rememberAccess();
  $("chat-password").value = "";
  $("chat-error").textContent = "";
  showMetadata(result.metadata);
  const origin = $("public-chat").dataset.opener;
  if (organization && origin && window.opener) {
    window.opener.postMessage(
      { type: "asklit-access", botId, token: accessToken },
      origin,
    );
    window.close();
  }
}
$("unlock").onsubmit = async (event) => {
  event.preventDefault();
  const button = event.submitter;
  button.disabled = true;
  try {
    await unlock($("chat-password").value);
  } catch (e) {
    report(e);
  } finally {
    button.disabled = false;
  }
};
$("org-continue").onclick = async () => {
  $("org-continue").disabled = true;
  try {
    await unlock("", true);
  } catch (e) {
    report(e);
  } finally {
    $("org-continue").disabled = false;
  }
};
function append(role, text, sources = []) {
  const div = document.createElement("div");
  div.className = "message " + role;
  div.textContent = text;
  const referenceGroup = document.createElement("details");
  const referenceSummary = document.createElement("summary");referenceSummary.textContent = "Sources";referenceGroup.append(referenceSummary);
  for (const source of metadata?.show_citations === false ? [] : sources) {
    referenceGroup.append(AskLitSources.details(source));
  }
  if(referenceGroup.children.length > 1) div.append(referenceGroup);
  $("chat-messages").append(div);
  div.scrollIntoView({ block: "nearest" });
  return div;
}
function setBusy(value) {
  busy = value;
  chatVoice.setBusy(value);
  $("chat-send").elements.checklist.disabled = value;
  for (const id of ["chat-submit", "chat-attach", "chat-file"]) $(id).disabled = value || reflectionPending;
  $("chat-clear").disabled = value;
  $("chat-profile").disabled = value || (!!session && !metadata?.transcript_download_enabled);
  $("chat-download").disabled = $("chat-print").disabled = value || reflectionPending || transcript.length < 2;
  renderFiles();
}
async function sendMessage(event, audio, live, spokenText) {
  AskLitChecks.stop($("public-rule-check"));
  event.preventDefault();
  if (busy || reflectionPending) return;
  const checklist = event.submitter?.name === "checklist";
  const question = checklist ? event.submitter.textContent : audio || live ? "" : (spokenText ?? $("chat-question").value).trim();
  if (!question && !audio && !live) return;
  if (!audio && !live) {
    const toolReply = AskLitChecks.reply($("public-rule-check"), $("chat-question"), spokenText);
    if (toolReply) {
      const answer = await toolReply;
      if (answer !== AskLitChecks.continueChat) {
        if (answer) await chatVoice.guidedReply(answer, spokenText !== undefined);
        return;
      }
    }
  }
  if (!live) chatVoice.wait();
  setBusy(true);
  $("chat-error").textContent = "";
  let pending;
  try {
    if (!session)
      session = await request(
        `/api/public/bots/${botId}/conversations`,
        "POST",
        { profile: $("chat-profile").value, access_token: accessToken },
      );
    persist();
    if (metadata.uploads?.enabled) {
      attachments = await request(`/api/public/conversations/${session.id}/attachments`, "GET", undefined, session.token);
      renderFiles();
    }
    const paused_rule = AskLitChecks.pausedRule($("public-rule-check"));
    retry = live ? { request_id: crypto.randomUUID() } :
      retry?.message === question && retry.voice_input === audio && retry.paused_rule === paused_rule
        ? retry
        : { message: question, paused_rule, request_id: crypto.randomUUID(), voice: !!audio, voice_input: audio };
    if (!chatVoice.isActive()) pending = append("assistant", "Thinking…");
    const path = `/api/public/conversations/${session.id}/messages`;
    const result = live ? await live.request(path, retry, {token: session.token}) : await request(
      path,
      "POST",
      retry,
      session.token, false, false, audio ? chatVoice.streamPlayback() : null,
    );
    pending?.remove();
    pending = null;
    append("user", result.voice_question || question);
    const reply = append("assistant", result.answer, result.sources);
    AskLitChecks.showTool(reply, result, $("public-rule-check"));
    remember(result.voice_question || question, result);
    chatVoice.setAnswer(result.answer, retry.request_id, result.sources, result.voice_audio);
    retry = null;
    if (!checklist && spokenText === undefined && !audio && !live) $("chat-question").value = "";
    await chatVoice.reply(result.answer, result.sources, result.voice_audio);
  } catch (e) {
    if (live) retry = null;
    if (e.name === "AbortError") return;
    if ((audio || live) && chatVoice.fallback(e)) { retry = null; return; }
    if (audio || live) chatVoice.reportFailure("turn", e);
    chatVoice.stop((audio || live) ? e.message : "");
    if (e.status && !["turn_pending", "conversation_busy"].includes(e.code))
      retry = null;
    if ((e.status === 403 && !e.code?.startsWith("voice_")) || e.status === 404) {
      session = null;
      forgetTranscript();
      $("chat-messages").replaceChildren();
      chatVoice.setAnswer("", "");
      attachments = [];
      renderFiles();
      accessToken = ""; rememberAccess();
      try {
        showMetadata(await request(`/api/public/bots/${botId}`));
      } catch {}
    }
    report(e);
  } finally {
    pending?.remove();
    setBusy(false);
  }
};
$("chat-send").onsubmit = e => sendMessage(e);
$("chat-voice-toggle").addEventListener("click", () => AskLitChecks.stop($("public-rule-check")), true);
$("chat-clear").onclick = async () => {
  if (busy) return;
  if (transcript.length && !saved &&
      !confirm("You may not have saved this conversation as a PDF. Clear it anyway?")) return;
  chatVoice.stop();
  AskLitChecks.reset($("public-rule-check"));
  $("chat-status").textContent = "";
  try {
    if (session)
      await request(
        `/api/public/conversations/${session.id}`,
        "DELETE",
        undefined,
        session.token,
      );
    session = null;
    retry = null;
    attachments = [];
    forgetTranscript();
    renderFiles();
    $("chat-messages").replaceChildren();
    chatVoice.setAnswer("");
    $("chat-error").textContent = "";
    $("chat-profile").disabled = false;
  } catch (e) {
    if (e.status === 404) {
      session = null;
      retry = null;
      attachments = [];
      forgetTranscript();
      renderFiles();
      $("chat-messages").replaceChildren();
    chatVoice.setAnswer("");
      $("chat-profile").disabled = false;
    } else report(e);
  }
};
$("chat-profile").onchange = async () => {
  chatVoice.stop();
  renderStarters();
  renderTopicDetails();
  if (!metadata?.transcript_download_enabled) {
    if (new URLSearchParams(location.search).has("topic") || new URLSearchParams(location.search).has("week")) {
      const url = new URL(location.href);
      url.searchParams.delete("week");
      url.searchParams.set("topic", $("chat-profile").value);
      history.replaceState(null, "", url);
      transcript = []; session = null; retry = null; saved = true; reflectionPending = false;
      $("chat-messages").replaceChildren(); reflectionFeedback(null);
      await restore();
    }
    return;
  }
  const url = new URL(location.href);
  url.searchParams.delete("week");
  url.searchParams.set("topic", $("chat-profile").value);
  history.replaceState(null, "", url);
  $("conversation-options").open = false;
  // Changing weeks never clears the previous saved conversation.
  transcript = []; session = null; retry = null; saved = true; reflectionPending = false;
  $("chat-messages").replaceChildren(); reflectionFeedback(null);
  $("chat-status").textContent = "";
  renderTopicDetails();
  await restoreReflection();
};
async function voiceSession() {
  if (!session) {
    const previous = busy; setBusy(true);
    try { session = await request(`/api/public/bots/${botId}/conversations`, "POST",
      { profile: $("chat-profile").value, access_token: accessToken }); persist(); }
    finally { setBusy(previous); }
  }
  return session;
}
async function paidVoiceRequest(path, body, token, asBlob = false) {
  const previous = busy;
  setBusy(true);
  try { return await request(path, "POST", body, token, false, asBlob); }
  finally { setBusy(previous); }
}
const chatVoice = mountVoicePanel("chat", {
  reportDiagnostic: body => request(`/api/public/bots/${botId}/voice/diagnostics`, "POST", body, accessToken),
  opening: () => transcript.length ? "" : metadata?.welcome || "",
  getOpening: signal => AskLitVoice.fetchVoiceOpening(`/api/public/bots/${botId}/voice/opening`,
    { credentials: "omit", headers: accessToken ? { Authorization: "Bearer " + accessToken } : {} }, signal),
  getPolicy: async () => {
    if (session) return request(`/api/public/conversations/${session.id}/voice`, "GET", undefined, session.token);
    const data = await request(`/api/public/bots/${botId}`, "GET", undefined, accessToken);
    if (data.locked) throw new Error("Unlock this AskLit before using voice.");
    return data.voice || { browser: true, paid: false };
  },
  onLive: turn => sendMessage({ preventDefault() {} }, null, turn),
  onAudio: audio => sendMessage({ preventDefault() {} }, audio),
  onTranscript: text => sendMessage({ preventDefault() {} }, null, null, text),
  transcribe: async audio => {
    const current = await voiceSession();
    const body = new FormData(); body.append("file", audio, "recording.wav");
    const result = await paidVoiceRequest(`/api/public/conversations/${current.id}/transcribe`, body, current.token);
    return result.text;
  },
  synthesize: async (text, requestId) => {
    const current = await voiceSession();
    return paidVoiceRequest(`/api/public/conversations/${current.id}/speech`, { request_id: requestId }, current.token, true);
  },
  onError: text => report(new Error(text)),
});
(async () => {
  try {
    accessToken = storedAccess();
    const initial = await request(`/api/public/bots/${botId}`, "GET", undefined, accessToken);
    if (initial.locked) { accessToken = ""; rememberAccess(); }
    showMetadata(initial);
    if (metadata.locked && metadata.access_mode === "organization") {
      try {
        const me = await request("/api/me", "GET", undefined, "", true);
        csrf = me.csrf;
        $("org-continue").hidden = false;
        const origin = $("public-chat").dataset.opener;
        $("org-continue").textContent = origin
          ? `Continue to ${new URL(origin).host}`
          : "Open AskLit";
      } catch {}
    }
  } catch (e) {
    $("chat-status").textContent = "";
    report(e);
  }
})();

$("chat-question").addEventListener("keydown", (event) => {
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing &&
      event.keyCode !== 229 && !event.currentTarget.value.includes("\n")) {
    event.preventDefault();
    const button = $("chat-send").querySelector(".send-arrow");
    if (!event.repeat && !button.disabled) $("chat-send").requestSubmit(button);
  }
});

function renderFiles() {
  $("chat-files").replaceChildren();
  for (const file of attachments) {
    const chip = document.createElement("span");
    chip.className = "attachment";
    chip.append(document.createTextNode(file.filename + " "));
    const remove = document.createElement("button");
    remove.type = "button";
    remove.className = "quiet";
    remove.textContent = "×";
    remove.setAttribute("aria-label", "Remove " + file.filename);
    remove.disabled = busy;
    remove.onclick = async () => {
      if (busy || !session) return;
      setBusy(true);
      try {
        await request(`/api/public/conversations/${session.id}/attachments/${file.id}`, "DELETE", undefined, session.token);
        attachments = attachments.filter(a => a.id !== file.id);
        retry = null;
      } catch (e) { report(e); }
      finally { setBusy(false); }
    };
    chip.append(remove);
    $("chat-files").append(chip);
  }
}
$("chat-attach").onclick = () => $("chat-file").click();
$("chat-file").onchange = async () => {
  const file = $("chat-file").files[0];
  $("chat-file").value = "";
  if (!file || busy) return;
  chatVoice.stop();
  if (file.size > metadata.uploads.max_bytes || attachments.length >= metadata.uploads.max_files) {
    report(new Error("Choose a file under 5 MB, with at most three files per conversation."));
    return;
  }
  setBusy(true);
  $("chat-error").textContent = "";
  $("chat-status").textContent = "Reading file…";
  try {
    if (!session) session = await request(`/api/public/bots/${botId}/conversations`, "POST",
      {profile: $("chat-profile").value, access_token: accessToken});
    persist();
    const body = new FormData();
    body.append("file", file);
    try {
      await request(`/api/public/conversations/${session.id}/attachments`, "POST", body, session.token);
    } finally {
      // Reconcile a lost response without uploading a duplicate.
      attachments = await request(`/api/public/conversations/${session.id}/attachments`, "GET", undefined, session.token);
    }
    retry = null;
  } catch (e) {
    if ([403, 404].includes(e.status)) {
      session = null; forgetTranscript(); $("chat-messages").replaceChildren(); accessToken = ""; rememberAccess(); attachments = [];
      try { showMetadata(await request(`/api/public/bots/${botId}`)); } catch {}
    }
    report(e);
  } finally {
    $("chat-status").textContent = "";
    setBusy(false);
  }
};

$("instructor-unlock").onsubmit = async event => {
  event.preventDefault();const button=event.submitter;button.disabled=true;
  try {
    const response=await fetch(`/api/public/bots/${encodeURIComponent(botId)}/instructor-notes`,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({password:$("instructor-password").value}),credentials:"omit"});
    const value=await response.json();if(!response.ok)throw new Error(value.detail || "Cannot open instructor notes.");
    $("instructor-text").textContent=value.notes;$("instructor-result").hidden=false;$("instructor-error").textContent="";
  } catch(error){$("instructor-error").textContent=error.message;} finally {$("instructor-password").value="";button.disabled=false;}
};
$("instructor-hide").onclick=()=>{$("instructor-text").textContent="";$("instructor-result").hidden=true;$("instructor-access").open=false;};
