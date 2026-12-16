/* Optional, browser-provided dictation and playback for a guided rule check. */
(function (root) {
  "use strict";

  function mount(host, { getText, setText, getReply, lang, beforeStart } = {}) {
    const noop = { stop() {}, destroy() {} };
    const document = host.ownerDocument;
    const env = document.defaultView;
    if (!env?.AskLitVoice || !env.isSecureContext) return noop;
    const canDictate = Boolean(setText && (env.SpeechRecognition || env.webkitSpeechRecognition));
    const canRead = Boolean(getReply && env.speechSynthesis && env.SpeechSynthesisUtterance);
    if (!canDictate && !canRead) return noop;

    const disclosure = document.createElement("details");
    const summary = document.createElement("summary");
    summary.textContent = "Voice options";
    disclosure.append(summary);
    const buttons = document.createElement("div");
    buttons.className = "actions";
    const status = document.createElement("p");
    status.setAttribute("role", "status");
    const hint = document.createElement("p");
    hint.textContent = canDictate
      ? "Your browser may send audio to its speech service. Review dictated text before sending."
      : "Read the current prompt aloud.";
    disclosure.append(hint, buttons, status);
    host.append(disclosure);

    function button(label, click) {
      const node = document.createElement("button");
      node.type = "button";
      node.className = "secondary";
      node.textContent = label;
      node.addEventListener("click", click);
      buttons.append(node);
      return node;
    }

    let activeAction = "";
    let dictateButton, readButton;
    const stopButton = button("Stop voice", () => controller.stop());
    stopButton.hidden = true;

    function setState({ active, stage, stopReason }) {
      status.textContent = active ? stage : stopReason || "";
      if (dictateButton) dictateButton.disabled = active;
      if (readButton) readButton.disabled = active;
      if (!active && document.activeElement === stopButton) {
        (activeAction === "read" ? readButton : dictateButton)?.focus();
      }
      stopButton.hidden = !active;
      if (!active) activeAction = "";
    }

    const controller = env.AskLitVoice.createVoiceController({
      onState: setState,
      onError: (error) => { status.textContent = error; },
      onTranscript(text) {
        controller.stop();
        const current = getText?.().trim();
        setText(current ? current + " " + text : text);
        status.textContent = "Dictation added. Review it before sending.";
      },
    });

    function start(action) {
      beforeStart?.();
      activeAction = action;
    }

    const options = { mode: "browser", lang: typeof lang === "function" ? undefined : lang };
    if (canDictate) {
      dictateButton = button("Dictate answer", () => {
        start("dictate");
        void controller.start({ ...options, lang: typeof lang === "function" ? lang() : options.lang });
        activeAction = "dictate";
      });
    }
    if (canRead) {
      readButton = button("Read aloud", () => {
        const reply = getReply();
        if (!reply?.trim()) {
          status.textContent = "There is no prompt to read yet.";
          return;
        }
        start("read");
        void controller.read(reply, { ...options, lang: typeof lang === "function" ? lang() : options.lang });
        activeAction = "read";
      });
    }
    if (canRead) buttons.append(stopButton);

    // Collapsing the controls must not leave a microphone or speech active.
    disclosure.addEventListener("toggle", () => {
      if (!disclosure.open && controller.isActive()) controller.stop();
    });
    return {
      stop: () => { if (controller.isActive()) controller.stop(); },
      destroy() {
        controller.destroy();
        disclosure.remove();
      },
    };
  }

  root.AskLitRuleVoice = { mount };
})(window);
