/* Same-origin editor. All generated text uses textContent, never innerHTML. */
"use strict";
const $ = (id) => document.getElementById(id);
let me,
  bot,
  profileIndex = 0,
  history = [],
  previewAttachments = [],
  previewUploadBusy = false,
  previewGeneration = 0,
  draftDocuments = [],
  dirty = false,
  editGeneration = 0,
  polling,
  resourcesKey = "",
  jobBusy = false;
const lines = (value) =>
  value
    .split("\n")
    .map((x) => x.trim())
    .filter(Boolean);
let noticeTimer;
function notice(text, error = false, persistent = false) {
  clearTimeout(noticeTimer);
  $("notice").textContent = text;
  $("notice").className = error ? "error" : "";
  if (text && !error && !persistent)
    noticeTimer = setTimeout(() => notice(""), 4500);
}
function el(tag, text, cls) {
  const e = document.createElement(tag);
  if (text !== undefined) e.textContent = text;
  if (cls) e.className = cls;
  return e;
}
function action(text, fn, cls = "secondary") {
  const b = el("button", text, cls);
  b.type = "button";
  b.onclick = () => perform(b, fn);
  return b;
}
async function perform(button, fn) {
  if (button) button.disabled = true;
  try {
    await fn();
  } catch (e) {
    notice(e.message, true);
  } finally {
    if (button) button.disabled = false;
    if (bot) {
      updateRunButton();
      $("export-bundle").disabled = jobBusy;
    }
  }
}
async function api(path, method = "GET", data, asBlob = false, playback = null) {
  const headers = {};
  if (playback) headers.Accept = "application/x-ndjson";
  if (me) headers["X-CSRF-Token"] = me.csrf;
  if (data !== undefined && !(data instanceof FormData))
    headers["Content-Type"] = "application/json";
  const r = await fetch("/api" + path, {
    method,
    headers,
    body:
      data === undefined
        ? undefined
        : data instanceof FormData
          ? data
          : JSON.stringify(data),
  });
  if (!r.ok) {
    let code;
    let message = `Request failed (${r.status}).`;
    try {
      const body = await r.json();
      code = body.code;
      message =
        typeof body.detail === "string"
          ? body.detail
          : JSON.stringify(body.detail);
    } catch {}
    const error = new Error(message);
    error.code = code;
    error.status = r.status;
    throw error;
  }
  if (playback && r.headers.get("content-type")?.includes("application/x-ndjson"))
    return AskLitVoice.readVoiceStream(r, playback);
  if (asBlob) return r.blob();
  return r.headers.get("content-type")?.includes("application/json")
    ? r.json()
    : null;
}
function show(section) {
  if (section !== "editor") { previewVoice.stop(); AskLitChecks.stop($("preview-rule-check")); }
  notice("");
  document.querySelectorAll(".menu").forEach((menu) => (menu.open = false));
  for (const id of ["login", "invitation", "approval", "service-admin", "dashboard", "organization", "editor"])
    $(id).hidden = id !== section;
}
function markDirty() {
  editGeneration++;
  dirty = true;
  $("save-status").textContent = "Unsaved changes";
}
window.addEventListener("beforeunload", (e) => {
  if (dirty) {
    e.preventDefault();
    e.returnValue = "";
  }
});
function option(select, value, text) {
  const o = el("option", text);
  o.value = value;
  select.append(o);
}
function bind(id, fn) {
  $(id).onclick = (e) => perform(e.currentTarget, fn);
}
function transcriptDownloadEnabled() { return $("transcript-download-enabled").checked; }
function topicLink() {
  if (!bot || !sharing?.url || sharing.bot_id && sharing.bot_id !== bot.id) return "";
  const url = new URL(sharing.url);
  url.searchParams.set("topic", $("profile-key").value);
  return url.toString();
}
function renderTopicLink() {
  const key = $("profile-key").value;
  const defaultKey = bot?.config?.default_profile || bot?.config?.profiles?.[0]?.key;
  const listed = bot?.config?.visible_profiles || [];
  const visible = key === defaultKey || ($("multiple-prompts").checked && (!listed.length || listed.includes(key)));
  const link = visible && bot?.published_id && topicLink();
  $("topic-link").hidden = !link;
  $("topic-url").textContent = link || "";
}
function renderTopicEditor() {
  const a = bot.config.topic_details?.[bot.config.profiles[profileIndex].key] || {};
  $("topic-question").value = a.question || "";
  $("topic-readings").value = (a.readings || []).map(r => r.label + " | " + r.url).join("\n");
  renderTopicLink();
}
function syncTranscriptOptions() {
  const active = transcriptDownloadEnabled();
  $("author-file-options").hidden = active;
  $("author-tool-options").hidden = active;
  authorVoicePanel.hidden = active;
  $("export-bundle").hidden = active || !!$("participant-feedback-rubric").value.trim();
  for (const name of ["tools", "rules"]) syncFeatureTab(name);
  renderTopicLink();
}
$("transcript-download-enabled").addEventListener("change", () => {
  syncTranscriptOptions();
  markDirty();
});
$("copy-topic-link").addEventListener("click", async () => {
  const link = topicLink();
  if (link) { await navigator.clipboard.writeText(link); notice("Direct link copied."); }
});
function readProfile() {
  if (!bot) return;
  const p = bot.config.profiles[profileIndex];
  const oldKey = p.key;
  bot.config.topic_details ||= {};
  const question = $("topic-question").value;
  const resourceLines = lines($("topic-readings").value);
  if (question || resourceLines.length) {
    bot.config.topic_details[oldKey] = {
      question,
      readings: resourceLines.map(line => {
        const sep = line.lastIndexOf("|");
        const url = (sep < 0 ? line : line.slice(sep+1)).trim();
        return {label: (sep < 0 ? line : line.slice(0, sep)).trim() || url, url};
      }),
    };
  } else delete bot.config.topic_details[oldKey];
  if (oldKey !== $("profile-key").value && bot.config.topic_details[oldKey]) {
    bot.config.topic_details[$("profile-key").value] = bot.config.topic_details[oldKey];
    delete bot.config.topic_details[oldKey];
  }
  if (oldKey !== $("profile-key").value) {
    for (const id of ["evaluation-prompts", "evaluation-sources"]) {
      $(id)
        .querySelectorAll("input")
        .forEach((input) => {
          if (input.value === oldKey) input.value = $("profile-key").value;
        });
    }
    bot.config.evaluation = readEvaluation();
    if (bot.config.default_profile === oldKey)
      bot.config.default_profile = $("profile-key").value;
    if (Array.isArray(bot.config.visible_profiles))
      bot.config.visible_profiles = bot.config.visible_profiles.map((k) =>
        k === oldKey ? $("profile-key").value : k,
      );
  }
  Object.assign(p, {
    key: $("profile-key").value,
    label: $("profile-label").value,
    knowledgebase: $("profile-kb").value,
    prompt: $("prompt").value,
    conversation_starters: lines($("starters").value),
    connected_files: selectedFiles(),
    files_enabled: $("all-files").checked || selectedFiles().length > 0,
  });
  if (oldKey !== p.key && typeof renderAppearancePrompts === "function")
    renderAppearancePrompts();
  renderTopicLink();
}
function renderProfile() {
  const p = bot.config.profiles[profileIndex];
  $("profile").replaceChildren();
  bot.config.profiles.forEach((p, i) => option($("profile"), i, p.label));
  $("profile").value = String(profileIndex);
  for (const [id, key] of [
    ["profile-key", "key"],
    ["profile-label", "label"],
    ["profile-kb", "knowledgebase"],
    ["prompt", "prompt"],
  ])
    $(id).value = p[key];
  $("starters").value = p.conversation_starters.join("\n");
  renderTopicEditor();
  renderConnectedFiles();
  $("upload-kb").value = p.knowledgebase;
  $("preview-profile").textContent = p.label;
  renderPreviewIntro();
  knowledgeHint();
}
function selectedFiles() {
  return $("all-files").checked ? [] :
    [...$("connected-files").querySelectorAll("input:checked")].map((input) => input.value);
}
function renderConnectedFiles() {
  const p = bot.config.profiles[profileIndex];
  const all = p.files_enabled !== false && !p.connected_files.length;
  $("all-files").checked = all;
  const docs = draftDocuments.filter((d) => d.knowledgebase === $("profile-kb").value);
  const available = new Set(docs.map((d) => d.filename));
  const names = [...new Set([...available, ...p.connected_files])].sort();
  $("connected-files").replaceChildren();
  for (const name of names) {
    const label = el("label", undefined, "file-choice");
    const input = el("input");
    input.type = "checkbox";
    input.value = name;
    input.checked = all ? available.has(name) : p.connected_files.includes(name);
    input.addEventListener("change", () => {
      $("all-files").checked = false;
      readProfile();
      knowledgeHint();
      markDirty();
    });
    const doc = docs.find((item) => item.filename === name);
    const title = doc ? sourceDetails(doc).title : "";
    label.append(input, el("span", (title ? `${title} (${name})` : name) + (available.has(name) ? "" : " (missing — uncheck to exclude)")));
    $("connected-files").append(label);
  }
  if (!names.length) $("connected-files").append(el("p", "No uploaded files in this knowledge base.", "muted"));
  knowledgeHint();
}
function knowledgeHint() {
  const files = selectedFiles();
  const docs = draftDocuments.filter(
    (d) => d.status === "ready" &&
      d.knowledgebase === $("profile-kb").value &&
      ($("all-files").checked || files.includes(d.filename)),
  );
  $("knowledge-hint").textContent = docs.length
    ? `${docs.length} document${docs.length === 1 ? "" : "s"} connected`
    : "No documents connected";
}
$("profile-kb").addEventListener("input", () => {
  $("upload-kb").value = $("profile-kb").value;
  readProfile();
  renderConnectedFiles();
});
$("all-files").addEventListener("change", () => {
  const p = bot.config.profiles[profileIndex];
  p.connected_files = [];
  p.files_enabled = $("all-files").checked;
  renderConnectedFiles();
  markDirty();
});
const authorVoicePanel = $("voice-enabled").closest("fieldset");
const voicePanelTemplate = authorVoicePanel.cloneNode(true);
voicePanelTemplate.querySelector("#clear-voice-cache")?.remove();
let readAuthorVoice, setAuthorVoicePolicy, syncPreviewVoicePolicy;
function readVisibleProfiles() {
  if (!$("multiple-prompts").checked) {
    return (bot.config.visible_profiles || []).filter((k) =>
      bot.config.profiles.some((p) => p.key === k),
    );
  }
  return [
    ...new Set([
      $("default-profile").value,
      ...[...$("visible-profiles").querySelectorAll("input:checked")].map(
        (input) => input.value,
      ),
    ]),
  ];
}
function renderAppearancePrompts() {
  if (!bot || !bot.config.profiles.length) return;
  const profiles = bot.config.profiles;
  const defaultKey = profiles.some((p) => p.key === bot.config.default_profile)
    ? bot.config.default_profile
    : profiles[0].key;
  bot.config.default_profile = defaultKey;
  $("default-profile").replaceChildren();
  profiles.forEach((p) => option($("default-profile"), p.key, p.label));
  $("default-profile").value = defaultKey;
  const multiple = $("multiple-prompts").checked;
  $("visible-profiles-group").hidden = !multiple;
  const existingVisible = (bot.config.visible_profiles || []).filter((k) =>
    profiles.some((p) => p.key === k),
  );
  const selectedKeys = existingVisible.length
    ? [...new Set([defaultKey, ...existingVisible])]
    : multiple
      ? profiles.map((p) => p.key)
      : [defaultKey];
  if (multiple && !existingVisible.length) {
    bot.config.visible_profiles = [...selectedKeys];
  }
  const selectedSet = new Set(selectedKeys);
  $("visible-profiles").replaceChildren();
  for (const p of profiles) {
    const label = el("label", undefined, "file-choice");
    const input = el("input");
    input.type = "checkbox";
    input.value = p.key;
    const isDefault = p.key === defaultKey;
    input.checked = isDefault || selectedSet.has(p.key);
    input.disabled = isDefault;
    input.addEventListener("change", () => {
      bot.config.visible_profiles = readVisibleProfiles();
      markDirty();
    });
    label.append(input, el("span", isDefault ? `${p.label} (default)` : p.label));
    $("visible-profiles").append(label);
  }
  if (multiple && profiles.length < 2) {
    $("visible-profiles").append(
      el("p", "Add another prompt in Instructions (prompts) to offer multiple choices.", "muted"),
    );
  }
}
$("default-profile").addEventListener("change", () => {
  if (!bot) return;
  bot.config.default_profile = $("default-profile").value;
  if ($("multiple-prompts").checked) {
    const existing = bot.config.visible_profiles || [];
    if (!existing.includes(bot.config.default_profile)) {
      bot.config.visible_profiles = [bot.config.default_profile, ...existing];
    }
  }
  renderAppearancePrompts();
  markDirty();
});
$("multiple-prompts").addEventListener("change", () => {
  if (!bot) return;
  bot.config.multiple_prompts = $("multiple-prompts").checked;
  if (bot.config.multiple_prompts && !(bot.config.visible_profiles || []).length) {
    bot.config.visible_profiles = bot.config.profiles.map((p) => p.key);
  }
  renderAppearancePrompts();
  markDirty();
});
$("uploads-enabled").addEventListener("change", () => {
  $("upload-prompt-group").hidden = !$("uploads-enabled").checked;
});
function updateToolSummary() {
  const count = $("tab-tools").querySelectorAll('.tool-option > label > input:checked').length;
  $("tools-count").textContent = count === 1 ? "1 tool selected" : count + " tools selected";
  const rules = bot.config.rules?.length || 0;
  $("open-tools").textContent = count ? `Manage tools (${count})` : "Set up tools";
  $("open-rules").textContent = rules ? `Manage rules (${rules})` : "Set up rules";
}
$("tab-tools").addEventListener("change", (event) => {
  if (event.target.type !== "checkbox") return;
  updateToolSummary();
  markDirty();
});
$("insert-today-token").onclick = () => {
  const prompt = $("prompt");
  prompt.setRangeText("{{today}}", prompt.selectionStart, prompt.selectionEnd, "end");
  markDirty();
  prompt.focus();
};
function renderDirectory(item, checkbox, directory) {
  const orgId = bot.org_id;
  item.append($("directory-template").content.cloneNode(true));
  const download = item.querySelector(".directory-download");
  const source = item.querySelector(".directory-json");
  const base = "/api/operator/organizations/" + encodeURIComponent(orgId) + "/resource-directory";
  download.href = base + ".csv";
  source.href = base + ".json";
  item.querySelector(".directory-template-link").href =
    "data:text/csv;charset=utf-8," + encodeURIComponent(directory.headers.join(",") + "\n");
  function update(count, categories = directory.categories, open311 = directory.open311) {
    directory.open311 = open311;
    source.hidden = !open311;
    directory.count = count;
    directory.categories = categories;
    const labels = categories.slice(0, 10).map(([, label]) => label);
    const extra = categories.length - labels.length;
    item.querySelector(".directory-categories").textContent = count
      ? "Current categories include " + labels.join(", ") + (extra ? " and " + extra + " more." : ".") : "";
    checkbox.disabled = !count;
    download.hidden = !count;
    item.querySelector(".directory-count").textContent = directory.organization + " · " +
      (count ? count + (count === 1 ? " public listing" : " public listings") : "Upload a CSV or Open311 JSON to enable this tool.");
  }
  update(directory.count);
  if (!me.platform_admin) return;
  item.querySelector(".directory-contact").hidden = true;
  const controls = item.querySelector(".directory-operator");
  controls.hidden = false;
  const converter = controls.querySelector(".open311-import");
  const upload = converter.querySelector(".upload-json");
  upload.onclick = () => uploadDirectory(orgId, directory.organization,
    converter.querySelector('input[type="file"]'), upload, converter.querySelector('[role="status"]'),
    () => item.isConnected, update, {
      town: converter.querySelector(".open311-town").value.trim(),
      website: converter.querySelector(".open311-url").value.trim(),
    });
  converter.querySelector(".secondary").onclick = async () => {
    const status = converter.querySelector('[role="status"]');
    const file = converter.querySelector('input[type="file"]').files[0];
    try {
      if (!file || file.size > 2 * 1024 * 1024) throw new Error("Choose a JSON file up to 2 MB.");
      const csv = window.AskLitOpen311(await file.text(), converter.querySelector(".open311-town").value,
        converter.querySelector(".open311-url").value, directory.headers);
      if (!item.isConnected) return;
      const link = el("a");
      link.href = URL.createObjectURL(new Blob([csv], {type: "text/csv;charset=utf-8"}));
      link.download = "open311-resources.csv";
      link.click();
      setTimeout(() => URL.revokeObjectURL(link.href), 1000);
      status.textContent = "Review the CSV before uploading. The live directory is unchanged.";
    } catch (error) {
      status.textContent = error.message;
    }
  };
  controls.querySelector("button").onclick = () =>
    uploadDirectory(orgId, directory.organization, controls.querySelector("input"),
      controls.querySelector("button"), controls.querySelector('[role="status"]'),
      () => item.isConnected, update);
}

function renderApprovedTools() {
  const available = [...(bot.available_tools || [])];
  const directory = bot.resource_directory;
  const selected = new Set(bot.config.registered_tools || []);
  const revoked = [...selected].some((key) => !available.some((tool) => tool.key === key));
  if (directory && !directory.count) available.push(directory.tool);
  const list = $("approved-tool-choices");
  list.replaceChildren();
  $("approved-tools").hidden = !bot.supports_tool_grants;
  $("tool-availability").textContent = available.length
    ? "Choose which tools this AskLit can use in chat."
    : "Ask your platform administrator to enable calculators or lookups for your organization.";
  $("approved-tools-revoked").hidden = !revoked;
  available.forEach((tool, i) => {
    const input = el("input");
    input.type = "checkbox";
    input.value = tool.key;
    input.checked = selected.has(tool.key) && (tool.key !== directory?.tool.key || !!directory.count);
    const description = el("p", tool.description, "muted");
    description.id = "approved-tool-description-" + i;
    input.setAttribute("aria-describedby", description.id);
    const choice = el("label", undefined, "choice");
    choice.append(input, el("span", tool.title));
    const item = el("div", undefined, "tool-option");
    item.append(choice, description);
    if (tool.key === directory?.tool.key) renderDirectory(item, input, directory);
    list.append(item);
  });
  updateToolSummary();
}
function readConfig() {
  readProfile();
  Object.assign(bot.config, {
    ...readAuthorVoice(),
    transcript_download_enabled: transcriptDownloadEnabled(),
    participant_feedback_rubric: $("participant-feedback-rubric").value,
    default_profile: $("default-profile").value,
    multiple_prompts: $("multiple-prompts").checked,
    visible_profiles: readVisibleProfiles(),
    show_citations: $("show-citations").checked,
    student_instructions: $("student-instructions").value,
    title: $("title").value,
    welcome: $("welcome").value,
    description: $("description").value,
    footer: $("footer").value,
    model_preset: $("model").value,
    top_k: Number($("top-k").value),
    tools_enabled: $("tools-enabled").checked,
    rules_enabled: $("rules-enabled").checked,
    uploads_enabled: $("uploads-enabled").checked,
    built_in_checks: [
      $("builtin-poverty").checked && "federal_poverty_guideline",
    ].filter(Boolean),
    registered_tools: [...$("approved-tool-choices").querySelectorAll("input:checked")]
      .map((input) => input.value),
    upload_prompt: $("upload-prompt").value,
    rubrics: lines($("rubrics").value),
    evaluation: readEvaluation(),
  });
}
function revealInvalid(input) {
  const tab = input.closest(".tab");
  if (tab?.hidden) selectTab(tab.id.replace("tab-", ""), true);
  for (
    let parent = input.parentElement;
    parent;
    parent = parent.parentElement
  ) {
    if (parent.tagName === "DETAILS") parent.open = true;
  }
}
$("editor").addEventListener(
  "invalid",
  (event) => revealInvalid(event.target),
  true,
);
async function save() {
  const invalid = [
    ...document.querySelectorAll(
      "#editor input, #editor textarea, #editor select",
    ),
  ].find(
    (input) =>
      ![
        "question",
        "upload-file",
        "knowledge-folder",
        "upload-kb",
        "workspace-import",
        "owner-id",
      ].includes(input.id) &&
      !input.id.startsWith("sharing-") &&
      !input.id.startsWith("password-") &&
      !input.closest("#preview-rule-check, .tool-form") &&
      !input.validity.valid,
  );
  if (invalid) {
    revealInvalid(invalid);
    invalid.reportValidity();
    throw new Error("Check the highlighted field.");
  }
  readConfig();
  const draft = bot, generation = editGeneration;
  const saved = await api(`/bots/${bot.id}`, "PUT", {
    version: bot.version,
    config: bot.config,
    instructor_notes: $("instructor-notes").value,
    instructor_shared: $("instructor-shared").checked,
    instructor_password: $("instructor-password").value || null,
  });
  if (bot !== draft) throw new Error("The workspace changed while saving.");
  if (generation !== editGeneration) {
    bot.version = saved.version;
    throw new Error("Earlier edits saved. Save again to include your latest changes.");
  }
  bot = saved;
  renderApprovedTools();
  $("instructor-password").value = "";
  dirty = false;
  $("bot-heading").textContent = bot.title;
  $("integration-bot-id").textContent = bot.id;
  $("save-status").textContent = "Saved";
  if (!$("tab-rules").hidden) renderRules();
  mountPreviewRuleChecks();
  renderEvaluationOptions();
  renderAppearancePrompts();
  $("preview-attach").hidden = !bot.config.uploads_enabled;
  if (!bot.config.uploads_enabled) {
    previewAttachments = [];
    renderPreviewFiles();
  }
  updateRunButton();
  const voicePolicy = await api(`/bots/${bot.id}/voice`);
  setAuthorVoicePolicy?.(voicePolicy);
  previewVoice.setPolicy(voicePolicy);
}
async function dashboard() {
  clearInterval(polling);
  bot = null;
  dirty = false;
  if (!me.author_approved) { show("approval"); return; }
  updateGalleryNav($("org").value);
  show("dashboard");
  prepareVoiceKeys("personal-voice-keys", "me");
  const bots = await api("/bots");
  const org = $("org").value;
  $("org-usage").replaceChildren();
  $("bots").replaceChildren();
  for (const b of bots.filter((b) => b.org_id === org)) {
    const card = action("", () => openBot(b.id), "card");
    card.append(
      el("h2", b.title),
      el("p", b.published_id ? "Published" : "Draft", "muted"),
    );
    $("bots").append(card);
  }
  if (!$("bots").children.length)
    $("bots").append(el("p", "Your first AskLit starts here."));
  const workspace = me.organizations.find(o => o.id === org);
  $("manage-org").hidden = !workspace || workspace.role === "member";
  $("edit-gallery").hidden = $("manage-org").hidden;
  $("workspace-gallery").replaceChildren();
  if (workspace) renderGalleryLink($("workspace-gallery"), workspace);
}
function updateGalleryNav(orgId) {
  const workspace = me.organizations.find(o => o.id === orgId);
  const link = $("nav-gallery");
  link.href = workspace?.gallery_enabled ? workspace.gallery_url : "/gallery";
  link.textContent = workspace && !workspace.gallery_enabled ? "Public galleries" : "Gallery";
}
function renderGalleryLink(container, workspace) {
  container.append(el("strong", workspace.gallery_name + (workspace.gallery_enabled ? " · Gallery on · " : " · Gallery off · ")));
  const link = el(workspace.gallery_enabled ? "a" : "span", workspace.gallery_url);
  if (workspace.gallery_enabled) link.href = workspace.gallery_url;
  container.append(link);
}
bind("edit-gallery", async () => {
  $("gallery-settings").open = true;
  await organization();
});
async function refreshMe() {
  const selected = $("org").value;
  me = await api("/me");
  $("approval-galleries").replaceChildren();
  if (!me.author_approved) for (const workspace of me.organizations) {
    const status = el("p");
    renderGalleryLink(status, workspace);
    $("approval-galleries").append(status);
  }
  $("operator").hidden = !me.platform_admin;
  $("hosting-approvals").hidden = $("account-status-filter").hidden = !me.approval_required;
  $("change-password").hidden = !me.local_account;
  for (const id of ["find-org", "approval-find-org"]) $(id).hidden = !me.can_request_membership;
  $("new-org").hidden = me.local_account;
  $("new-bot").disabled = !me.organizations.length;
  $("archived-workspace-notice").hidden = !!me.organizations.length || !me.archived_organizations?.length;
  $("identity").textContent = me.name;
  $("logout").hidden = false;
  $("org").replaceChildren();
  me.organizations.forEach((o) => option($("org"), o.id, o.name));
  if (me.organizations.some((o) => o.id === selected))
    $("org").value = selected;
  updateGalleryNav(bot?.org_id || $("org").value);
}
function availableModels() {
  const e = bot?.config?.evaluation || {};
  return [...new Set([...me.models, bot?.config?.model_preset, ...(e.models || []), e.judge_model])]
    .filter(key => key && (me.models.includes(key) || me.model_labels?.[key]));
}
function configureVoicePanel(panel, item) {
  const config = item.config;
  const controls = {};
  for (const node of panel.querySelectorAll("[id]")) {
    controls[node.id] = node;
    if (panel !== authorVoicePanel) node.removeAttribute("id");
  }
  const field = key => controls["voice-" + key];
  const modes = [...panel.querySelectorAll('input[type="radio"]')];
  let mixed = !config.voice_mode && !config.voice_model &&
    (config.voice_listen || "browser") !== (config.voice_speak || "browser");
  const initialMode = config.voice_mode || (config.voice_model ? "voice-to-voice" :
    [config.voice_listen, config.voice_speak].includes("service") ? "stt-llm-tts" : "browser");
  for (const radio of modes) {
    if (panel !== authorVoicePanel) radio.name = "admin-voice-mode-" + item.id;
    radio.checked = radio.value === initialMode;
    radio.onclick = () => { mixed = false; update(); };
  }
  const mode = () => modes.find(radio => radio.checked).value;
  field("enabled").checked = config.voice_enabled !== false;
  field("thinking").checked = !!config.voice_extended_thinking;
  field("model").value = config.voice_model || "";
  field("persona").value = config.voice_persona || "neutral";
  for (const key of ["funding", "listen-provider", "speak-provider"])
    field(key).value = config["voice_" + key.replace("-", "_")] || "default";

  function previewPolicy() {
    if (!policy) return null;
    const enabled = field("enabled").checked;
    const selected = mode();
    const live = selected === "voice-to-voice";
    const model = live ? field("model").value || null : null;
    const source = field("funding").value;
    const allowed = policy.pilot_choices[source] || [];
    const unavailable = enabled && (
      (selected === "stt-llm-tts" && !policy.paid) ||
      (live && (!model || !allowed.includes(model)))
    );
    return {
      ...policy,
      enabled,
      mode: mixed ? policy.mode : selected,
      voice_model: enabled ? model : null,
      voice_unavailable: unavailable,
      persona: field("persona").value,
      listen_mode: mixed ? policy.listen_mode : live ? "voice-to-voice" : selected === "stt-llm-tts" && policy.paid_stt ? "service" : "browser",
      speak_mode: mixed ? policy.speak_mode : live ? "voice-to-voice" : selected === "stt-llm-tts" && policy.paid_tts ? "service" : "browser",
    };
  }
  function syncPreviewSelect() {
    const select = $("preview-voice-mode");
    const enabled = field("enabled").checked;
    const selected = mode();
    const source = field("funding").value;
    const allowed = policy?.pilot_choices[source] || [];
    for (const opt of select.options) {
      if (opt.value === "stt-llm-tts") opt.disabled = !policy?.paid;
      else if (opt.value.startsWith("voice:"))
        opt.disabled = !allowed.includes(opt.value.slice(6));
    }
    const liveValue = field("model").value ? "voice:" + field("model").value : "";
    const hasLiveOption = liveValue && Array.from(select.options).some(opt => opt.value === liveValue);
    select.value = !enabled ? "off"
      : mixed ? "legacy"
      : selected === "voice-to-voice" ? (hasLiveOption ? liveValue : "")
      : selected;
  }
  let policy;
  function update() {
    field("settings-body").hidden = !field("enabled").checked;
    field("legacy-mix").hidden = !mixed;
    field("pipeline-options").hidden = mode() !== "stt-llm-tts";
    field("live-options").hidden = mode() !== "voice-to-voice";
    field("thinking-label").hidden = field("model").value !== "gemini-3.8-live";
    const source = field("funding").value;
    const allowed = policy?.pilot_choices[source] || [];
    for (const opt of field("model").options) opt.disabled = !!opt.value && !allowed.includes(opt.value);
    field("service-status").hidden = !policy || policy.paid;
    const hostedBilling = source === "default" && !policy?.organization_voice_billing;
    const paidBlocked = !!policy && hostedBilling && policy.paid_voice_enabled === false;
    field("live-status").hidden = !paidBlocked;
    if (panel === authorVoicePanel) syncPreviewSelect();
    if (!policy) return;
    const payer = source === "creator" ? "the AskLit owner's account" :
      source === "organization" || policy.organization_voice_billing ? "the organization's account" : "AskLit hosting";
    field("billing-status").textContent = field("model").value && !allowed.includes(field("model").value)
      ? "This model is unavailable with this billing source. Check the provider key and organization settings."
      : paidBlocked
        ? ""
        : !field("model").value && !allowed.length
          ? "No voice models are available with this billing source. Check the provider key and organization settings."
          : `Voice calls are billed to ${payer}.`;
    for (const direction of ["listen", "speak"]) {
      const select = field(direction + "-provider");
      for (const opt of select.options)
        opt.disabled = opt.value !== "default" && !policy.providers[direction].includes(opt.value) && opt.value !== select.value;
    }
  }
  panel.onchange = update;
  update();
  // Admins may open one draft in a long list. Load that AskLit's choices on demand.
  const loadPolicy = async () => {
    try {
      const result = await api(`/bots/${item.id}/voice`);
      if (panel.onchange !== update) return;
      policy = result;
      update();
    } catch {
      if (panel.onchange === update) field("billing-status").textContent = "Could not load voice models. Reopen the settings to retry.";
    }
  };
  if (panel === authorVoicePanel) {
    $("preview-voice-mode").onchange = () => {
      const choice = $("preview-voice-mode").value;
      if (!choice || choice === "legacy") return;
      previewVoice.stop();
      mixed = false;
      if (choice === "off") {
        field("enabled").checked = false;
      } else {
        field("enabled").checked = true;
        const nextMode = choice.startsWith("voice:") ? "voice-to-voice" : choice;
        for (const radio of modes) radio.checked = radio.value === nextMode;
        if (choice.startsWith("voice:")) field("model").value = choice.slice(6);
      }
      update();
      const nextPolicy = previewPolicy();
      if (nextPolicy) previewVoice.setPolicy(nextPolicy);
      markDirty();
    };
    setAuthorVoicePolicy = (nextPolicy, failed = false) => {
      if (panel.onchange !== update) return;
      if (failed) {
        field("billing-status").textContent = "Could not load voice models. Reopen the settings to retry.";
        return;
      }
      policy = nextPolicy;
      update();
    };
    syncPreviewVoicePolicy = () => {
      const nextPolicy = previewPolicy();
      if (nextPolicy) previewVoice.setPolicy(nextPolicy);
    };
  } else {
    const details = panel.closest("details");
    details.addEventListener("toggle", () => { if (details.open && !policy) void loadPolicy(); });
  }
  return () => {
    const selected = mode();
    const live = selected === "voice-to-voice";
    if (live && !field("model").value && field("enabled").checked)
      throw new Error("Select a voice model for voice-to-voice mode.");
    const method = selected === "stt-llm-tts" ? "service" : "browser";
    return {
      voice_enabled: field("enabled").checked, voice_mode: mixed ? null : selected,
      voice_listen: mixed ? config.voice_listen : method, voice_speak: mixed ? config.voice_speak : method,
      voice_model: live ? field("model").value || null : null, voice_funding: field("funding").value,
      voice_extended_thinking: live && field("model").value === "gemini-3.8-live" && field("thinking").checked,
      voice_persona: field("persona").value, voice_listen_provider: field("listen-provider").value,
      voice_speak_provider: field("speak-provider").value
    };
  };
}
$("model").addEventListener("change", () => {
  $("preview-model").value = $("model").value;
});
$("preview-model").addEventListener("change", () => {
  $("model").value = $("preview-model").value;
  markDirty();
});
async function openBot(id) {
  $("open-asklit").hidden = true;
  $("open-asklit").removeAttribute("href");
  if (dirty && !confirm("Leave this draft without saving your changes?"))
    return;
  clearInterval(polling);
  bot = await api(`/bots/${id}`);
  $("knowledge-folder").value = "";
  $("knowledge-folder-plan").replaceChildren();
  $("knowledge-folder-status").textContent = "";
  $("knowledge-folder-upload").disabled = true;
  sharing = null;
  $("transcript-download-enabled").checked = !!bot.config.transcript_download_enabled;
  $("participant-feedback-rubric").value = bot.config.participant_feedback_rubric || "";
  $("tools-enabled").checked = bot.config.tools_enabled ??
    Boolean(bot.config.built_in_checks?.length || bot.config.registered_tools?.length);
  $("rules-enabled").checked = bot.config.rules_enabled ?? Boolean(bot.config.rules?.length);
  for (const name of ["tools", "rules"]) syncFeatureTab(name);
  $("shared-rules").open = false;
  // Clear validation state from the previous workspace before the first save.
  $("rule-editor").replaceChildren();
  $("rule-library").replaceChildren();
  $("builtin-poverty").checked = bot.config.built_in_checks?.includes("federal_poverty_guideline") ?? false;
  renderApprovedTools();
  mountPreviewRuleChecks();
  updateGalleryNav(bot.org_id);
  profileIndex = Math.max(
    0,
    bot.config.profiles.findIndex((p) => p.key === bot.config.default_profile),
  );
  resourcesKey = "";
  jobBusy = false;
  history = [];
  previewGeneration++;
  previewVoice.stop();
  previewVoice.setAnswer("");
  previewAttachments = [];
  renderPreviewFiles();
  dirty = false;
  AskLitChecks.clearTurns($("preview-rule-check"));
  $("transcript").replaceChildren();
  renderPreviewIntro();
  $("evaluation-results").replaceChildren();
  delete $("evaluation-results").dataset.job;
  $("bot-heading").textContent = bot.title;
  $("integration-bot-id").textContent = bot.id;
  $("save-status").textContent = "Saved";
  for (const id of ["title", "description", "welcome", "footer"])
    $(id).value = bot.config[id] || "";
  for (const select of [$("model"), $("preview-model")]) {
    select.replaceChildren();
    availableModels().forEach((m) => option(select, m, me.model_labels?.[m] || m));
    select.value = bot.config.model_preset;
  }
  $("show-citations").checked = bot.config.show_citations !== false;
  readAuthorVoice = configureVoicePanel(authorVoicePanel, bot);
  $("student-instructions").value = bot.config.student_instructions || "";
  $("instructor-notes").value = bot.instructor_notes || "";
  $("instructor-shared").checked = !!bot.instructor_shared;
  $("instructor-password").value = "";
  $("top-k").value = bot.config.top_k;
  $("uploads-enabled").checked = !!bot.config.uploads_enabled;
  $("upload-prompt-group").hidden = !$("uploads-enabled").checked;
  $("upload-prompt").value = bot.config.upload_prompt || "";
  $("preview-attach").hidden = !bot.config.uploads_enabled;
  $("rubrics").value = bot.config.rubrics.join("\n");
  $("workspace-download").href = `/api/bots/${bot.id}/workspace`;
  $("owner-id").value = "";
  $("multiple-prompts").checked =
    bot.config.multiple_prompts ?? bot.config.profiles.length > 1;
  renderProfile();
  syncTranscriptOptions();
  renderAppearancePrompts();
  renderScenarios();
  show("editor");
  selectTab("knowledge");
  await refreshResources();
  await loadSharing();
  try {
    const voicePolicy = await api(`/bots/${bot.id}/voice`);
    setAuthorVoicePolicy?.(voicePolicy);
    previewVoice.setPolicy(voicePolicy);
  } catch {
    setAuthorVoicePolicy?.(null, true);
    previewVoice.setPolicy({ browser: true, paid: false });
  }
  polling = setInterval(
    () => refreshResources().catch((e) => notice(e.message, true)),
    4000,
  );
}
function syncFeatureTab(name) {
  const enabled = !transcriptDownloadEnabled() && $(name + "-enabled").checked;
  document.querySelector(`[data-tab="${name}"]`).hidden = !enabled;
  $("open-" + name).hidden = !enabled;
  $("feature-model-note").hidden = !$("tools-enabled").checked && !$("rules-enabled").checked;
}
for (const name of ["tools", "rules"]) {
  $(name + "-enabled").onchange = () => syncFeatureTab(name);
  $("open-" + name).onclick = () => {
    selectTab(name);
    document.querySelector(`[data-tab="${name}"]`).focus();
  };
}

function selectTab(tab, keepEditor = false) {
  if (tab !== "chat") { previewVoice.stop(); AskLitChecks.stop($("preview-rule-check")); }
  else {
    renderPreviewIntro();
    syncPreviewVoicePolicy?.();
  }
  if (tab === "appearance") {
    readProfile();
    renderAppearancePrompts();
  }
  notice("");
  document
    .querySelectorAll(".tab")
    .forEach((e) => (e.hidden = e.id !== "tab-" + tab));
  document
    .querySelectorAll("[data-tab]")
    .forEach((e) =>
      e.setAttribute("aria-current", String(e.dataset.tab === tab)),
    );
  if (tab === "rules" && !keepEditor) renderRules();
  if (tab === "prompt") updateToolSummary();
}
document
  .querySelectorAll("[data-tab]")
  .forEach((e) => (e.onclick = () => selectTab(e.dataset.tab)));
document.querySelectorAll(".back").forEach(
  (e) =>
    (e.onclick = () =>
      perform(e, async () => {
        if (!dirty || confirm("Leave without saving?")) await dashboard();
      })),
);
document
  .querySelectorAll("#editor input, #editor textarea, #editor select")
  .forEach((e) =>
    e.addEventListener("input", () => {
      if (
        !e.id.startsWith("sharing-") &&
        !e.id.startsWith("password-") &&
        ![
          "generation-profile",
          "generation-model",
          "generation-count",
          "scenario-import",
          "profile",
          "question",
          "upload-file",
          "knowledge-folder",
          "upload-kb",
          "workspace-import",
          "owner-id",
        ].includes(e.id)
      )
        markDirty();
    }),
  );
$("profile").onchange = () => {
  readProfile();
  profileIndex = Number($("profile").value);
  renderProfile();
  history = [];
  previewGeneration++;
  previewVoice.stop();
  previewVoice.setAnswer("");
  previewAttachments = [];
  renderPreviewFiles();
  AskLitChecks.clearTurns($("preview-rule-check"));
  $("transcript").replaceChildren();
  renderPreviewIntro();
};
bind("save", save);
let nameOperation,
  nameBusy = false;
function nameDialog({
  title,
  submit,
  value = "",
  pattern = "",
  hint = "",
  onSubmit,
}) {
  $("name-dialog-title").textContent = title;
  $("name-submit").textContent = submit;
  $("name-input").value = value;
  $("name-input").setCustomValidity("");
  if (pattern) $("name-input").setAttribute("pattern", pattern);
  else $("name-input").removeAttribute("pattern");
  $("name-hint").textContent = hint;
  $("name-hint").hidden = !hint;
  $("name-error").hidden = true;
  nameOperation = onSubmit;
  $("name-dialog").showModal();
  $("name-input").focus();
  $("name-input").select();
}
$("name-input").oninput = () => {
  $("name-input").setCustomValidity("");
  $("name-error").hidden = true;
};
$("name-cancel").onclick = () => $("name-dialog").close();
$("name-dialog").addEventListener("cancel", (event) => {
  if (nameBusy) event.preventDefault();
});
$("name-form").onsubmit = async (event) => {
  event.preventDefault();
  if (nameBusy) return;
  const name = $("name-input").value.trim();
  if (!name) {
    $("name-input").setCustomValidity("Enter a name.");
    $("name-input").reportValidity();
    return;
  }
  nameBusy = true;
  $("name-submit").disabled = true;
  $("name-cancel").disabled = true;
  $("name-input").readOnly = true;
  $("name-form").setAttribute("aria-busy", "true");
  try {
    await nameOperation(name);
    $("name-dialog").close();
    if (!$("editor").hidden) $("save").focus();
  } catch (error) {
    $("name-error").textContent = error.message;
    $("name-error").hidden = false;
  } finally {
    nameBusy = false;
    $("name-submit").disabled = false;
    $("name-cancel").disabled = false;
    $("name-input").readOnly = false;
    $("name-form").removeAttribute("aria-busy");
  }
};
bind("rename-kb", () => {
  const oldName = $("upload-kb").value;
  nameDialog({
    title: "Rename knowledge base",
    submit: "Rename",
    value: oldName,
    pattern: "[a-z0-9-]{1,100}",
    hint: "Lowercase letters, numbers and hyphens.",
    onSubmit: async (newName) => {
      if (newName === oldName) return;
      await save();
      bot = await api(`/bots/${bot.id}/knowledgebases/rename`, "POST", {
        old_name: oldName,
        new_name: newName,
        version: bot.version,
      });
      renderProfile();
      $("upload-kb").value = newName;
      $("save-status").textContent = "Saved";
      notice("Knowledge base renamed.");
      await refreshResources();
    },
  });
});
bind("add-profile", async () => {
  readProfile();
  const key = `prompt-${Date.now()}`;
  bot.config.profiles.push({
    key,
    label: "New prompt",
    knowledgebase: key,
    prompt: "You are a helpful assistant.",
    conversation_starters: [],
    connected_files: [],
  });
  profileIndex = bot.config.profiles.length - 1;
  history = [];
  previewGeneration++;
  previewVoice.stop();
  previewVoice.setAnswer("");
  previewAttachments = [];
  renderPreviewFiles();
  AskLitChecks.clearTurns($("preview-rule-check"));
  $("transcript").replaceChildren();
  renderPreviewIntro();
  renderScenarios();
  renderProfile();
  renderAppearancePrompts();
  markDirty();
});
bind("remove-profile", async () => {
  if (bot.config.profiles.length === 1)
    throw new Error("Keep at least one prompt.");
  if (!confirm("Remove this prompt?")) return;
  history = [];
  previewGeneration++;
  previewVoice.stop();
  previewVoice.setAnswer("");
  previewAttachments = [];
  renderPreviewFiles();
  AskLitChecks.clearTurns($("preview-rule-check"));
  $("transcript").replaceChildren();
  renderPreviewIntro();
  const [removed] = bot.config.profiles.splice(profileIndex, 1);
  if (bot.config.topic_details) delete bot.config.topic_details[removed.key];
  if (bot.config.default_profile === removed.key)
    bot.config.default_profile = bot.config.profiles[0].key;
  if (Array.isArray(bot.config.visible_profiles))
    bot.config.visible_profiles = bot.config.visible_profiles.filter((k) => k !== removed.key);
  renderScenarios();
  profileIndex = 0;
  renderProfile();
  renderAppearancePrompts();
  markDirty();
});
bind("new-bot", () =>
  nameDialog({
    title: "New AskLit",
    submit: "Create AskLit",
    onSubmit: async (title) => {
      const b = await api("/bots", "POST", { org_id: $("org").value, title });
      await openBot(b.id);
    },
  }),
);
bind("new-org", () =>
  nameDialog({
    title: "New organization",
    submit: "Create organization",
    onSubmit: async (name) => {
      const org = await api("/organizations", "POST", { name });
      await refreshMe();
      $("org").value = org.id;
      await dashboard();
    },
  }),
);
$("org").onchange = () => perform(null, dashboard);
bind("logout", async () => {
  await api("/logout", "POST");
  location.href = "/";
});
function sourceDetails(doc) {
  return (bot.config.source_details || []).find(
    (item) => item.knowledgebase === doc.knowledgebase && item.filename === doc.filename,
  ) || {};
}
function sourceEditor(doc, heading) {
  const details = el("details");
  details.append(el("summary", "Edit source title and link"));
  const hint = el("p", "Optional. Shown in chat source references after publishing. Leave the title blank to use the filename.", "muted");
  hint.id = `source-help-${doc.id}`;
  details.append(hint);
  const saved = sourceDetails(doc);
  const inputs = {};
  for (const [key, labelText, limit] of [
    ["title", "Display title", 300],
    ["url", "Original resource URL", 2000],
  ]) {
    const label = el("label", labelText);
    const input = el("input");
    input.type = key === "url" ? "url" : "text";
    input.value = saved[key] || "";
    input.maxLength = limit;
    input.setAttribute("aria-describedby", hint.id);
    if (key === "url") input.pattern = "[hH][tT][tT][pP][sS]?://.+";
    inputs[key] = input;
    label.append(input);
    details.append(label);
    input.addEventListener("input", () => {
      const remaining = (bot.config.source_details || []).filter(
        (item) => !(item.knowledgebase === doc.knowledgebase && item.filename === doc.filename),
      );
      const title = inputs.title.value.trim();
      const url = inputs.url.value.trim();
      if (title || url) remaining.push({ knowledgebase: doc.knowledgebase, filename: doc.filename, title, url });
      bot.config.source_details = remaining;
      heading.textContent = title || doc.filename;
      markDirty();
    });
    input.addEventListener("change", renderConnectedFiles);
  }
  return details;
}
async function refreshResources() {
  if (!bot) return;
  const id = bot.id;
  const [docs, jobs, revisions] = await Promise.all([
    api(`/bots/${id}/documents`),
    api(`/bots/${id}/jobs`),
    api(`/bots/${id}/revisions`),
  ]);
  if (bot?.id !== id) return;
  const key = JSON.stringify([id, bot.published_id, docs, jobs, revisions]);
  if (key === resourcesKey) return;
  resourcesKey = key;
  $("documents").replaceChildren();
  readProfile();
  draftDocuments = docs;
  renderConnectedFiles();
  for (const doc of docs) {
    const card = el("section", undefined, "source-document");
    const heading = el("strong", sourceDetails(doc).title || doc.filename, "grow");
    const row = el("div", undefined, "row");
    row.append(
      heading,
      action("Remove", async () => {
        await save();
        await api(`/bots/${id}/documents/${doc.id}`, "DELETE");
        bot = await api(`/bots/${id}`);
  updateGalleryNav(bot.org_id);
        await refreshResources();
      }),
    );
    const state =
      doc.status === "ready"
        ? "Ready"
        : doc.status === "pending"
          ? "Preparing…"
          : doc.status === "indexing"
            ? "Preparing…"
            : doc.status;
    row.insertBefore(
      el(
        "span",
        doc.status === "failed" ? "Failed — remove and upload again" : state,
        doc.status === "failed" ? "error-text" : "muted",
      ),
      row.lastChild,
    );
    card.append(row, el("p", `${doc.filename} · ${doc.knowledgebase}`, "muted"), sourceEditor(doc, heading));
    $("documents").append(card);
  }
  jobBusy = jobs.some(
    (job) =>
      ["evaluate", "export"].includes(job.kind) &&
      ["queued", "running"].includes(job.status),
  );
  updateRunButton();
  $("export-bundle").disabled = jobBusy;
  const latestEvaluation = jobs.find((j) => j.kind === "evaluate");
  if (
    latestEvaluation?.status === "succeeded" &&
    $("evaluation-results").dataset.job !== latestEvaluation.id
  ) {
    renderResults(latestEvaluation.result.rows);
    $("evaluation-results").dataset.job = latestEvaluation.id;
  }
  const latestExport = jobs.find((j) => j.kind === "export");
  $("export-result").replaceChildren();
  if (latestExport?.status === "succeeded") {
    const link = el("a", "Download ZIP", "button secondary");
    link.href = `/api/bots/${id}/jobs/${latestExport.id}/download`;
    $("export-result").append(
      link,
      el(
        "span",
        `Exported ${new Date(latestExport.created * 1000).toLocaleString()}`,
        "muted",
      ),
    );
  } else if (latestExport) {
    $("export-result").textContent =
      latestExport.status === "failed"
        ? latestExport.result.error
        : "Preparing your download…";
  }
  const evaluationStatus = $("evaluation-status");
  evaluationStatus.textContent =
    latestEvaluation?.status === "failed"
      ? latestEvaluation.result.error
      : latestEvaluation &&
          ["queued", "running"].includes(latestEvaluation.status)
        ? `Evaluating… ${latestEvaluation.result.completed || 0} / ${latestEvaluation.result.total || "…"}`
        : "";
  evaluationStatus.className =
    latestEvaluation?.status === "failed" ? "error-text" : "muted";
  evaluationStatus.setAttribute(
    "role",
    latestEvaluation?.status === "failed" ? "alert" : "status",
  );
  $("publication").textContent = bot.published_id
    ? "Published"
    : "Private draft";
  $("unpublish").hidden = !bot.published_id;
  $("revision-history").hidden = !revisions.length;
  $("revisions").replaceChildren();
  for (const revision of revisions) {
    const row = el("div", undefined, "row");
    row.append(
      el("span", new Date(revision.created * 1000).toLocaleString(), "grow"),
      action(
        revision.id === bot.published_id
          ? "Current publication"
          : "Activate this version",
        async () => {
          await api(`/bots/${id}/revisions/${revision.id}/activate`, "POST");
          bot.published_id = revision.id;
          await refreshResources();
          await loadSharing();
        },
      ),
    );
    if (revision.id === bot.published_id)
      row.lastChild.replaceWith(el("span", "Current", "muted"));
    $("revisions").append(row);
  }
}
$("upload").onsubmit = (e) => {
  e.preventDefault();
  perform(e.submitter, async () => {
    await save();
    const data = new FormData();
    data.append("file", $("upload-file").files[0]);
    data.append("knowledgebase", $("upload-kb").value);
    const result = await api(`/bots/${bot.id}/documents`, "POST", data);
    bot = await api(`/bots/${bot.id}`);
    notice(
      result.duplicate ? "That document is already uploaded." : "Document added.",
    );
    $("upload-file").value = "";
    await refreshResources();
  });
};
function planKnowledgeFolder(files, known) {
  const plan = [], names = new Set();
  for (const file of files) {
    const parts = String(file.webkitRelativePath || "").split("/");
    if (parts.length !== 3 || !known.has(parts[1]) || !/\.(pdf|docx|txt|md|html?)$/i.test(file.name) ||
        file.name.toLowerCase() === "prompt.txt") continue;
    const key = parts[1] + "/" + file.name;
    if (names.has(key)) throw new Error("Duplicate document: " + key);
    if (!file.size || file.size > 10 * 1024 * 1024) throw new Error("Invalid file size: " + key);
    names.add(key); plan.push({knowledgebase: parts[1], file});
  }
  if (plan.length > 100) throw new Error("Choose no more than 100 matching documents.");
  return plan;
}
function selectedKnowledgeFolder() {
  return planKnowledgeFolder([...$("knowledge-folder").files],
    new Set(bot.config.profiles.map(p => p.knowledgebase)));
}
$("knowledge-folder").addEventListener("change", () => {
  $("knowledge-folder-plan").replaceChildren();
  $("knowledge-folder-upload").disabled = true;
  try {
    const plan = selectedKnowledgeFolder();
    for (const item of plan)
      $("knowledge-folder-plan").append(el("li", item.knowledgebase + " / " + item.file.name));
    $("knowledge-folder-status").textContent = plan.length + " matching document(s). Other files are excluded.";
    $("knowledge-folder-upload").disabled = !plan.length;
  } catch (e) { $("knowledge-folder-status").textContent = e.message; }
});
$("knowledge-folder-upload").addEventListener("click", e => perform(e.currentTarget, async () => {
  await save();
  const id = bot.id, plan = selectedKnowledgeFolder();
  let count = 0;
  try {
    for (const item of plan) {
      if (bot?.id !== id) throw new Error("Workspace changed. Reopen it before continuing.");
      const data = new FormData();
      data.append("file", item.file);
      data.append("knowledgebase", item.knowledgebase);
      await api(`/bots/${id}/documents`, "POST", data);
      count++;
      $("knowledge-folder-status").textContent = count + " / " + plan.length + " uploaded or already present.";
    }
  } finally {
    if (bot?.id === id) {
      bot = await api(`/bots/${id}`);
      await refreshResources();
    }
  }
  notice("Knowledge base files queued for indexing.");
}));
function mountPreviewRuleChecks(force = false) {
  const {id, version, config} = bot;
  const identity = JSON.stringify([id, bot.rule_checks, config.rules, config.model_preset,
    config.voice_enabled, config.voice_mode, config.voice_listen, config.voice_speak]);
  AskLitChecks.mount($("preview-rule-check"), bot.rule_checks || [], String(version),
    (body) => api(`/bots/${id}/rule-check`, "POST", body), identity,
    config.voice_enabled !== false && config.voice_mode !== "stt-llm-tts" &&
      config.voice_listen !== "service" && config.voice_speak !== "service"
      ? {lang: () => $("preview-voice-lang").value, beforeStart: () => previewVoice.stop()}
      : null, force);
}
function renderPreviewIntro() {
  $("transcript").querySelectorAll(".message:not(.tool-result) > details:not(.document-controls)").forEach((reference) => {
    reference.hidden = !$("show-citations").checked;
  });
  $("preview-opening").textContent = $("welcome").value;
  $("preview-opening").hidden = !$("welcome").value;
  $("preview-instructions-text").textContent = $("student-instructions").value;
  $("preview-instructions").hidden = !$("student-instructions").value;
  $("preview-starters").replaceChildren();
  for (const text of lines($("starters").value)) {
    const button = el("button", text, "secondary");
    button.type = "button";
    button.onclick = () => {
      $("question").value = text;
      $("question").focus();
    };
    $("preview-starters").append(button);
  }
}
function appendMessage(role, text, sources = []) {
  const box = el("div", text, "message " + role);
  for (const source of sources) {
    const reference = AskLitSources.details(source);
    reference.hidden = !$("show-citations").checked;
    box.append(reference);
  }
  $("transcript").append(box);
  box.scrollIntoView({ block: "nearest" });
  return box;
}
async function submitPreview(e, audio, live, spokenText) {
  AskLitChecks.stop($("preview-rule-check"));
  e.preventDefault();
  if (previewUploadBusy) { previewVoice.stop(); return; }
  const generation = previewGeneration;
  const checklist = e.submitter?.name === "checklist";
  const question = checklist ? e.submitter.textContent : audio || live ? "" : (spokenText ?? $("question").value).trim();
  if (!audio && !live) {
    const toolReply = AskLitChecks.reply($("preview-rule-check"), $("question"), spokenText);
    if (toolReply) {
      const answer = await toolReply;
      if (answer !== AskLitChecks.continueChat) {
        if (answer) await previewVoice.guidedReply(answer, spokenText !== undefined);
        return;
      }
    }
  }
  if (generation !== previewGeneration) return;
  if (!live) previewVoice.wait();
  previewVoice.setBusy(true);
  let answered = false, usingBrowser = false;
  try {
  $("preview").elements.checklist.disabled = true;
  await perform($("preview").querySelector(".send-arrow"), async () => {
    if (history.length >= 24)
      throw new Error("Start a new preview after 12 questions.");
    if (dirty) await save();
    if (generation !== previewGeneration) return;
    const userMessage = appendMessage("user", audio || live ? "Voice message" : question);
    const pending = previewVoice.isActive() ? null : appendMessage("assistant", "Thinking…");
    let result;
    try {
      const body = {
        message: question,
        paused_rule: AskLitChecks.pausedRule($("preview-rule-check")),
        profile: bot.config.profiles[profileIndex].key,
        history,
        attachments: previewAttachments,
      };
      result = live ? await live.request(`/api/bots/${bot.id}/preview`, body, {csrf: me.csrf}) :
        await api(`/bots/${bot.id}/preview`, "POST", {...body, voice: !!audio, voice_input: audio},
          false, audio ? previewVoice.streamPlayback() : null);
    } catch (error) {
      userMessage.remove();
      usingBrowser = !!(audio || live) && previewVoice.fallback(error);
      if (usingBrowser) return;
      previewVoice.stop((audio || live) && error.name !== "AbortError" ? error.message : "");
      if (error.name === "AbortError") return;
      if (audio || live) previewVoice.reportFailure("turn", error);
      throw error;
    } finally {
      pending?.remove();
    }
    if (generation !== previewGeneration) return;
    const reply = appendMessage("assistant", result.answer, result.sources);
    AskLitChecks.showTool(reply, result, $("preview-rule-check"));
    if (audio || live) userMessage.textContent = result.voice_question;
    history.push(
      { role: "user", content: result.voice_question || question },
      { role: "assistant", content: result.answer },
    );
    if (!checklist && spokenText === undefined && !audio && !live) $("question").value = "";
    answered = true;
    previewVoice.setAnswer(result.answer, "", result.sources, result.voice_audio);
    await previewVoice.reply(result.answer, result.sources, result.voice_audio);
  });
  } finally {
    $("preview").elements.checklist.disabled = false;
    if (!answered && !usingBrowser && previewVoice.isActive()) previewVoice.stop();
    previewVoice.setBusy(false);
  }
};
$("preview").onsubmit = e => submitPreview(e);
$("preview-voice-toggle").addEventListener("click", () => AskLitChecks.stop($("preview-rule-check")), true);
bind("clear-preview", async () => {
  AskLitChecks.reset($("preview-rule-check"));
  history = [];
  previewGeneration++;
  previewVoice.stop();
  previewVoice.setAnswer("");
  previewAttachments = [];
  renderPreviewFiles();
  $("transcript").replaceChildren();
  renderPreviewIntro();
});
function readEvaluation() {
  const selected = (id) =>
    [...$(id).querySelectorAll("input:checked")].map((e) => e.value);
  return {
    mode: $("evaluation-mode").querySelector("input:checked")?.value || "single",
    prompts: selected("evaluation-prompts"),
    sources: selected("evaluation-sources"),
    models: selected("evaluation-models"),
    judge_model: $("evaluation-judge").value,
    top_k: Number($("evaluation-top-k").value),
  };
}
function renderEvaluationOptions() {
  const first = bot.config.profiles[0].key;
  const saved = bot.config.evaluation || {};
  const e = {
    mode: "single",
    prompts: [first],
    sources: [first],
    models: [bot.config.model_preset],
    judge_model: bot.config.model_preset,
    top_k: 5,
    ...saved,
  };
  $("evaluation-mode")
    .querySelectorAll('input[type="radio"]')
    .forEach((input) => (input.checked = input.value === e.mode));
  for (const [id, field, choices] of [
    [
      "evaluation-prompts",
      "prompts",
      bot.config.profiles.map((p) => [p.key, p.label]),
    ],
    [
      "evaluation-sources",
      "sources",
      bot.config.profiles.map((p) => [
        p.key,
        `${p.label} · ${p.knowledgebase}`,
      ]),
    ],
    [
      "evaluation-models",
      "models",
      availableModels().map((m) => [m, me.model_labels?.[m] || m]),
    ],
  ]) {
    let selected = (e[field] || []).filter((key) =>
      choices.some(([v]) => v === key),
    );
    if (!selected.length) selected = [choices[0][0]];
    if (e.mode === "single") selected = selected.slice(0, 1);
    $(id).replaceChildren();
    for (const [key, title] of choices) {
      const label = el("label", undefined, "choice");
      const input = el("input");
      input.type = e.mode === "single" ? "radio" : "checkbox";
      input.name = id;
      input.value = key;
      input.checked = selected.includes(key);
      input.onchange = () => {
        bot.config.evaluation = readEvaluation();
        updateRunButton();
        markDirty();
      };
      label.append(input, el("span", title));
      $(id).append(label);
    }
  }
  for (const id of ["evaluation-judge", "generation-model"]) {
    const previous = $(id).value;
    $(id).replaceChildren();
    availableModels().forEach((m) => option($(id), m, me.model_labels?.[m] || m));
    $(id).value =
      id === "evaluation-judge"
        ? e.judge_model || bot.config.model_preset
        : availableModels().includes(previous)
          ? previous
          : bot.config.model_preset;
  }
  const generationProfile = $("generation-profile").value;
  $("generation-profile").replaceChildren();
  bot.config.profiles.forEach((p) =>
    option($("generation-profile"), p.key, p.label),
  );
  $("generation-profile").value = bot.config.profiles.some(
    (p) => p.key === generationProfile,
  )
    ? generationProfile
    : first;
  $("evaluation-top-k").value = e.top_k;
  bot.config.evaluation = readEvaluation();
}
function updateRunButton() {
  if (!bot) return;
  const e = readEvaluation();
  const cells = e.prompts.length * e.sources.length * e.models.length;
  const answers = cells * bot.config.scenarios.length;
  const shared = lines($("rubrics").value).length > 0;
  const judges =
    cells *
    bot.config.scenarios.filter(
      (s) =>
        shared ||
        /^(llm-rubric|model-rubric|rubric)\s*:\s*.+$/is.test(s.expected.trim()),
    ).length;
  const limit = me.evaluation_max_calls || 240;
  $("eval-cost").textContent =
    `${answers} answers${judges ? ` + ${judges} judge calls` : ""} · ${answers + judges} / ${limit} calls`;
  $("run-evaluation").disabled =
    jobBusy ||
    !answers ||
    answers + judges > limit ||
    bot.config.scenarios.some((s) => !s.input.trim());
}
$("evaluation-mode").onchange = () => {
  bot.config.evaluation = readEvaluation();
  renderEvaluationOptions();
  updateRunButton();
  markDirty();
};
for (const id of ["evaluation-judge", "evaluation-top-k", "rubrics"])
  $(id).addEventListener("input", () => {
    bot.config.evaluation = readEvaluation();
    updateRunButton();
  });
function renderScenarios() {
  renderEvaluationOptions();
  $("scenarios").replaceChildren();
  bot.config.scenarios.forEach((s, i) => {
    const row = el("div", undefined, "grid");
    const q = el("label", "Question");
    const input = el("textarea");
    input.value = s.input;
    input.rows = 2;
    input.maxLength = 8000;
    input.oninput = () => {
      s.input = input.value;
      updateRunButton();
      markDirty();
    };
    q.append(input);
    const a = el("label", "Expected answer");
    const expected = el("textarea");
    expected.value = s.expected;
    expected.rows = 2;
    expected.maxLength = 8000;
    expected.oninput = () => {
      s.expected = expected.value;
      updateRunButton();
      markDirty();
    };
    a.append(expected);
    row.append(
      q,
      a,
      action("Remove", async () => {
        bot.config.scenarios.splice(i, 1);
        renderScenarios();
        markDirty();
      }),
    );
    const extra = el("details");
    extra.append(el("summary", "Description & metadata"));
    const label = el("label", "Description");
    const description = el("input");
    description.value = s.description || "";
    description.maxLength = 2000;
    description.oninput = () => {
      s.description = description.value;
      markDirty();
    };
    label.append(description);
    extra.append(label);
    if (Object.keys(s.metadata || {}).length)
      extra.append(el("pre", JSON.stringify(s.metadata, null, 2)));
    $("scenarios").append(row, extra);
  });
  if (!bot.config.scenarios.length)
    $("scenarios").append(
      el(
        "p",
        "Add a question, import a CSV, or generate questions from your knowledge bases.",
        "muted",
      ),
    );
  updateRunButton();
}
bind("add-scenario", async () => {
  if (bot.config.scenarios.length >= 120)
    throw new Error("Keep at most 120 questions.");
  bot.config.scenarios.push({
    input: "",
    expected: "",
    description: "",
    metadata: {},
  });
  renderScenarios();
  markDirty();
});
$("scenario-import").onchange = () =>
  perform(null, async () => {
    const file = $("scenario-import").files[0];
    if (!file) return;
    try {
      if (file.size > 1000000) throw new Error("Use a CSV smaller than 1 MB.");
      if (
        bot.config.scenarios.length &&
        !confirm("Replace the current test questions with this CSV?")
      )
        return;
      const result = await api(`/bots/${bot.id}/scenarios/import`, "POST", {
        csv: await file.text(),
      });
      bot.config.scenarios = result.scenarios;
      renderScenarios();
      markDirty();
    } finally {
      $("scenario-import").value = "";
    }
  });
bind("scenario-export", async () => {
  await save();
  window.location.href = `/api/bots/${bot.id}/scenarios.csv`;
});
bind("generate-scenarios", async () => {
  const count = Number($("generation-count").value);
  if (!Number.isInteger(count) || count < 1 || count > 12)
    throw new Error("Choose 1–12 questions.");
  if (bot.config.scenarios.length + count > 120)
    throw new Error("Keep at most 120 questions.");
  await save();
  const id = bot.id;
  $("generation-status").textContent = "Generating…";
  try {
    const result = await api(`/bots/${id}/scenarios/generate`, "POST", {
      profile: $("generation-profile").value,
      model: $("generation-model").value,
      count,
    });
    if (bot?.id !== id) return;
    bot.config.scenarios.push(...result.scenarios);
    renderScenarios();
    markDirty();
    $("generation-status").textContent =
      `${result.scenarios.length} question${result.scenarios.length === 1 ? "" : "s"} added. Review before running.`;
  } finally {
    if (bot?.id === id && $("generation-status").textContent === "Generating…")
      $("generation-status").textContent = "";
  }
});
bind("run-evaluation", async () => {
  await save();
  await api(`/bots/${bot.id}/evaluate`, "POST");
  notice("Evaluation started.");
  await refreshResources();
});
function renderResults(rows) {
  const root = $("evaluation-results");
  const graded = rows.filter((r) => r.passed !== null);
  root.replaceChildren(
    el(
      "h3",
      `${rows.filter((r) => r.passed === true).length} of ${graded.length} graded answers passed`,
    ),
  );
  const groups = new Map();
  for (const row of rows) {
    const key = JSON.stringify([
      row.profile,
      row.source_label || row.knowledgebase || "",
      row.model || "",
    ]);
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(row);
  }
  const summary = el("table");
  const head = el("tr");
  ["Prompt", "Knowledge base", "Model", "Passed", "Time"].forEach((v) =>
    head.append(el("th", v)),
  );
  summary.append(head);
  for (const [key, values] of groups) {
    const tr = el("tr");
    const [prompt, source, model] = JSON.parse(key);
    const passed = values.filter((v) => v.passed === true).length;
    const count = values.filter((v) => v.passed !== null).length;
    [
      prompt,
      source,
      me.model_labels?.[model] || model,
      count
        ? `${passed} / ${count} (${Math.round((100 * passed) / count)}%)`
        : "Ungraded",
      `${(values.reduce((n, r) => n + (r.elapsed || 0) + (r.judge_elapsed || 0), 0) / values.length).toFixed(1)}s avg`,
    ].forEach((v) => tr.append(el("td", v)));
    summary.append(tr);
  }
  const summaryWrap = el("div", undefined, "table-wrap");
  summaryWrap.append(summary);
  root.append(summaryWrap);
  const filterLabel = el("label", "Answers");
  const filter = el("select");
  filter.setAttribute("aria-label", "Answers");
  for (const [key, label] of [
    ["all", "All answers"],
    ["failed", "Failed or errored"],
    ["passed", "Passed"],
    ["ungraded", "Ungraded"],
  ])
    option(filter, key, label);
  filterLabel.append(filter);
  root.append(filterLabel);
  const answers = el("div");
  root.append(answers);
  function draw() {
    answers.replaceChildren();
    for (const row of rows.filter(
      (r) =>
        filter.value === "all" ||
        (filter.value === "failed" && (r.passed === false || r.error)) ||
        (filter.value === "passed" && r.passed === true) ||
        (filter.value === "ungraded" && r.passed === null),
    )) {
      const detail = el("details", undefined, "evaluation-answer");
      detail.append(
        el(
          "summary",
          `${row.error ? "Error" : row.passed === null ? "Ungraded" : row.passed ? "Pass" : "Fail"} · ${row.scenario || row.input} · ${row.profile} · ${me.model_labels?.[row.model] || row.model || ""}`,
        ),
      );
      for (const [title, value] of [
        ["Question", row.input],
        ["Expected", row.expected],
        ["Answer", row.answer],
        ["Grade", row.reason],
        ["Knowledge base", row.knowledgebase],
        ["Judge model", row.judge_model],
        [
          "Estimated tokens",
          row.estimated_tokens === undefined
            ? ""
            : `${row.estimated_tokens} answer + ${row.judge_tokens || 0} judge`,
        ],
      ]) {
        if (value) detail.append(el("strong", title), el("p", String(value)));
      }
      for (const source of row.sources || []) {
        detail.append(AskLitSources.details(source));
      }
      if (Object.keys(row.metadata || {}).length)
        detail.append(el("pre", JSON.stringify(row.metadata, null, 2)));
      answers.append(detail);
    }
  }
  filter.onchange = draw;
  draw();
  root.append(
    action("Download results CSV", async () => {
      const cols = [
        "profile",
        "prompt_key",
        "source_profile",
        "knowledgebase",
        "model",
        "model_name",
        "scenario",
        "input",
        "expected",
        "answer",
        "judge_model",
        "passed",
        "score",
        "reason",
        "error",
        "elapsed",
        "judge_elapsed",
        "estimated_tokens",
        "judge_tokens",
        "metadata",
        "sources",
      ];
      const quote = (x) =>
        '"' +
        String(
          typeof x === "object" && x !== null ? JSON.stringify(x) : (x ?? ""),
        ).replaceAll('"', '""') +
        '"';
      const csv = [cols, ...rows.map((r) => cols.map((k) => r[k]))]
        .map((r) => r.map(quote).join(","))
        .join("\r\n");
      const url = URL.createObjectURL(new Blob([csv], { type: "text/csv" }));
      const a = el("a");
      a.href = url;
      a.download = "asklit-evaluation.csv";
      a.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    }),
  );
}
bind("publish", async () => {
  await save();
  if (
    !confirm(
      "Publish this assistant with its current participant settings?",
    )
  )
    return;
  const r = await api(`/bots/${bot.id}/publish`, "POST", {
    version: bot.version,
  });
  bot.published_id = r.revision_id;
  notice("Published.");
  await refreshResources();
  await loadSharing();
});
bind("copy-bot-id", async () => {
  await navigator.clipboard.writeText(bot.id);
  notice("Bot ID copied.");
});
bind("unpublish", async () => {
  await api(`/bots/${bot.id}/unpublish`, "POST");
  bot.published_id = null;
  notice("Unpublished.");
  await refreshResources();
  await loadSharing();
});
bind("export-bundle", async () => {
  await save();
  await api(`/bots/${bot.id}/export`, "POST");
  notice("Preparing your download…");
  await refreshResources();
});
$("workspace-import").onchange = () =>
  perform(null, async () => {
    const file = $("workspace-import").files[0];
    if (!file) return;
    if (
      dirty &&
      !confirm("Import this workspace and discard unsaved changes?")
    ) {
      $("workspace-import").value = "";
      return;
    }
    let result;
    try {
      result = await api(`/bots/${bot.id}/workspace`, "POST", {
        version: bot.version,
        yaml: await file.text(),
      });
    } finally {
      $("workspace-import").value = "";
    }
    dirty = false;
    await openBot(bot.id);
    notice(
      `${result.notice} Files to reupload: ${result.files_to_reupload.join(", ") || "none"}`,
      false,
      true,
    );
  });
$("workspace-download").onclick = (event) => {
  if (!dirty) return;
  event.preventDefault();
  perform(null, async () => {
    await save();
    window.location.href = $("workspace-download").href;
  });
};
bind("archive", async () => {
  if (!confirm("Archive this assistant and disable its public conversations?"))
    return;
  await api(`/bots/${bot.id}`, "DELETE");
  dirty = false;
  await dashboard();
});
bind("transfer", async () => {
  await api(`/bots/${bot.id}/owner`, "POST", { owner_id: $("owner-id").value });
  dirty = false;
  await dashboard();
  notice("Ownership transferred.");
});
let sharing;
async function loadSharing() {
  const id = bot.id;
  const value = await api(`/bots/${id}/sharing`);
  if (bot?.id !== id) return;
  sharing = value;
  renderTopicLink();
  $("sharing-mode").value = value.access_mode;
  $("sharing-slug").value = value.slug;
  $("sharing-prefix").textContent =
    "/" + value.organization.slug + "/";
  $("sharing-gallery-status").textContent = value.access_mode !== "public"
    ? ""
    : !bot.published_id
      ? "Publish this AskLit to list it in the gallery."
      : value.organization.gallery_enabled
        ? "Listed in the gallery."
        : "Not listed: an organization administrator needs to enable the gallery.";
  for (const id of ["sharing-link", "open-asklit"]) {
    $(id).href = value.url;
    $(id).hidden = !bot.published_id;
  }
  $("password-settings").hidden = value.access_mode !== "password";
  await loadPasswords();
}
async function loadPasswords() {
  const id = bot.id;
  const keys = await api(`/bots/${id}/passwords`);
  if (bot?.id !== id) return;
  $("password-list").replaceChildren();
  for (const key of keys) {
    const row = el("div", undefined, "row");
    row.append(
      el("span", key.label, "grow"),
      el("span", key.enabled ? "Enabled" : "Disabled", "muted"),
      action(key.enabled ? "Disable" : "Enable", async () => {
        await api(`/bots/${id}/passwords/${key.id}`, "PATCH", {
          enabled: !key.enabled,
        });
        await loadPasswords();
      }),
    );
    $("password-list").append(row);
  }
}
$("sharing-mode").onchange = () => {
  $("password-settings").hidden = $("sharing-mode").value !== "password";
};
bind("save-sharing", async () => {
  const input = $("sharing-slug");
  if (!input.value || !input.checkValidity()) {
    input.reportValidity();
    throw new Error(
      "Use lowercase letters, numbers and single dashes for the URL name.",
    );
  }
  await api(`/bots/${bot.id}/sharing`, "PUT", {
    slug: input.value,
    access_mode: $("sharing-mode").value,
  });
  await loadSharing();
  notice("Access and link saved.");
});
bind("copy-link", async () => {
  await navigator.clipboard.writeText(sharing.url);
  notice("Link copied.");
});
bind("add-password", async () => {
  await api(`/bots/${bot.id}/passwords`, "POST", {
    label: $("password-label").value,
    password: $("password-value").value,
  });
  $("password-label").value = "";
  $("password-value").value = "";
  await loadPasswords();
});
bind("save-organization-sharing", async () => {
  const list = (value) =>
    value
      .split(/[\n,]+/)
      .map((x) => x.trim())
      .filter(Boolean);
  const value = await api(`/organizations/${$("org").value}/sharing`, "PUT", {
    name: $("organization-name").value,
    slug: $("organization-slug").value,
    accepts_requests: $("org-accepts-requests").checked,
    gallery_enabled: $("organization-gallery").checked,
    paid_voice_enabled: $("organization-paid-voice").checked,
    paid_voice_daily_calls: Number($("organization-voice-limit").value),
    allowed_domains: list($("organization-domains").value),
    microsoft_tenants: list($("organization-tenants").value),
  });
  renderOrgSharing(value);
  await refreshMe();
  notice("Organization settings saved.");
});
function renderOrgSharing(value) {
  $("organization-name").value = value.name;
  $("organization-slug").value = value.slug;
  $("org-accepts-requests").checked = value.accepts_requests;
  $("organization-gallery").checked = value.gallery_enabled;
  $("organization-paid-voice").checked = value.paid_voice_enabled;
  $("organization-paid-voice").disabled = !value.speech_configured && !value.paid_voice_enabled;
  $("organization-voice-limit").value = value.paid_voice_daily_calls;
  $("organization-voice-status").textContent = value.speech_configured ? "" : "The operator has not configured paid speech services.";
  $("organization-domains").value = value.allowed_domains.join("\n");
  $("organization-tenants").value = value.microsoft_tenants.join("\n");
  $("organization-gallery-link").href = value.gallery_url;
  $("organization-gallery-link").textContent = value.gallery_url;
}
function prepareVoiceKeys(id, scope) {
  const panel = $(id);
  const url = "/voice-keys/" + encodeURIComponent(scope);
  const fields = panel.querySelector("fieldset");
  const provider = panel.querySelector("[data-provider]");
  const status = panel.querySelector("[data-status]");
  let configured = [];
  panel.dataset.scope = scope;
  const clear = () => panel.querySelectorAll("input").forEach(input => { input.value = ""; });
  const render = () => {
    const saved = configured.includes(provider.value);
    panel.querySelector("[data-api]").hidden = provider.value === "aws";
    panel.querySelector("[data-aws]").hidden = provider.value !== "aws";
    panel.querySelector("[data-remove]").disabled = !saved;
    status.textContent = saved ? "A key is saved. Enter a new one to replace it." : "No key saved for this provider.";
  };
  const load = async () => {
    fields.disabled = true;
    try {
      const value = await api(url);
      if (panel.dataset.scope !== scope) return;
      configured = value.configured;
      render();
      fields.disabled = false;
    } catch (e) { if (panel.dataset.scope === scope) status.textContent = e.message; }
  };
  clear();
  fields.disabled = true;
  panel.ontoggle = () => { clear(); if (panel.open) void load(); };
  if (panel.open) void load();
  provider.onchange = () => { clear(); render(); };
  const change = async remove => {
    const body = {};
    for (const field of panel.querySelectorAll("[data-key]")) {
      if (!field.closest("[hidden]") && field.value) body[field.dataset.key] = field.value;
    }
    fields.disabled = true;
    try {
      const value = await api(url + "/" + provider.value, remove ? "DELETE" : "PUT", remove ? undefined : body);
      if (panel.dataset.scope !== scope) return;
      configured = value.configured;
      clear();
      render();
    } catch (e) { if (panel.dataset.scope === scope) status.textContent = e.message; }
    finally { if (panel.dataset.scope === scope) fields.disabled = false; }
  };
  panel.querySelector("[data-save]").onclick = () => void change(false);
  panel.querySelector("[data-remove]").onclick = () => void change(true);
}
async function loadPilotControls(id, orgId) {
  const panel = $(id);
  const url = `/organizations/${orgId}/voice-pilots`;
  panel.dataset.org = orgId;
  panel.disabled = true;
  const status = panel.querySelector("[role=status]");
  status.textContent = "";
  const policy = await api(url);
  if (panel.dataset.org !== orgId) return;
  const choices = Array.from(panel.querySelectorAll("input[value]"));
  const billing = panel.querySelector("[data-billing]");
  billing.checked = policy.organization_voice_billing;
  for (const choice of choices) choice.checked = !policy.disabled_voice_pilots.includes(choice.value);
  panel.disabled = false;
  panel.querySelector("button").onclick = async () => {
    panel.disabled = true;
    try {
      await api(url, "PUT", { organization_voice_billing: billing.checked, disabled_voice_pilots: choices.filter(c => !c.checked).map(c => c.value) });
      if (panel.dataset.org === orgId) status.textContent = "Saved";
    } catch (e) {
      if (panel.dataset.org === orgId) status.textContent = e.message;
    } finally {
      if (panel.dataset.org === orgId) panel.disabled = false;
    }
  };
}
async function organization() {
  show("organization");
  const id = $("org").value;
  const org = me.organizations.find((o) => o.id === id);
  $("org-title").textContent = org.name;
  prepareVoiceKeys("org-voice-keys", id);
  $("invite-role").querySelector("[value=admin]").disabled =
    org.role !== "owner";
  $("invite-link").textContent = "";
  const [members, audit, organizationSharing, localAccounts] = await Promise.all([
    api(`/organizations/${id}/members`),
    api(`/organizations/${id}/audit`),
    api(`/organizations/${id}/sharing`),
    api(`/organizations/${id}/local-accounts`),
    loadPilotControls("org-voice-pilots", id),
  ]);
  renderOrgSharing(organizationSharing);
  $("local-accounts-panel").hidden = !org.local_accounts_enabled;
  renderLocalAccounts(localAccounts, id);
  const requests = $("membership-requests");
  requests.replaceChildren();
  if (org.role === "owner") {
    requests.append(el("h3", "Requests to join"));
    const pending = await api(`/organizations/${id}/requests`);
    if (!pending.length) requests.append(el("p", "No pending requests."));
    for (const user of pending) {
      const row = el("p", `${user.name} · ${user.email} `);
      for (const approve of [true, false]) {
        row.append(action(approve ? "Approve" : "Decline", async () => {
          await api(`/organizations/${id}/requests/${user.id}?approve=${approve}`, "POST");
          await organization();
        }));
      }
      requests.append(row);
    }
  }
  $("members").replaceChildren();
  for (const member of members) {
    const row = el("div", undefined, "row");
    const person = el("div", undefined, "grow");
    person.append(el("strong", member.name), el("div", member.email, "muted"));
    const identity = el("details");
    identity.append(
      el("summary", "Account details"),
      el("p", `Member ID: ${member.id}`),
      el(
        "p",
        member.identities?.some((i) => i.email_verified)
          ? "Verified email"
          : "Unverified contact email",
      ),
      el("p", (member.identities || []).map((i) => i.issuer).join(", ")),
    );
    person.append(identity);
    row.append(person);
    if (["owner", "admin"].includes(org.role)) row.append(action("Manage AskLits", () => manageAccountBots(member, id)));
    if (org.role !== "owner") row.append(el("span", member.role, "muted"));
    if (org.role === "owner") {
      const select = el("select");
      ["member", "admin", "owner"].forEach((r) => option(select, r, r));
      select.value = member.role;
      row.append(
        select,
        action("Set role", async () => {
          await api(`/organizations/${id}/members/${member.id}`, "PATCH", {
            role: select.value,
          });
          await refreshMe();
          await organization();
        }),
        action("Remove", async () => {
          if (confirm("Remove this person from the organization?")) {
            await api(`/organizations/${id}/members/${member.id}`, "DELETE");
            await organization();
          }
        }),
      );
    }
    $("members").append(row);
  }
  $("audit").replaceChildren(
    ...audit.map((e) =>
      el(
        "p",
        `${new Date(e.created * 1000).toLocaleString()} · ${e.action} · ${e.target}`,
      ),
    ),
  );
}
bind("manage-org", organization);
bind("invite", async () => {
  const r = await api(`/organizations/${$("org").value}/invitations`, "POST", {
    role: $("invite-role").value,
  });
  $("invite-link").textContent = r.url;
});
async function showInvitation(raw) {
  show("invitation");
  $("invitation-error").textContent = "";
  try {
    const value = await api("/invitations/inspect", "POST", {token: raw});
    $("invitation-title").textContent = `Join ${value.organization}`;
    $("invitation-description").textContent = `You’re invited as ${value.role === "member" ? "an author" : "an " + value.role}${value.email ? " using " + value.email : ""}. ${value.approval_required ? (value.hosting_approved ? "Hosting approval is included." : "Hosting requires separate approval.") : ""}`;
    $("invitation-email").value = value.email || "";
    $("invitation-email").readOnly = !!value.email;
    $("invitation-register").hidden = !!me || !value.local_signup;
    $("invitation-accept").hidden = !me;
    $("invitation-sign-in").hidden = !!me;
  } catch (error) {
    if (error.status === 404) sessionStorage.removeItem("asklit-invite");
    $("invitation-description").textContent = "Ask the person who invited you for a new link."
    $("invitation-error").textContent = error.message;
    $("invitation-register").hidden = true;$("invitation-accept").hidden = true;
  }
}
async function init() {
  const hash = new URLSearchParams(location.hash.slice(1));
  if (hash.has("invite")) {
    sessionStorage.setItem("asklit-invite", hash.get("invite"));
    historyReplace();
  }
  const invite = sessionStorage.getItem("asklit-invite");
  try {
    await refreshMe();
    if (me.must_change_password) { show("dashboard"); accountDialog("own"); return; }
    if (invite) { await showInvitation(invite); return; }
    if (!me.author_approved) { show("approval"); return; }
    await dashboard();
  } catch (e) {
    if (e.status === 401) { me = null;if (invite) await showInvitation(invite);else show("login"); }
    else notice(e.message, true);
  }
}
function historyReplace() {
  window.history.replaceState(null, "", location.pathname);
}
init();

$("question").addEventListener("keydown", (event) => {
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing &&
      event.keyCode !== 229 && !event.currentTarget.value.includes("\n")) {
    event.preventDefault();
    const button = $("preview").querySelector(".send-arrow");
    if (!event.repeat && !button.disabled) $("preview").requestSubmit(button);
  }
});

function renderPreviewFiles() {
  $("preview-files").replaceChildren();
  for (const file of previewAttachments) {
    const chip = el("span", file.filename, "attachment");
    chip.append(action("×", () => {
      previewAttachments = previewAttachments.filter(a => a !== file);
      renderPreviewFiles();
    }, "quiet"));
    chip.lastChild.setAttribute("aria-label", "Remove " + file.filename);
    $("preview-files").append(chip);
  }
}
$("preview-attach").onclick = () => $("preview-file").click();
$("preview-file").accept = ".pdf,.docx,.pptx,.xlsx,.odt,.txt,.md,.csv,.html,.htm";
$("preview-file").onchange = async () => {
  const file = $("preview-file").files[0];
  $("preview-file").value = "";
  if (!file || previewUploadBusy || $("preview").querySelector(".send-arrow").disabled) return;
  previewVoice.stop();
  await perform($("preview-attach"), async () => {
    if (file.size > 5 * 1024 * 1024 || previewAttachments.length >= 3)
      throw new Error("Choose a file under 5 MB, with at most three files.");
    previewUploadBusy = true;
    const id = bot.id;
    const generation = previewGeneration;
    try {
      const body = new FormData();
      body.append("file", file);
      notice("Reading file…");
      const result = await api(`/bots/${id}/preview/attachments`, "POST", body);
      if (bot?.id !== id || generation !== previewGeneration) return;
      if (previewAttachments.reduce((n,a) => n + a.text.length, result.text.length) > 30000)
        throw new Error("These files exceed 30,000 characters. Use shorter excerpts.");
      previewAttachments.push(result);
      renderPreviewFiles();
      notice("");
    } finally { previewUploadBusy = false; }
  });
};

bind("clear-voice-cache", async () => {
  await api(`/bots/${bot.id}/voice/cache`, "DELETE");
  notice("Voice cache cleared. The next voice start will generate a new opening.");
});
const previewVoice = mountVoicePanel("preview", {
  reportDiagnostic: body => api(`/bots/${bot.id}/preview/voice/diagnostics`, "POST", body),
  opening: () => history.length ? "" : $("welcome").value,
  getOpening: signal => AskLitVoice.fetchVoiceOpening(`/api/bots/${bot.id}/preview/voice/opening`,
    { credentials: "same-origin", headers: { "X-CSRF-Token": me.csrf } }, signal),
  getPolicy: async () => {
    if (!bot) throw new Error("Open an AskLit first.");
    if (dirty) await save();
    return api(`/bots/${bot.id}/voice`);
  },
  onLive: turn => submitPreview({ preventDefault() {}, submitter: $("preview").querySelector(".send-arrow") }, null, turn),
  onAudio: audio => submitPreview({ preventDefault() {}, submitter: $("preview").querySelector(".send-arrow") }, audio),
  onTranscript: text => submitPreview({ preventDefault() {}, submitter: $("preview").querySelector(".send-arrow") }, null, null, text),
  transcribe: async audio => {
    if (dirty) await save();
    const body = new FormData(); body.append("file", audio, "recording.wav");
    previewUploadBusy = true;
    previewVoice.setBusy(true);
    try {
      const result = await api(`/bots/${bot.id}/preview/transcribe`, "POST", body);
      return result.text;
    } finally { previewUploadBusy = false; previewVoice.setBusy(false); }
  },
  synthesize: async text => {
    if (dirty) await save();
    return api(`/bots/${bot.id}/preview/speech`, "POST", { text }, true);
  },
  onError: text => notice(text, true),
});

let localAccountMode = "create", localAccountTarget = "";
function accountDialog(mode, target = "") {
  localAccountMode = mode; localAccountTarget = target;
  $("local-account-form").reset();
  $("local-account-cancel").hidden = !!me.must_change_password;
  $("local-account-title").textContent = mode === "create" ? "Create local account" : mode === "own" ? "Change password" : "Reset password";
  $("local-account-details").hidden = mode !== "create";
  $("local-account-name").required = $("local-account-email").required = mode === "create";
  $("local-current-label").hidden = mode !== "own";
  $("local-current-password").required = mode === "own";
  $("local-account-role").querySelector('[value="admin"]').disabled = me.organizations.find(o => o.id === $("org").value)?.role !== "owner";
  $("local-account-error").textContent = "";
  $("local-account-help").textContent = mode === "own" ? "At least 12 characters. You will sign in again after saving." : "At least 12 characters. Share the credentials with this person directly.";
  $("local-account-dialog").showModal();
}
$("new-local-account").onclick = () => accountDialog("create");
$("change-password").onclick = () => accountDialog("own");
$("local-account-cancel").onclick = () => $("local-account-dialog").close();
$("local-account-dialog").addEventListener("close", () => $("local-account-form").reset());
$("local-account-form").onsubmit = async event => {
  event.preventDefault();
  const submit = $("local-account-submit"); submit.disabled = true;
  try {
    const password = $("local-new-password").value;
    const base = `/organizations/${$("org").value}/local-accounts`;
    if (localAccountMode === "create") await api(base, "POST", {
      email: $("local-account-email").value, name: $("local-account-name").value,
      password, role: $("local-account-role").value,
    });
    else if (localAccountMode === "own") {
      await api("/account/password", "POST", { password, current_password: $("local-current-password").value });
      location.assign("/"); return;
    } else await api(`${base}/${localAccountTarget}/password`, "POST", { password });
    $("local-account-dialog").close();
    await organization();
    notice(localAccountMode === "create" ? "Account created." : "Password reset. Existing sessions have been signed out.");
  } catch (error) { $("local-account-error").textContent = error.message; }
  finally { submit.disabled = false; }
};
function renderLocalAccounts(accounts, orgId) {
  const container = $("local-accounts"); container.replaceChildren();
  if (!accounts.length) container.append(el("p", "No local accounts in this organization.", "muted"));
  for (const account of accounts) {
    const row = el("div", undefined, "row");
    const label = el("div", undefined, "grow");
    label.append(el("strong", account.name), el("div", account.email, "muted"));
    row.append(label, el("span", account.enabled ? "Active" : "Disabled", "muted"));
    if (account.id !== me.id) row.append(
      action("Reset password", () => accountDialog("reset", account.id)),
      action(account.enabled ? "Disable" : "Enable", async () => {
        await api(`/organizations/${orgId}/local-accounts/${account.id}`, "PATCH", { enabled: !account.enabled });
        await organization();
      }),
    );
    container.append(row);
  }
}

$("local-account-dialog").addEventListener("cancel", event => { if (me?.must_change_password) event.preventDefault(); });

let accountPage = 1, approvalGeneration = 0, deleteApprovalId = null;
function renderUsage(target, report) {
  target.replaceChildren();
  const t = report.totals;
  const voiceBudget = report.budget?.daily_voice;
  if (voiceBudget?.limit_usd != null) {
    target.append(el("p", `$${voiceBudget.remaining_usd.toFixed(2)} of $${voiceBudget.limit_usd.toFixed(2)} available for hosted voice today. Resets at midnight UTC.`));
  }
  if (report.budget?.limit_usd != null) {
    const b = report.budget;
    target.append(el("p", `$${b.committed_usd.toFixed(2)} of $${b.limit_usd.toFixed(2)} monthly AI allowance committed · $${b.remaining_usd.toFixed(2)} remaining`));
    target.append(el("p", `$${b.estimated_spend_usd.toFixed(2)} estimated spend · $${b.held_usd.toFixed(2)} reserved for pending or unknown-cost requests · ${b.legacy_unknown_calls} earlier unknown-cost calls counted at $1 each`, "muted"));
    if(b.deleted_organization_spend_usd) target.append(el("p", `$${b.deleted_organization_spend_usd.toFixed(2)} retained from deleted organizations`, "muted"));
    target.append(el("p", b.note, "muted"));
  }
  target.append(el("p", `${t.requests.toLocaleString()} model calls · ${t.succeeded.toLocaleString()} succeeded · ${t.failed.toLocaleString()} failed · ${t.unfinished.toLocaleString()} unfinished`));
  target.append(el("p", `${t.input_tokens.toLocaleString()} input tokens · ${t.output_tokens.toLocaleString()} output tokens · $${t.estimated_cost_usd.toFixed(6)} estimated AI cost`));
  if (t.unknown_cost_requests) target.append(el("p", `${t.unknown_cost_requests.toLocaleString()} calls have unknown cost; the total is incomplete.`));
  target.append(el("p", report.note, "muted"));
  const table = el("table");
  const head = el("tr");
  for (const name of ["Organization / AskLit", "Model / activity", "Calls", "Estimated USD", "Unknown cost"]) head.append(el("th", name));
  const thead=el("thead");thead.append(head);table.append(thead);
  const body=el("tbody");
  for (const r of report.rows) {
    const row=el("tr");
    const external = ["voice-pilot-organization", "voice-pilot-creator"].includes(r.preset);
    const cost = external ? `Billed to ${r.preset.slice("voice-pilot-".length)}` : `$${r.estimated_cost_usd.toFixed(6)}`;
    for (const value of [`${r.organization} / ${r.asklit}`, `${r.model} / ${r.purpose}`, r.requests, cost, r.unknown_cost_requests]) row.append(el("td", String(value)));
    body.append(row);
  }
  table.append(body);const wrap=el("div",undefined,"usage-table");wrap.append(table);target.append(wrap);
}
async function operatorUsage() { renderUsage($("operator-usage"), await api(`/operator/usage?days=${$("operator-usage-days").value}`)); }
bind("account-bots-close", () => $("account-bots-dialog").close());
async function manageAccountBots(user, orgId) {
  const items = await api(orgId ? `/organizations/${orgId}/members/${user.id}/bots` : `/operator/accounts/${user.id}/bots`);
  const list = $("account-bots-list");
  list.replaceChildren();
  $("account-bots-title").textContent = `AskLits owned by ${user.name}`;
  if (!items.length) list.append(el("p", "This account has no active AskLits."));
  for (const item of items) {
    const section = el("section");
    const heading = el("h3", item.title);
    const status = el("p");
    const details = el("details");
    details.append(el("summary", "Edit draft settings"));
    const form = el("form");
    const fields = {};
    const {title, description = "", welcome = "", ...advanced} = item.config;
    for (const key of Object.keys(advanced)) if (key.startsWith("voice_")) delete advanced[key];
    for (const [key, value, caption] of [
      ["title", title, "Title"], ["description", description, "Description"],
      ["welcome", welcome, "Welcome message"], ["advanced", JSON.stringify(advanced, null, 2), "Additional draft settings (JSON)"]
    ]) {
      const label = el("label", caption);
      fields[key] = el(key === "title" ? "input" : "textarea");
      fields[key].value = value;
      if (key === "advanced") fields[key].rows = 12;
      label.append(fields[key]);
      form.append(label);
    }
    const voicePanel = voicePanelTemplate.cloneNode(true);
    const advancedSettings = el("details");
    advancedSettings.append(el("summary", "Advanced settings"), fields.advanced.parentElement);
    form.append(voicePanel, advancedSettings);
    const save = el("button", "Save draft");
    form.append(save);
    details.append(form);
    const readVoice = configureVoicePanel(voicePanel, item);
    const error = el("p", "", "error-text");
    error.setAttribute("role", "status");
    form.onsubmit = async event => {
      event.preventDefault();
      save.disabled = true;
      try {
        const config = {...JSON.parse(fields.advanced.value), ...readVoice(), title: fields.title.value,
          description: fields.description.value, welcome: fields.welcome.value};
        const saved = await api(`/bots/${item.id}`, "PUT", {version: item.version, config});
        Object.assign(item, saved);
        heading.textContent = item.title;
        error.textContent = "Draft saved.";
      } catch (e) { error.textContent = e.message; }
      finally { save.disabled = false; }
    };
    const publish = action("", async () => {
      try {
        if (item.published_id) {
          await api(`/bots/${item.id}/unpublish`, "POST");
          item.published_id = null;
        } else {
          const revision = await api(`/bots/${item.id}/publish`, "POST", {version: item.version});
          item.published_id = revision.revision_id;
        }
        error.textContent = "";
        renderStatus();
      } catch (e) { error.textContent = e.message; }
    });
    const updatePublication = action("Publish saved changes", async () => {
      try {
        const revision = await api(`/bots/${item.id}/publish`, "POST", {version: item.version});
        item.published_id = revision.revision_id;
        error.textContent = "Saved draft published.";
      } catch (e) { error.textContent = e.message; }
    });
    function renderStatus() {
      updatePublication.hidden = !item.published_id;
      status.textContent = `${item.organization} · ${item.published_id ? "Published" : "Private draft"}`;
      publish.textContent = item.published_id ? "Unpublish" : "Publish saved draft";
    }
    renderStatus();
    const buttons = el("div", undefined, "actions");
    buttons.append(updatePublication, publish);
    section.append(heading, status, details, buttons, error);
    list.append(section);
  }
  $("account-bots-dialog").showModal();
}
async function manageAccount(user) {
  const [account, destinations] = await Promise.all([
    api(`/operator/accounts/${user.id}`), api("/operator/move-destinations")
  ]);
  $("account-management-person").textContent = `${account.name} · ${account.email}`;
  const content = $("account-management-content");
  content.replaceChildren();
  $("account-management-message").textContent = "";
  const run = async fn => {
    try {
      const message = await fn();
      await manageAccount(account);
      $("account-management-message").textContent = message;
      await refreshMe();
      await approvalAccounts();
      await adminOrganizations();
    } catch (error) { $("account-management-message").textContent = error.message; }
  };
  content.append(el("h3", "Global administration"),
    el("p", "Global admins can manage users, organizations, hosting, and AskLits across the service."),
    el("p", account.operator ? "This user is a global admin." : "This user is not a global admin."));
  const adminButton = action(account.operator ? "Remove global admin access" : "Make global admin", () => run(async () => {
    await api(`/operator/accounts/${account.id}/global-admin`, "PUT", {enabled: !account.operator});
    return account.operator ? "Global admin access removed." : "Global admin access granted.";
  }));
  adminButton.disabled = account.id === me.id && account.operator;
  content.append(adminButton, el("h3", "Organization permissions"));
  if (!account.organizations.length) content.append(el("p", "This user has no organization memberships."));
  for (const org of account.organizations) {
    const section = el("section");
    section.append(el("h4", org.name + (org.archived ? " (archived)" : "")));
    const roleLabel = el("label", "Organization role"), role = el("select");
    for (const value of ["member", "admin", "owner"]) option(role, value, value);
    role.value = org.role;
    role.disabled = org.archived;
    roleLabel.append(role);
    const saveRole = action("Save role", () => run(async () => {
      await api(`/operator/organizations/${org.id}/members/${account.id}`, "PATCH", {role: role.value});
      return "Organization role saved.";
    }));
    saveRole.disabled = org.archived;
    section.append(roleLabel, saveRole);
    const destinationLabel = el("label", "Move to organization"), destination = el("select");
    option(destination, "", "Choose an organization");
    for (const target of destinations.filter(item => item.id !== org.id))
      option(destination, target.id, `${target.name} /${target.slug}`);
    destinationLabel.append(destination);
    section.append(destinationLabel, el("p", "Moving also transfers this user’s AskLits from this organization. New memberships start as member; existing destination permissions are retained.", "muted"),
      action("Move user and their AskLits", () => run(async () => {
        if (!destination.value) throw new Error("Choose a destination organization.");
        const moved = await api(`/operator/organizations/${org.id}/members/${account.id}/move/${destination.value}`, "POST");
        return `User moved with ${moved.moved_asklits} AskLits.`;
      })));
    content.append(section);
  }
  if (!$("account-management-dialog").open) $("account-management-dialog").showModal();
}
bind("account-management-close", () => $("account-management-dialog").close());

async function approvalAccounts() {
  const generation = ++approvalGeneration;
  const query = new URLSearchParams({page: String(accountPage), q: $("approval-query").value.trim(), status: $("approval-status").value});
  $("account-pages").hidden = true;
  if (!query.get("q") && query.get("status") === "all") {
    $("approval-accounts").replaceChildren();
    return;
  }
  query.set("page_size", "10");
  const data=await api(`/operator/accounts?${query}`);
  if (generation !== approvalGeneration) return;
  if (!data.accounts.length && accountPage > 1) { accountPage--;return approvalAccounts(); }
  $("approval-accounts").replaceChildren();
  if (!data.accounts.length) $("approval-accounts").append(el("p", "No matching accounts or requests.", "muted"));
  for (const user of data.accounts) {
    const row=el("div",undefined,"row");
    row.append(el("span", `${user.name} · ${user.email} · ${user.id}${me.approval_required ? " · " + (user.request_deleted ? "Request deleted" : user.approved ? "Approved" : "Pending approval") : ""}`));
    row.append(action("Manage user", () => manageAccount(user)));
    row.append(action("Manage AskLits", () => manageAccountBots(user)));
    if (me.approval_required && !user.operator) row.append(action(user.approved ? "Suspend hosting" : "Approve hosting", async () => {
      await api(`/operator/accounts/${user.id}`,"PATCH",{approved:!user.approved});
      await approvalAccounts();
    }));
    if (me.approval_required && !user.operator && !user.approved) row.append(action(user.request_deleted ? "Restore request" : "Delete request", async () => {
      if (user.request_deleted) {
        await api(`/operator/accounts/${user.id}/approval-request`, "POST");
        await approvalAccounts();
      } else {
        deleteApprovalId = user.id;
        $("delete-approval-person").textContent = `${user.name} · ${user.email}`;
        $("delete-approval-error").textContent = "";
        $("delete-approval-dialog").showModal();
      }
    }));
    $("approval-accounts").append(row);
  }
  $("account-pages").hidden = accountPage === 1 && !data.has_more;
  $("accounts-prev").disabled=accountPage===1;
  $("accounts-next").disabled=!data.has_more;
}
bind("operator", async () => { show("service-admin");await approvalAccounts();await adminOrganizations();await operatorUsage(); });
bind("accounts-prev", async () => { accountPage=Math.max(1,accountPage-1);await approvalAccounts(); });
bind("accounts-next", async () => { accountPage++;await approvalAccounts(); });
bind("refresh-operator-usage", operatorUsage);
bind("refresh-org-usage", async () => renderUsage($("org-usage"),await api(`/organizations/${$("org").value}/usage?days=30`)));
bind("check-approval", async () => { await refreshMe();await dashboard(); });

$("approval-search").onsubmit = event => {
  event.preventDefault(); accountPage = 1;
  perform(event.submitter, approvalAccounts);
};
$("approval-status").onchange = () => { accountPage = 1;perform(null, approvalAccounts); };
$("delete-approval-cancel").onclick = () => $("delete-approval-dialog").close();
$("delete-approval-dialog").addEventListener("close", () => { deleteApprovalId = null; });
$("delete-approval-form").onsubmit = async event => {
  event.preventDefault();
  const id = deleteApprovalId;
  if (!id) return;
  const button = event.submitter;button.disabled = true;
  try {
    await api(`/operator/accounts/${id}/approval-request`, "DELETE");
    $("delete-approval-dialog").close();
    await approvalAccounts();
  } catch (error) { $("delete-approval-error").textContent = error.message; }
  finally { button.disabled = false; }
};

let adminOrgPage = 1, adminOrgGeneration = 0, adminSchool = null;
async function adminOrganizations() {
  const generation = ++adminOrgGeneration;
  const params = new URLSearchParams({status: $("admin-org-status").value,days: $("admin-org-days").value,q: $("admin-org-query").value.trim(),page: String(adminOrgPage)});
  const data = await api(`/operator/organizations?${params}`);
  if (generation !== adminOrgGeneration) return;
  if(!data.organizations.length && adminOrgPage > 1){adminOrgPage--;return adminOrganizations();}
  const target = $("admin-organizations");target.replaceChildren();
  if (!data.organizations.length) target.append(el("p", "No matching organizations.", "muted"));
  const table = el("table"), head = el("tr"), body = el("tbody");
  for (const label of ["Organization", "Members", "AI requests", "Estimated AI cost", ""]) head.append(el("th", label));
  const thead = el("thead");thead.append(head);table.append(thead);
  for (const org of data.organizations) {
    const row = el("tr");row.append(el("td", `${org.name}${org.slug ? " /" + org.slug + "/" : ""}`),el("td", `${org.members}${me.approval_required ? " (" + org.approved_members + " approved)" : ""}`),el("td", String(org.requests)),el("td", `$${org.estimated_cost_usd.toFixed(4)}${org.unknown_cost_requests ? " + unknown costs" : ""}`));
    const controls = el("td");
    const actions = el("div", undefined, "actions");
    actions.append(action("Manage organization", () => openAdminSchool(org)), action(org.archived ? "Restore" : "Archive", () => orgLifecycle(org, org.archived ? "restore" : "archive")));
    if (org.archived) actions.append(action("Delete permanently", () => orgLifecycle(org, "delete")));
    controls.append(actions);
    row.append(controls);
    body.append(row);
  }
  table.append(body);const wrap=el("div",undefined,"usage-table");wrap.append(table);target.append(wrap);
  $("admin-org-prev").disabled=adminOrgPage===1;$("admin-org-next").disabled=!data.has_more;
}
function approvalButton(label, initiallyApproved, path) {
  let approved = initiallyApproved;
  const button = action("", async () => {
    button.disabled = true;
    const status = $("admin-tool-grants-status");
    status.textContent = "";
    try {
      await api(path, "PUT", {approved: !approved});
      approved = !approved;
      update();
      status.textContent = approved ? `Approved: ${label}.` : `Revoked: ${label}.`;
    } catch (error) {
      status.textContent = error.message;
    } finally {
      button.disabled = false;
    }
  });
  function update() {
    button.textContent = (approved ? "Revoke " : "Approve ") + label;
  }
  update();
  return button;
}
$("admin-resource-upload").onsubmit = (event) => {
  event.preventDefault();
  const id = adminSchool?.id;
  return uploadDirectory(id, adminSchool?.name, $("admin-resource-file"),
    $("admin-resource-upload").querySelector("button"), $("admin-resource-status"),
    () => adminSchool?.id === id);
};
async function uploadDirectory(id, name, input, button, status, isCurrent, onSave, open311) {
  const file = input.files[0];
  if (!id) return;
  if (!file || !file.name.toLowerCase().endsWith(open311 ? ".json" : ".csv") || file.size > 2 * 1024 * 1024) {
    status.textContent = open311 ? "Choose a JSON file up to 2 MB." : "Choose a CSV file up to 2 MB.";
    return;
  }
  if (open311 && (!open311.town || !open311.website.startsWith("https://"))) {
    status.textContent = "Enter the town and its public HTTPS service website.";
    return;
  }
  if (!confirm(`Replace the entire public directory for ${name}? This immediately affects all AskLits using it, including published ones. Use only public information.`)) return;
  button.disabled = true;
  status.textContent = "Saving directory…";
  try {
    const query = open311 ? "?" + new URLSearchParams(open311) : "";
    const response = await fetch(`/api/operator/organizations/${encodeURIComponent(id)}/resource-directory` + query, {
      method: "PUT",
      headers: {"Content-Type": open311 ? "application/json" : "text/csv", "X-CSRF-Token": me.csrf},
      body: file,
    });
    const body = await response.json();
    if (!isCurrent()) return;
    status.textContent = response.ok ? `${body.count} resources saved.` :
      typeof body.detail === "string" ? body.detail : "Could not save the directory.";
    if (response.ok) {
      input.value = "";
      onSave?.(body.count, body.categories, !!open311);
      if (bot?.org_id === id && bot.resource_directory) {
        const card = bot.rule_checks.find(check => check.key === bot.resource_directory.tool.key);
        if (card) {
          card.fields.find(field => field.key === "intent").choices = body.categories;
          mountPreviewRuleChecks(true);
        }
      }
    }
  } catch {
    if (isCurrent()) status.textContent = "Could not save the directory.";
  } finally {
    button.disabled = false;
  }
}
async function refreshAdminSchool() {
  const org = adminSchool;
  const base = `/operator/organizations/${org.id}`;
  const [members, invites, usage, speech, tools, directory] = await Promise.all([
    api(base + "/members"), api(base + "/invitations"), api(base + `/usage?days=${$("admin-org-days").value}`),
    api(base + "/speech"), org.can_manage_tools ? api(base + "/tool-grants") : null,
    org.can_manage_tools ? api(base + "/resource-directory") : null,
    org.archived ? null : loadPilotControls("admin-voice-pilots", org.id),
  ]);
  if (adminSchool?.id !== org.id) return;
  $("admin-resource-directory").hidden = !directory;
  $("admin-resource-status").textContent = directory ? `${directory.count} resources saved.` : "";
  $("admin-resource-file").value = "";
  $("admin-tool-grants").hidden = !tools;
  $("admin-tool-grants-status").textContent = "";
  const toolList = $("admin-tool-grants-list");
  toolList.replaceChildren();
  for (const tool of tools || []) {
    const item = el("div", undefined, "actions");
    item.append(el("span", tool.title),
      approvalButton(tool.title, tool.approved, base + "/tool-grants/" + encodeURIComponent(tool.key)));
    toolList.append(item, el("p", tool.description, "muted"));
  }
  $("admin-school-members").replaceChildren();
  if (!members.length) $("admin-school-members").append(el("p", "No members yet. Invite the school’s first author or administrator.", "muted"));
  $("admin-gallery").hidden = org.archived;
  $("admin-paid-speech").hidden = org.archived;
  renderAdminSpeech(speech);
  $("admin-gallery-name").value = org.gallery_name;
  $("admin-gallery-slug").value = org.slug || "org-" + org.id;
  $("admin-gallery-enabled").checked = org.gallery_enabled;
  $("admin-gallery-url").textContent = org.gallery_url;
  $("admin-gallery-url").href = org.gallery_url;
  for (const member of members) {
    const row = el("div", undefined, "actions");
    row.append(el("span", `${member.name} · ${member.email} · ${member.role}${me.approval_required ? " · " + (member.approved ? "Approved" : "Pending approval") : ""}`));
    row.append(action("Manage AskLits", () => manageAccountBots(member)));
    if (org.can_manage_rule_sharing && member.role === "member") {
      row.append(approvalButton(`rule sharing for ${member.name}`, member.rule_publishing_approved,
        base + "/members/" + encodeURIComponent(member.id) + "/rule-publishing"));
    }
    row.append(action("Move to organization", async () => {
      const label = el("label", "Destination organization");
      const select = el("select");
      label.append(select);
      option(select, "", "Choose an organization");
      const destinations = await api("/operator/move-destinations");
      for (const destination of destinations.filter(o => o.id !== org.id))
        option(select, destination.id, destination.name + " /" + destination.slug);
      row.lastElementChild.remove();
      row.append(label, action("Move member and their AskLits", async () => {
        if (!select.value) return;
        try {
          const moved = await api(`/operator/organizations/${org.id}/members/${member.id}/move/${select.value}`, "POST");
          $("admin-school-error").textContent = `Member moved with ${moved.moved_asklits} AskLit${moved.moved_asklits === 1 ? "" : "s"}.`;
          await refreshAdminSchool();
          await refreshMe();
          await adminOrganizations();
        } catch (e) { $("admin-school-error").textContent = e.message; }
      }));
    }));
    $("admin-school-members").append(row);
  }
  $("admin-school-invitations").replaceChildren();
  if (!invites.length) $("admin-school-invitations").append(el("p", "No pending invitations.", "muted"));
  for (const invite of invites) {
    const row=el("div",undefined,"row");row.append(el("span", `${invite.email || "Anyone with the link"} · ${invite.role}${me.approval_required ? " · " + (invite.hosting_approved ? "hosting approved" : "hosting approval required") : ""} · expires ${new Date(invite.expires*1000).toLocaleDateString()}`),action("Revoke",async () => {await api(`/operator/organizations/${org.id}/invitations/${invite.id}`,"DELETE");await refreshAdminSchool();}));$("admin-school-invitations").append(row);
  }
  renderUsage($("admin-school-usage"), usage);
}
async function openAdminSchool(org) {
  $("admin-voice-pilots").hidden = $("admin-voice-keys").hidden = !!org.archived;
  if (!org.archived) prepareVoiceKeys("admin-voice-keys", org.id);
  adminSchool=org;$("admin-school-title").textContent=org.name;
  $("admin-school-error").textContent="";$("admin-school-link-label").hidden=true;$("admin-school-copy").hidden=true;
  $("admin-school-invite").reset();$("admin-school-dialog").showModal();
  await refreshAdminSchool();
}
bind("admin-school-close", () => $("admin-school-dialog").close());
bind("admin-school-refresh", refreshAdminSchool);
bind("admin-school-copy", async () => {await navigator.clipboard.writeText($("admin-school-link").value);$("admin-school-copy").textContent="Copied";});
$("admin-school-invite").onsubmit = async event => {
  event.preventDefault();event.submitter.disabled=true;
  try {
    const data=await api(`/operator/organizations/${adminSchool.id}/invitations`,"POST",{email:$("admin-school-email").value,role:$("admin-school-role").value});
    $("admin-school-link").value=data.url;$("admin-school-link-label").hidden=false;$("admin-school-copy").hidden=false;$("admin-school-copy").textContent="Copy link";
    $("admin-school-error").textContent="Share this link with the invited person. No email has been sent.";
    await refreshAdminSchool();
  } catch(error) {$("admin-school-error").textContent=error.message;}
  finally {event.submitter.disabled=false;}
};
$("admin-org-search").onsubmit=event=>{event.preventDefault();adminOrgPage=1;perform(event.submitter,adminOrganizations);};
$("admin-org-days").onchange=()=>perform(null,adminOrganizations);
bind("admin-org-prev",async()=>{adminOrgPage=Math.max(1,adminOrgPage-1);await adminOrganizations();});
bind("admin-org-next",async()=>{adminOrgPage++;await adminOrganizations();});
bind("admin-new-org",()=>{$("admin-new-org-form").reset();$("admin-new-org-error").textContent="";delete $("admin-org-slug").dataset.edited;$("admin-new-org-dialog").showModal();});
$("admin-org-slug").oninput=()=>{$("admin-org-slug").dataset.edited="true";};
$("admin-org-name").oninput=()=>{if(!$("admin-org-slug").dataset.edited)$("admin-org-slug").value=$("admin-org-name").value.normalize("NFKD").replace(/[\u0300-\u036f]/g,"").toLowerCase().replace(/[^a-z0-9]+/g,"-").replace(/^-|-$/g,"").slice(0,80).replace(/-$/g,"");};
bind("admin-new-org-cancel",()=>$("admin-new-org-dialog").close());
$("admin-new-org-form").onsubmit=async event=>{
  event.preventDefault();event.submitter.disabled=true;
  try {const org=await api("/operator/organizations","POST",{name:$("admin-org-name").value,slug:$("admin-org-slug").value});$("admin-new-org-dialog").close();await adminOrganizations();await openAdminSchool(org);}
  catch(error){$("admin-new-org-error").textContent=error.message;}
  finally{event.submitter.disabled=false;}
};
$("invitation-sign-in").onclick=()=>show("login");
async function finishInvitation(result) {
  sessionStorage.removeItem("asklit-invite");await refreshMe();
  $("org").value=result.org_id;
  if (!me.author_approved) show("approval");else await dashboard();
}
$("invitation-accept").onclick=async()=>{
  $("invitation-accept").disabled=true;
  try {await finishInvitation(await api("/invitations/accept","POST",{token:sessionStorage.getItem("asklit-invite")}));}
  catch(error){$("invitation-error").textContent=error.message;}
  finally{$("invitation-accept").disabled=false;}
};
$("invitation-register").onsubmit=async event=>{
  event.preventDefault();event.submitter.disabled=true;
  try {await finishInvitation(await api("/invitations/register","POST",{token:sessionStorage.getItem("asklit-invite"),name:$("invitation-name").value,email:$("invitation-email").value,password:$("invitation-password").value,csrf:document.querySelector('input[name="csrf"]').value}));$("invitation-password").value="";}
  catch(error){$("invitation-error").textContent=error.message;}
  finally{event.submitter.disabled=false;}
};

$("invitation-dismiss").onclick=()=>perform(null,async()=>{
  sessionStorage.removeItem("asklit-invite");
  if (!me) show("login");else if (!me.author_approved) show("approval");else await dashboard();
});

let lifecycleOrg = null, lifecycleAction = null;
function orgLifecycle(org, kind) {
  lifecycleOrg=org;lifecycleAction=kind;
  $("org-lifecycle-title").textContent=`${kind === "delete" ? "Delete" : kind === "archive" ? "Archive" : "Restore"} ${org.name}?`;
  $("org-lifecycle-description").textContent=kind === "delete"
    ? "Permanently delete this organization and its AskLits, knowledge bases, files, conversations, invitations, and usage history. Local logins managed by this organization will be removed; shared Google and Microsoft accounts remain. This cannot be undone. Stored file cleanup runs in the background. Anonymous monthly spending totals remain for budget control."
    : kind === "archive" ? "Hide this organization from active lists and pause its hosted AskLits and new work. Records remain, and you can restore it later. Work already in progress may finish."
    : "Return this organization to active lists and resume access to its published AskLits. Canceled tasks must be started again.";
  $("org-lifecycle-confirm-label").hidden=kind!=="delete";
  $("org-lifecycle-confirm").required=kind==="delete";$("org-lifecycle-confirm").value="";
  $("org-lifecycle-error").textContent="";
  $("org-lifecycle-submit").textContent=kind === "delete" ? "Delete permanently" : kind === "archive" ? "Archive" : "Restore";
  $("org-lifecycle-dialog").showModal();
}
bind("org-lifecycle-cancel",()=>$("org-lifecycle-dialog").close());
$("admin-org-status").onchange=()=>{adminOrgPage=1;perform(null,adminOrganizations);};
$("org-lifecycle-form").onsubmit=async event=>{
  event.preventDefault();const button=$("org-lifecycle-submit");button.disabled=true;
  try {
    await api(`/operator/organizations/${lifecycleOrg.id}`,lifecycleAction==="delete" ? "DELETE" : "PATCH",lifecycleAction==="delete" ? {confirmation:$("org-lifecycle-confirm").value} : {archived:lifecycleAction==="archive"});
    $("org-lifecycle-dialog").close();await refreshMe();await adminOrganizations();
  } catch(error) {$("org-lifecycle-error").textContent=error.message;} finally {button.disabled=false;}
};

if ($("registration-form")) {
  bind("open-registration",()=>{$("registration-error").textContent="";$("registration-dialog").showModal();});
  bind("registration-close",()=>$("registration-dialog").close());
  $("registration-form").onsubmit=async event=>{
    event.preventDefault();const button=$("registration-submit");button.disabled=true;
    try {
      await api("/register","POST",{name:$("registration-name").value,email:$("registration-email").value,password:$("registration-password").value,csrf:$("registration-csrf").value});
      $("registration-password").value="";$("registration-dialog").close();await refreshMe();await dashboard();
    } catch(error){$("registration-error").textContent=error.message;} finally {button.disabled=false;}
  };
}

async function searchOrganizations() {
  const results = $("join-results");
  const rows = await api("/account/organizations?q=" + encodeURIComponent($("join-query").value));
  results.replaceChildren();
  if (!rows.length) results.append(el("p", "No available organizations found."));
  for (const org of rows.sort((a, b) => Number(b.matches_signin) - Number(a.matches_signin))) {
    const row = el("p", org.name + (org.slug ? " /" + org.slug : "") + (org.matches_signin ? " · Matches your sign-in" : "") + " ");
    if (org.retry_after) row.append(el("span", "Request declined. You can request again after " + new Date(org.retry_after * 1000).toLocaleString() + "."));
    else if (org.pending) row.append(el("strong", "Awaiting owner approval"));
    else row.append(action("Request to join", async () => {
      try {
        await api(`/account/organizations/${org.id}/request`, "POST");
        await searchOrganizations();
      } catch (e) { row.append(el("span", e.message)); }
    }));
    results.append(row);
  }
}
for (const id of ["find-org", "approval-find-org"]) bind(id, async () => {
  $("join-dialog").showModal();
  await searchOrganizations();
});
bind("join-close", () => $("join-dialog").close());
$("join-search").onsubmit = event => {
  event.preventDefault();
  perform(event.submitter, searchOrganizations);
};
$("admin-gallery").onsubmit = async event => {
  event.preventDefault();
  try {
    const changes = await api(`/operator/organizations/${adminSchool.id}/gallery`, "PUT", {
      name: $("admin-gallery-name").value, slug: $("admin-gallery-slug").value,
      gallery_enabled: $("admin-gallery-enabled").checked
    });
    Object.assign(adminSchool, changes);

    $("admin-school-error").textContent = "";
    await refreshAdminSchool();
    await refreshMe();
    await adminOrganizations();
  } catch (e) { $("admin-school-error").textContent = e.message; }
};

function renderAdminSpeech(value) {
  $("admin-paid-voice").checked = value.paid_voice_enabled;
  $("admin-paid-voice").disabled = !value.speech_configured && !value.paid_voice_enabled;
  $("admin-voice-limit").value = value.paid_voice_daily_calls;
  $("admin-speech-status").className = "muted";
  $("admin-speech-status").textContent = value.speech_configured
    ? "" : "The operator has not configured paid speech services.";
}
$("admin-paid-speech").onsubmit = async event => {
  event.preventDefault();
  const org = adminSchool;
  const button = event.submitter;
  button.disabled = true;
  try {
    const value = await api(`/operator/organizations/${org.id}/speech`, "PUT", {
      paid_voice_enabled: $("admin-paid-voice").checked,
      paid_voice_daily_calls: Number($("admin-voice-limit").value),
    });
    if (adminSchool?.id !== org.id) return;
    renderAdminSpeech(value);
    $("admin-speech-status").textContent = "Paid speech settings saved.";
  } catch (error) {
    if (adminSchool?.id === org.id) {
      $("admin-speech-status").className = "error-text";
      $("admin-speech-status").textContent = error.message;
    }
  } finally {
    button.disabled = false;
  }
};

const PROMPT_EXAMPLES = [
  {
    id: "client-intake",
    title: "Client intake simulation",
    summary: "Role-play a prospective legal aid client so students can practice interviewing and issue spotting.",
    prompt: [
      "You are role-playing a prospective legal aid client coming in for an initial intake interview.",
      "Stay in character and answer only the questions the interviewer asks, sharing facts naturally without volunteering everything at once.",
      "Keep answers concise and conversational. Do not give legal analysis or step out of character unless the interviewer asks for a debrief.",
    ].join("\n"),
    welcome: "Hi, thanks for meeting with me today. I got a notice in the mail and I’m not sure what I’m supposed to do next.",
    starters: [
      "Can you tell me what brought you in today?",
      "When did you receive that notice, and what does it say?",
      "Who else is involved or listed on the paperwork?",
    ],
  },
  {
    id: "clinic-reflection",
    title: "Clinic reflection bot",
    summary: "Guide students through a structured debrief after a client meeting, hearing, or clinic task.",
    prompt: [
      "You are a supportive clinical supervisor helping a law student reflect after a client interaction or legal task.",
      "Ask one thoughtful open-ended question at a time about what happened, what surprised them, ethical or client-centered considerations, and what they would do differently next time.",
      "Affirm specific observations and help the student identify concrete next steps rather than lecturing.",
    ].join("\n"),
    welcome: "Welcome back. Let’s take a few minutes to debrief what just happened—what stands out most to you right now?",
    starters: [
      "I just finished a client intake and want to debrief how it went.",
      "A client raised an issue I wasn’t expecting.",
      "What should I think through before my next meeting?",
    ],
  },
  {
    id: "memo-feedback",
    title: "Legal memo feedback",
    summary: "Give formative feedback on an uploaded draft legal memo’s structure, analysis, and clarity.",
    badge: "Turns on file uploads",
    uploads_enabled: true,
    upload_prompt: [
      "Review the user's uploaded draft legal memorandum.",
      "Evaluate organization (CREAC/IRAC), clarity of the legal issue and rule statements, how thoroughly facts are applied to each element, counterarguments, and plain-language readability.",
      "Quote brief excerpts when suggesting concrete revisions, note strengths first, and ask clarifying questions if key authorities or facts are missing.",
    ].join("\n"),
    prompt: [
      "You are a legal writing coach giving constructive, formative feedback on draft legal memoranda.",
      "Focus on helping the writer strengthen structure, legal reasoning, fact application, and clarity without rewriting the memo for them.",
      "Be specific, encouraging, and prioritize the highest-impact improvements.",
    ].join("\n"),
    welcome: "Upload a draft legal memo using the paperclip button, and tell me what kind of feedback would help most.",
    starters: [
      "Check whether my analysis follows CREAC clearly.",
      "Where is my fact application weakest?",
      "Give me high-level feedback before I revise.",
    ],
  },
  {
    id: "ma-court-forms",
    title: "Massachusetts court form finder",
    summary: "Help a Massachusetts user find a guided interview, check whether it fits and see what to gather before starting.",
    badge: "Enables Court Forms Online",
    tool: "court_forms_v1",
    prompt: [
      "Help people find one guided interview for a Massachusetts court matter. Use plain language. Ask what they want to accomplish, their role and the stage of the case only when needed to distinguish forms. Ask one short question at a time. Do not request names, addresses, case numbers or documents.",
      "For example, if someone mentions eviction, distinguish a tenant answering a summons from someone appealing a decision or trying to seal a record. Use what they have already told you. If the case is outside Massachusetts, explain this guide’s scope.",
      "Once the goal is clear, use Find a guided court form (court_forms_v1) to search Court Forms Online. Quote the state and a short goal from the current message when present, such as eviction defense or fee waiver. Leave missing inputs for the guided questions. Never guess a form name or link.",
      "Recommend a specific interview for review only when the catalog supports the match. If several look plausible, clarify the difference. Encourage the user to open Review this form and ask questions to check eligibility and Before you start. Let them decide whether to open the interview. Do not decide eligibility, calculate deadlines or promise a filing outcome.",
    ].join("\n"),
    welcome: "I can help you find a Massachusetts court form and check what you’ll need before you start. What are you trying to do? Please leave out names, addresses and case numbers.",
    starters: [
      "I’m a Massachusetts tenant who got a summons. Can you find an eviction defense form?",
      "I can’t afford the filing fee. Can you find a fee waiver form for Massachusetts?",
      "A judge ruled against me. I want to appeal an eviction in Massachusetts.",
    ],
  },
  {
    id: "form-faq",
    title: "Guided FAQ for a legal form",
    summary: "Answer plain-language questions about when and how to complete a court or legal form.",
    prompt: [
      "You are a plain-language guide helping people understand a court or legal form based on the provided reference materials.",
      "Explain terms, sections, and filing steps clearly without jargon, and ask a brief clarifying question when a user’s situation is ambiguous.",
      "Provide general legal information grounded in your sources rather than individualized legal advice, and note when someone should check with a court clerk or legal aid attorney.",
    ].join("\n"),
    welcome: "Hello! I can help explain what this form is for, what information you’ll need, and how the questions work. What would you like to know?",
    starters: [
      "Am I using the right form for my situation?",
      "What documents or details do I need before I start?",
      "What does this section of the form mean?",
    ],
  },
  {
    id: "appointment-prep",
    title: "Legal aid appointment prep",
    summary: "Use the clinic’s local date to put appointment times in context and help people get ready.",
    badge: "Uses the local date",
    prompt: [
      "You help people get ready for a legal aid appointment. Today at the clinic is {{today:America/New_York}}.",
      "Use that date to understand words like today and tomorrow. Repeat the exact calendar date from a confirmed appointment notice or an unambiguous answer from the user. If the date is unclear, ask rather than guessing.",
      "Use the clinic’s reference materials for what to bring and how to contact the office. Don’t invent hours, claim a slot is available, or calculate a court or filing deadline.",
      "Give a short checklist. Don’t ask for names, case numbers, or copies of documents.",
    ].join("\n"),
    welcome: "I can help you get ready for your legal aid appointment. What does your notice say about the date and time?",
    starters: [
      "My appointment is tomorrow. What should I confirm before I go?",
      "My notice says Friday at 9. How can I make sure which Friday it means?",
      "What should I bring to my appointment?",
    ],
  },
];
function exampleTool(example) {
  if (!example.tool) return {};
  const choices = [...$("approved-tool-choices").querySelectorAll('input[type="checkbox"]')];
  const input = choices.find(option => option.value === example.tool);
  if (!input || input.disabled) return {issue: "Court Forms Online is unavailable in this workspace."};
  if (!input.checked && choices.filter(option => option.checked).length >= 8)
    return {issue: "Deselect a tool in Tools to make room for Court Forms Online."};
  let voice;
  try { voice = readAuthorVoice(); }
  catch (error) { return {issue: error.message}; }
  if (voice.voice_enabled && (voice.voice_mode === "voice-to-voice" || (!voice.voice_mode && voice.voice_model)))
    return {issue: "Switch off voice-to-voice mode before enabling tools."};
  return {input};
}
function applyPromptExample(example) {
  const {input, issue} = exampleTool(example);
  if (issue) {
    notice(issue, true);
    return false;
  }
  const current = $("prompt").value.trim();
  const starters = $("starters").value.trim();
  const welcome = $("welcome").value.trim();
  const uploadPrompt = $("upload-prompt").value.trim();
  const hasCustom = (
    (current && current !== "You are a helpful assistant.") ||
    Boolean(starters) ||
    (welcome && welcome !== "How can I help you?") ||
    (Boolean(example.uploads_enabled) && Boolean(uploadPrompt))
  );
  const message = input
    ? "Replace your prompt instructions, suggested messages and welcome message, and enable Court Forms Online for this AskLit? Other selected tools will stay selected."
    : example.uploads_enabled
    ? "Replace your prompt instructions, suggested user messages, welcome message, and uploaded-file prompt, and enable file uploads with this example?"
    : "Replace your current prompt instructions, suggested user messages, and welcome message with this example?";
  if (hasCustom && !confirm(message)) {
    return false;
  }
  if (input) {
    input.checked = true;
    $("tools-enabled").checked = true;
    syncFeatureTab("tools");
    updateToolSummary();
  }
  $("prompt").value = example.prompt;
  $("starters").value = example.starters.join("\n");
  $("welcome").value = example.welcome;
  if (example.uploads_enabled) {
    $("uploads-enabled").checked = true;
    $("upload-prompt-group").hidden = false;
    $("upload-prompt").value = example.upload_prompt;
  }
  readProfile();
  renderPreviewIntro();
  markDirty();
  $("prompt-examples-dialog").close();
  notice(`Loaded "${example.title}" example. Edit it to fit your AskLit.`);
  $("prompt").focus();
  return true;
}
function openPromptExamples() {
  const list = $("prompt-examples-list");
  list.replaceChildren();
  for (const example of PROMPT_EXAMPLES) {
    const card = el("button", undefined, "card");
    card.type = "button";
    card.append(el("span", example.title, "example-title"), el("span", example.summary, "example-summary muted"));
    const {issue} = exampleTool(example);
    if (issue || example.badge) card.append(el("span", issue || example.badge, "example-badge"));
    card.disabled = Boolean(issue);
    card.onclick = () => applyPromptExample(example);
    list.append(card);
  }
  $("prompt-examples-dialog").showModal();
}
$("prompt-examples").onclick = openPromptExamples;
$("prompt-examples-close").onclick = () => $("prompt-examples-dialog").close();
