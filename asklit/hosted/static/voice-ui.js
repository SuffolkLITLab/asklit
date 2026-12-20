/* Small DOM adapter; the voice lifecycle is shared with the static React client. */
function mountVoicePanel(prefix, options) {
  const node = suffix => document.getElementById(prefix + "-voice-" + suffix);
  const toggle = node("toggle");
  const toggleHome = toggle.parentNode;
  const toggleNext = toggle.nextSibling;
  const panelActions = node("type").parentNode;
  let answer = "", answerSources = [], answerId = "", answerAudio = null, busy = false, unavailable = false, active = false, persona = "neutral";
  let policy = {}, browserFallback = false;
  let diagnosticCount = 0, lastDiagnostic = "", lastDiagnosticTime = 0;
  function reportFailure(stage, error) {
    if (!options.reportDiagnostic || diagnosticCount >= 10) return;
    const known = ['NotAllowedError', 'NotFoundError', 'NotReadableError', 'SecurityError', 'NotSupportedError', 'AbortError', 'TimeoutError', 'NetworkError'];
    const category = known.includes(error?.name) ? error.name : "other";
    const key = stage + ":" + category;
    if (key === lastDiagnostic && Date.now() - lastDiagnosticTime < 5000) return;
    lastDiagnostic = key; lastDiagnosticTime = Date.now(); diagnosticCount++;
    // Never send error messages, transcripts, audio, URLs, or browser identifiers.
    Promise.resolve().then(() => options.reportDiagnostic({ stage, error: category }))
      .catch(() => {}); // Diagnostics must never interrupt voice or retry themselves.
  }
  const live = () => !!policy.voice_model;
  const config = () => ({ opening: options.opening(), mode: live() ? "voice-to-voice" : "browser", listenMode: policy.listen_mode, speakMode: policy.speak_mode, loop: true,
    readReplies: true, lang: node("lang").value || navigator.language, persona });
  const voice = AskLitVoice.createVoiceController({
    workletUrl: "/static/voice-worklet.js",
    getPolicy: options.getPolicy,
    getOpening: options.getOpening,
    transcribe: options.transcribe,
    synthesize: text => options.synthesize(text, answerId),
    onTranscript: options.onTranscript,
    onAudio: options.onAudio,
    onLive: options.onLive,
    onError: options.onError,
    onDiagnostic: reportFailure,
    onState: state => {
      const hadFocus = document.activeElement === toggle;
      active = state.active;
      const form = document.getElementById(prefix === "chat" ? "chat-send" : "preview");
      form.hidden = active;
      const starters = document.getElementById(prefix + "-starters");
      if (starters) starters.hidden = active;
      node("panel").classList.toggle("voice-conversation", active);
      node("type").hidden = !active;
      node("play").hidden = active || (live() && !answerAudio);
      node("lang").closest("details").hidden = active || live() || policy.listen_mode === "service";
      if (browserFallback !== state.browserFallback) {
        browserFallback = state.browserFallback;
        hint();
      }
      node("label").textContent = active ? "End voice" : state.stopReason ? "Resume voice" : "Start voice";
      toggle.disabled = (busy || unavailable) && !active;
      if (active && toggle.parentNode !== panelActions) {
        panelActions.prepend(toggle);
        if (hadFocus) toggle.focus();
      } else if (!active && toggle.parentNode !== toggleHome) {
        toggleHome.insertBefore(toggle, toggleNext);
        if (hadFocus) toggle.focus();
      }
      const activity = node("activity");
      activity.dataset.phase = state.stopReason ? "paused" : state.stage.replace("…", "").toLowerCase();
      activity.dataset.reason = state.stopReason || "";
      activity.tabIndex = state.stopReason ? 0 : -1;
      activity.setAttribute("aria-label", state.stopReason ? "Mic off. " + state.stopReason : state.stage);
      node("status").textContent = state.stopReason ? "Mic off" : state.stage === "Responding…" ? "Speaking…" : state.stage;
      node("finish").hidden = !(active && (live() || policy.listen_mode === "service") && state.canFinish);
      node("play").disabled = busy || active || !answer;
    },
  });
  node("toggle").onclick = async () => {
    if (active) return voice.stop();
    try {
      setPolicy(await options.getPolicy());
      if (!unavailable && policy.enabled !== false) await voice.start(config(), policy);
    } catch (e) { reportFailure("policy", e); voice.stop(e.message); options.onError(e.message); }
  };
  node("type").onclick = () => {
    voice.stop();
    document.getElementById(prefix === "chat" ? "chat-question" : "question").focus();
  };
  node("play").onclick = () => void voice.read(answer, config(), answerSources, answerAudio);
  node("finish").onclick = () => voice.finish();
  function hint() {
    const el = node("hint");
    if (!el) return;
    el.textContent = unavailable ? "Voice is currently unavailable. You can type your question." : "";
    el.hidden = !unavailable;
  }
  for (const key of ["lang"]) node(key).onchange = () => { voice.stop(); hint(); };
  const poll = setInterval(async () => {
    if (!active) return;
    try { setPolicy(await options.getPolicy()); }
    catch (e) { reportFailure("policy", e); voice.stop(e.message); options.onError(e.message); }
  }, 15000);
  function setPolicy(next) {
    if (active && ["voice_model", "listen_mode", "speak_mode", "enabled"].some(k => next[k] !== policy[k])) voice.stop();
    policy = next;
    if (!unavailable && policy.voice_unavailable) reportFailure("policy");
    unavailable = !!policy.voice_unavailable;
    if (unavailable || policy.enabled === false) voice.stop();
    persona = policy.persona || "neutral";
    toggle.hidden = policy.enabled === false;
    document.getElementById(prefix + "-voice-panel").hidden = policy.enabled === false;
    node("toggle").disabled = (busy || unavailable) && !active;
    node("lang").closest("details").hidden = active || live() || policy.listen_mode === "service";
    node("play").hidden = active || (live() && !answerAudio);
    hint();
  }
  window.addEventListener("pagehide", () => { clearInterval(poll); voice.destroy(); });
  return {
    reportFailure,
    stop: reason => voice.stop(reason),
    fallback: error => voice.fallback(error),
    wait: () => voice.wait(),
    isActive: voice.isActive,
    reply: voice.reply,
    guidedReply(text, spoken) {
      // Guided replies have no server Turn for paid playback. Never replay
      // an earlier turn or forward private form values to a speech provider.
      const service = policy.speak_mode === "service" && !browserFallback;
      this.setAnswer(service ? "" : text);
      if (!spoken) return;
      if (service) {
        voice.stop();
        options.onError("Read the check in chat and type your next answer.");
        return;
      }
      return voice.reply(text, []);
    },
    streamPlayback: voice.streamPlayback,
    setBusy(value) {
      busy = value;
      node("toggle").disabled = (busy || unavailable) && !active;
      node("play").disabled = busy || active || !answer;
    },
    setAnswer(text, id = "", sources = [], audio = null) { answerAudio = audio; node("play").hidden = active || (live() && !audio); answer = text; answerId = id; answerSources = sources; node("play").disabled = busy || active || !answer; },
    setPolicy,
  };
}
