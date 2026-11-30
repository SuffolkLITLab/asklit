/* Small DOM adapter; the voice lifecycle is shared with the static React client. */
function mountVoicePanel(prefix, options) {
  const node = suffix => document.getElementById(prefix + "-voice-" + suffix);
  let answer = "", answerSources = [], answerId = "", answerAudio = null, busy = false, unavailable = false, active = false, persona = "neutral";
  let policy = {}, browserFallback = false;
  const live = () => !!policy.voice_model;
  const config = () => ({ opening: options.opening(), mode: live() ? "voice-to-voice" : "browser", listenMode: policy.listen_mode, speakMode: policy.speak_mode, loop: node("loop").checked,
    readReplies: live() || node("read").checked, lang: node("lang").value || navigator.language, persona });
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
    onState: state => {
      active = state.active;
      if (browserFallback !== state.browserFallback) {
        browserFallback = state.browserFallback;
        hint();
      }
      node("label").textContent = active ? "Stop voice" : "Start voice";
      node("toggle").disabled = (busy || unavailable) && !active;
      if (node("status").textContent !== state.stage) {
        node("activity").dataset.phase = state.stage.replace("…", "").toLowerCase();
        node("status").textContent = state.stage;
      }
      node("finish").hidden = !(active && (live() || policy.listen_mode === "service") && state.canFinish);
      node("play").disabled = busy || active || !answer;
    },
  });
  node("toggle").onclick = async () => {
    if (active) return voice.stop();
    try {
      setPolicy(await options.getPolicy());
      if (!unavailable && policy.enabled !== false) await voice.start(config(), policy);
    } catch (e) { options.onError(e.message); }
  };
  node("play").onclick = () => void voice.read(answer, config(), answerSources, answerAudio);
  node("finish").onclick = () => voice.finish();
  function hint() {
    node("hint").textContent = browserFallback ? "Using browser voice for this session." : unavailable ? "Voice is currently unavailable. You can type your question." :
      (policy.live_input_rate || policy.voice_model === "amazon-nova-2.5-sonic") && options.onLive ? "The voice model receives microphone audio as you speak. Stop voice ends the connection." :
      live() ? "Your microphone recording goes directly to the voice model when you finish speaking." :
      node("loop").checked ? "Messages send automatically. Use Stop voice to end." : "Review your dictated message before sending.";
  }
  for (const key of ["loop", "read", "lang"]) node(key).onchange = () => { voice.stop(); hint(); };
  const poll = setInterval(async () => {
    if (!active) return;
    try { setPolicy(await options.getPolicy()); }
    catch (e) { voice.stop(); options.onError(e.message); }
  }, 15000);
  function setPolicy(next) {
    if (active && ["voice_model", "listen_mode", "speak_mode", "enabled"].some(k => next[k] !== policy[k])) voice.stop();
    policy = next;
    unavailable = !!policy.voice_unavailable;
    if (unavailable || policy.enabled === false) voice.stop();
    persona = policy.persona || "neutral";
    document.getElementById(prefix + "-voice-panel").hidden = policy.enabled === false;
    node("toggle").disabled = (busy || unavailable) && !active;
    node("read").closest("label").hidden = live();
    node("lang").closest("label").hidden = live() || policy.listen_mode === "service";
    node("loop").nextElementSibling.textContent = live() ? "Listen again after each reply" : "Send automatically when I finish speaking";
    node("play").hidden = live() && !answerAudio;
    hint();
  }
  window.addEventListener("pagehide", () => { clearInterval(poll); voice.destroy(); });
  return {
    stop: () => voice.stop(),
    fallback: error => voice.fallback(error),
    wait: () => voice.wait(),
    isActive: voice.isActive,
    reply: voice.reply,
    streamPlayback: voice.streamPlayback,
    setBusy(value) {
      busy = value;
      node("toggle").disabled = (busy || unavailable) && !active;
      node("play").disabled = busy || active || !answer;
    },
    setAnswer(text, id = "", sources = [], audio = null) { answerAudio = audio; node("play").hidden = live() && !audio; answer = text; answerId = id; answerSources = sources; node("play").disabled = busy || active || !answer; },
    setPolicy,
  };
}
