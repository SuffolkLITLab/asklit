/* Guided rule checks. Only confirmed, typed answers reach the decision table. */
window.AskLitChecks = (() => {
  const mounted = new WeakMap();
  const node = (tag, text) => {
    const element = document.createElement(tag);
    if (text !== undefined) element.textContent = text;
    return element;
  };
  const button = (text, fn, className = "secondary") => {
    const control = node("button", text);
    control.type = "button";
    control.className = className;
    control.addEventListener("click", fn);
    return control;
  };

  // Only redirect explicit references from the main composer to the latest card.
  function askCurrent(thread, text) {
    const turn = mounted.get(thread.lastElementChild?.firstElementChild);
    if (!turn?.ask || text.length > 3000) return false;
    const references = [
      /\bwhat (?:does (?:this|that|it)|do you) mean\b/i,
      /\b(?:explain|clarify|rephrase) (?:this|that|the|your) (?:question|field)\b/i,
      /^(?:who|what) counts (?:as|toward|in|for)\b/i,
      /^(?:does (?:this|that|it) include|(?:do|should) i (?:count|include))\b/i,
      /\bhow (?:should|do) i answer (?:this|that)\b/i,
      /\bwhat (?:do|should) i (?:put|enter) (?:here|there)\b/i,
    ];
    const label = turn.currentField?.()?.label?.toLowerCase();
    const namesField = label && text.toLowerCase().includes(label) &&
      /^(?:what|how|who|which|why|can you|could you|explain|clarify)\b/i.test(text);
    const followsHelp = turn.discussing?.() &&
      /^(?:(?:can|could) you (?:give|show)|give me|show me|for example|and |what (?:about|if)|why\b)/i.test(text);
    return !!(namesField || followsHelp || references.some(pattern => pattern.test(text))) && turn.ask(text);
  }

  function sendOnEnter(input, form) {
    input.addEventListener("keydown", event => {
      if (event.key !== "Enter" || event.shiftKey || event.isComposing) return;
      event.preventDefault();
      if (!event.repeat) form.requestSubmit();
    });
  }

  const operators = {
    equals: "is", not_equals: "is not",
    less_than: "is less than", less_than_or_equal: "is at most",
    greater_than: "is more than", greater_than_or_equal: "is at least",
  };
  const formatNumber = new Intl.NumberFormat("en", {maximumSignificantDigits: 21});

  function conditionsList(conditions) {
    const list = node("ul");
    for (const {label, op, value} of conditions) {
      const boolean = typeof value === "boolean";
      const comparison = boolean ? "is" : operators[op];
      const expected = boolean ? ((op === "not_equals" ? !value : value) ? "Yes" : "No")
        : typeof value === "number" ? formatNumber.format(value) : `“${value}”`;
      list.append(node("li", `${label} ${comparison} ${expected}`));
    }
    return list;
  }

  function ruleSummary(rule) {
    const section = node("div");
    section.className = "rule-check-explanation";
    section.append(node("h4", "What the rule checks"));
    const {kind, groups} = rule;
    if (kind === "calculated") {
      section.firstChild.textContent = "What the calculation used";
      section.append(conditionsList(groups[0]));
      return section;
    }
    if (kind === "matched") {
      section.append(node("p", "Your answers matched all of these conditions."), conditionsList(groups[0]));
      return section;
    }
    if (kind === "general" && !groups.length) {
      section.append(node("p", "This rule gives the same answer to everyone."));
      return section;
    }
    section.append(node("p", kind === "general"
      ? "No earlier set of conditions matched, so the rule used its general answer."
      : "No set of conditions matched, so the rule used its default answer."));
    if (groups.length === 1) {
      section.append(node("p", "To match, all of these must be true:"), conditionsList(groups[0]));
    } else if (groups.length > 1) {
      const details = node("details");
      details.append(node("summary", "See the conditions"));
      details.append(node("p", "The rule checks these options in order. All conditions in one option must match."));
      groups.forEach((group, index) => {
        details.append(node("h5", "Option " + (index + 1)), conditionsList(group));
      });
      section.append(details);
    }
    return section;
  }

  function activeFields(rule, answers, requested) {
    const matches = ([key, value]) => Array.isArray(value) ? value.includes(answers[key]) : answers[key] === value;
    return rule.fields.filter((field) =>
      (!field.on_demand || requested.has(field.key)) &&
      Object.entries(field.when || {}).every(matches) &&
      (!field.when_any || Object.entries(field.when_any).some(matches)));
  }

  function selectControl(labelText, values, value) {
    const label = node("label", labelText);
    const select = node("select");
    select.setAttribute("aria-label", labelText);
    select.required = true;
    for (const [key, text] of [["", "Choose one"], ...values]) {
      const option = node("option", text);
      option.value = key;
      select.append(option);
    }
    select.value = value ?? "";
    label.append(select);
    return {label, select};
  }

  function publishedResources(records) {
    const list = node("ul");
    for (const record of records.slice(0, 8)) {
      let destination;
      try {
        destination = new URL(record.url);
      } catch {
        continue;
      }
      if (destination.protocol !== "https:" || destination.username || destination.password) continue;
      const title = node("a", record.title);
      title.href = destination.href;
      title.rel = "noopener noreferrer";
      const item = node("li");
      item.append(title);
      if (record.description) item.append(node("p", record.description));
      if (record.phone || record.updated) {
        const details = [record.phone, record.updated && "Listed as updated " + record.updated]
          .filter(Boolean).join(" · ");
        item.append(node("p", details));
      }
      list.append(item);
    }
    return list;
  }

  function mount(root, rules, snapshot, send, identity, voiceOptions = null, force = false, inline = false) {
    if (!force && mounted.get(root)?.identity === identity) return;
    mounted.get(root)?.destroy();
    let voice;
    const stop = () => voice?.stop();
    const destroy = () => { voice?.destroy(); voice = null; };
    const turns = new Set();
    const stopAll = () => {
      stop();
      for (const turn of turns) mounted.get(turn)?.stop();
    };
    const clearTurns = (keepResults = false) => {
      for (const turn of turns) {
        mounted.get(turn)?.destroy();
        mounted.delete(turn);
        // A new Preview draft invalidates submissions against the old version.
        if (keepResults && turn.querySelector(".rule-check-answer")) {
          turn.querySelectorAll("button").forEach(button => button.remove());
        } else if (keepResults) {
          turn.replaceChildren(node("p", "Settings changed. Ask again to restart this check."));
        } else turn.replaceChildren();
      }
      turns.clear();
    };
    mounted.set(root, {identity, stop: stopAll, clearTurns,
      destroy: () => { destroy(); clearTurns(root.dataset?.thread === "transcript"); },
      reset: () => { clearTurns(); mount(root, rules, snapshot, send, identity, voiceOptions, true); }});
    root.replaceChildren();
    root.hidden = !rules.length;
    if (!rules.length) return;

    const card = node("div");
    card.className = "rule-check-card";
    let launchInThread;
    if (!inline) {
      const details = node("details");
      details.append(node("summary", root.dataset?.label || "Tools and rules"), card);
      root.append(details);
      details.addEventListener("toggle", () => { if (!details.open) stop(); });
      // Each assistant turn owns its card. Keep the manual launcher independent.
      function newTurn(message) {
        stopAll();
        const host = node("div");
        host.className = "inline-check";
        message.replaceChildren(host);
        turns.add(host);
        const options = voiceOptions && {...voiceOptions, beforeStart: () => {
          stopAll();
          voiceOptions.beforeStart?.();
        }};
        mount(host, rules, snapshot, send, identity, options, false, true);
        return mounted.get(host);
      }
      mounted.get(root).show = (message, result) => {
        const check = result.guided_check;
        if (check ? check.snapshot !== snapshot || !rules.some(r => r.key === check.key)
                  : result.tool_picker !== snapshot) return;
        const turn = newTurn(message);
        if (check) turn.open(check);
        else turn.pick();
        message.scrollIntoView?.({block: "nearest"});
      };
      const thread = root.ownerDocument?.getElementById(root.dataset.thread);
      if (thread) launchInThread = (key, method, draft) => {
        const message = node("div");
        message.className = "message assistant";
        thread.append(message);
        details.open = false;
        newTurn(message).launch(key, method, draft);
        message.scrollIntoView({block: "nearest"});
      };
    } else root.append(card);

    mounted.get(root).pick = () => start(true);
    mounted.get(root).open = (check) => {
      if (check.snapshot !== snapshot) return;
      const match = rules.find(rule => rule.key === check.key);
      if (!match) return;
      selection = match;
      start();
      mode = "cards";
      suggestions = check.suggestions || {};
      for (const key of check.requested || []) requested.add(key);
      const fields = visible();
      const firstMissing = fields.findIndex(field => field.key === check.focus);
      const supplied = fields.slice(0, Math.max(0, firstMissing));
      if (supplied.every(field => Object.hasOwn(suggestions, field.key) && field.key !== "consent")) {
        for (const field of supplied) answers[field.key] = suggestions[field.key];
        step = supplied.length;
      }
      question(match.title, check.clarification);
    };

    let selection = rules.find(rule => rule.tool) || rules[0];
    let answers = {};
    let suggestions = {};
    let step = 0;
    let mode = "cards";
    const requested = new Set();
    const visible = (candidate = answers) => activeFields(selection, candidate, requested);
    const shown = () => root.contains(card);
    function heading(text) {
      const title = node("h3", text);
      title.tabIndex = -1;
      card.append(title);
      return title;
    }

    let discussions = new Map();
    async function explain(field, question) {
      const current = discussions;
      const history = current.get(field.key) || [];
      const {explanation} = await send({
        action: "explain", key: selection.key, snapshot, focus: field.key, question, history,
      });
      current.set(field.key, [...history, {question, explanation}].slice(-4));
      return explanation;
    }

    function fieldHelp(field, form, actions) {
      const panel = node("form");
      panel.className = "field-help";
      panel.hidden = true;
      const log = node("div");
      log.className = "rule-check-transcript";
      log.setAttribute("role", "log");
      log.setAttribute("aria-label", "Discussion about " + field.label);
      const label = node("label", "Your question about " + field.label);
      const input = node("textarea");
      input.rows = 2;
      input.maxLength = 3000;
      label.append(input);
      const controls = node("div");
      controls.className = "actions";
      const ask = node("button", "Ask");
      const back = button("Back to answer", () => {
        panel.hidden = true;
        toggle.hidden = false;
        form.querySelector("input, select, textarea")?.focus();
      }, "quiet");
      controls.append(ask, back);
      panel.append(node("strong", "AI explanation"), log, label, node("p", "Leave out names and private details."), controls);
      function line(text, user = false) {
        const item = node("p", text);
        if (user) item.className = "rule-check-user";
        log.append(item);
        return item;
      }
      for (const turn of discussions.get(field.key) || []) {
        line(turn.question, true);
        line(turn.explanation);
      }
      async function discuss(text) {
        if (ask.disabled) return;
        stop();
        panel.hidden = false;
        toggle.hidden = true;
        if (!text && log.children.length) { input.focus(); return; }
        const question = text || "What does this question mean?";
        if (text) line(text, true);
        const reply = line("Thinking…");
        ask.disabled = true;
        input.focus();
        try {
          reply.textContent = await explain(field, question);
        } catch (error) {
          reply.textContent = error.message;
          if (!input.value && text) input.value = text;
        } finally {
          ask.disabled = false;
          if (root.contains(panel) && !panel.hidden) controls.scrollIntoView?.({block: "nearest"});
        }
      }
      const toggle = button("Explain this question", () => discuss(), "quiet");
      actions.append(toggle);
      card.append(panel);
      mounted.get(root).currentField = () => field;
      mounted.get(root).discussing = () => !panel.hidden;
      mounted.get(root).ask = text => {
        if (!root.contains(panel) || ask.disabled) return false;
        void discuss(text);
        return true;
      };
      sendOnEnter(input, panel);
      panel.onsubmit = event => {
        event.preventDefault();
        const text = input.value.trim();
        if (!text || ask.disabled) return;
        input.value = "";
        return discuss(text);
      };
    }

    function applyDefaults() {
      // Skip leading defaults, keeping the last step for review before submission.
      for (const field of visible().slice(0, -1)) {
        if (!Object.hasOwn(field, "default") || Object.hasOwn(suggestions, field.key)) break;
        answers[field.key] = field.default;
        step++;
      }
    }

    function start(focus = false) {
      destroy();
      discussions = new Map();
      answers = {};
      suggestions = {};
      requested.clear();
      step = 0;
      card.replaceChildren();
      const title = heading(rules.length === 1 ? selection.title : "What would you like to do?");
      const select = node("select");
      for (const [isTool, label] of [[true, "Tools"], [false, "Rules"]]) {
        const group = node("optgroup");
        group.label = label;
        for (const rule of rules.filter(rule => Boolean(rule.tool) === isTool)) {
          const option = node("option", rule.title);
          option.value = rule.key;
          group.append(option);
        }
        if (group.children.length) select.append(group);
      }
      select.value = selection.key;
      const selectLabel = node("label", "Choose a tool or rule");
      selectLabel.append(select);
      const noteLabel = node("label", "Tell us what you already know (optional)");
      const note = node("textarea");
      note.rows = 2;
      note.maxLength = 3000;
      noteLabel.append(note);
      const hint = node("p", "AI can suggest answers from this text. Leave out names and private details.");
      const form = node("form");
      const go = node("button", "Use question cards");
      go.className = "secondary";
      const talk = button("Talk through it", () => {
        selection = rules.find(({key}) => key === select.value);
        if (!selection.manual_only) {
          if (launchInThread) {
            launchInThread(selection.key, "talk", note.value);
            note.value = "";
            return;
          }
          applyDefaults();
          conversation("", false, note.value);
        }
      }, "");
      const status = node("p");
      status.setAttribute("role", "status");
      const optional = node("div");
      optional.append(noteLabel, hint);
      selectLabel.hidden = rules.length === 1;
      const privacy = node("p");
      const updateInputOptions = () => {
        const check = rules.find(({key}) => key === select.value);
        talk.hidden = optional.hidden = !!check.manual_only;
        privacy.hidden = !check.external_provider;
        privacy.textContent = check.external_provider
          ? `You can review the address before sharing it with ${check.external_provider}.` : "";
      };
      select.addEventListener("change", updateInputOptions);
      updateInputOptions();
      const modes = node("div");
      modes.className = "actions";
      modes.append(talk, go);
      form.append(selectLabel, privacy, optional, modes, status);
      card.append(form);
      form.onsubmit = async (event) => {
        event.preventDefault();
        mode = "cards";
        selection = rules.find(({key}) => key === select.value);
        const description = selection.manual_only ? "" : note.value.trim();
        if (launchInThread) {
          launchInThread(selection.key, "cards", description);
          note.value = "";
          return;
        }
        if (description) {
          go.disabled = talk.disabled = select.disabled = note.readOnly = true;
          status.textContent = "Looking for answers you already gave…";
          try {
            const proposed = await send({action:"suggest", key:selection.key, snapshot, description});
            suggestions = proposed.facts;
          } catch (error) {
            if (!shown()) return;
            if (error.status === 409 || error.status === 403) {
              status.textContent = error.message;
              go.disabled = talk.disabled = select.disabled = note.readOnly = false;
              return;
            }
            if (root.contains(form)) question("Answer the questions below. No answers were filled in.");
            return;
          }
        }
        if (root.contains(form)) {
          applyDefaults();
          question();
        }
      };
      if (inline) mounted.get(root).launch = (key, method, draft) => {
        select.value = key;
        note.value = draft;
        if (method === "talk") talk.click();
        else form.requestSubmit();
      };
      if (focus) title.focus();
    }

    function mountVoice(host, options) {
      destroy();
      if (voiceOptions) voice = window.AskLitRuleVoice?.mount(host, {...voiceOptions, ...options});
    }

    function conversation(message = "", editing = false, draft = "") {
      mode = "conversation";
      destroy();
      card.replaceChildren();
      const title = heading(selection.title);
      const log = node("div");
      log.className = "transcript rule-check-transcript";
      log.setAttribute("role", "log");
      log.setAttribute("aria-label", "Rule check conversation");
      const form = node("form");
      const label = node("label", "Your answer or question");
      const input = node("textarea");
      input.rows = 2;
      input.maxLength = 3000;
      input.value = draft;
      label.append(input);
      const actions = node("div");
      actions.className = "actions";
      const sendButton = node("button", "Send answer");
      const confirm = button("Yes, that’s right", () => accept());
      confirm.hidden = true;
      const switchMode = button("Use question cards", () => {
        suggestions = pending;
        mode = "cards";
        step = 0;
        question();
      }, "quiet");
      const help = button("Explain this question", () => askAbout("What does this question mean?"), "quiet");
      actions.append(sendButton, confirm, help, switchMode, button("Start over", () => start(true), "quiet"));
      for (const field of visible()) {
        if (Object.hasOwn(field, "default") && Object.hasOwn(answers, field.key)) {
          actions.append(button("Change " + field.label.toLowerCase(), () => {
            if (waiting) return;
            delete answers[field.key];
            pending = {};
            confirm.hidden = true;
            next();
            input.focus();
          }, "quiet"));
        }
      }
      form.append(label, actions);
      card.append(log, form);
      let pending = {};
      let waiting = false;
      let lastReply = "";
      let dictated = false;
      const active = () => root.contains(form);
      const missing = () => visible().find((f) => !Object.hasOwn(answers, f.key));
      const present = (value) => typeof value === "boolean" ? value ? "Yes" : "No" : String(value);
      function addTurn(who, value) {
        const line = node("p");
        line.className = who === "You" ? "rule-check-user" : "rule-check-reply";
        const speaker = node("span", who + ": ");
        speaker.className = "sr-only";
        line.append(speaker, node("span", value));
        log.append(line);
        log.scrollTop = log.scrollHeight;
      }
      function reply(value) {
        lastReply = value;
        addTurn("AskLIT", value);
      }
      function next() {
        const field = missing();
        help.hidden = !field;
        if (field) {
          reply(field.question);
          if (field.hint) reply(field.hint);
        }
        else {
          reply("All answers are confirmed. Type or say “run the check,” or use the button below.");
          confirm.textContent = "Run the check";
          confirm.hidden = false;
        }
      }
      function currentField() {
        const keys = Object.keys(pending);
        return keys.length === 1 ? selection.fields.find(f => f.key === keys[0]) : missing();
      }
      mounted.get(root).currentField = currentField;
      mounted.get(root).discussing = () => discussions.has(currentField()?.key);
      async function askAbout(text) {
        const field = currentField();
        if (!field || waiting || !active()) return;
        stop();
        waiting = help.disabled = confirm.disabled = switchMode.disabled = sendButton.disabled = true;
        addTurn("You", text);
        const busy = node("p", "Thinking…");
        busy.setAttribute("role", "status");
        log.append(busy);
        try {
          const explanation = await explain(field, text);
          if (active()) {
            reply(explanation);
            log.scrollIntoView?.({block: "end"});
          }
        } catch (error) {
          if (active()) reply(error.message);
        } finally {
          busy.remove();
          waiting = help.disabled = confirm.disabled = switchMode.disabled = sendButton.disabled = false;
          if (active()) input.focus();
        }
      }
      mounted.get(root).ask = text => {
        if (!active() || waiting || !missing()) return false;
        void askAbout(text);
        return true;
      };
      async function accept() {
        if (waiting || !active()) return;
        stop();
        const entries = Object.keys(pending);
        if (entries.length) {
          Object.assign(answers, pending);
          const activeKeys = new Set(visible().map((field) => field.key));
          answers = Object.fromEntries(Object.entries(answers).filter(([key]) => activeKeys.has(key)));
          pending = {};
          confirm.hidden = true;
          if (missing()) { next(); input.focus(); return; }
          await run();
        } else if (!missing()) {
          await run();
        }
      }
      mountVoice(form, {
        getText: () => input.value,
        setText: (text) => {
          if (active() && !waiting) {
            dictated = true;
            input.value = text.slice(0, 3000);
          }
        },
        getReply: () => lastReply,
      });
      if (message) reply(message);
      for (const field of visible()) {
        if (Object.hasOwn(field, "default") && Object.hasOwn(answers, field.key))
          reply(field.label + ": " + answers[field.key] + ".");
      }
      reply("Answer in your own words or ask about the question. Leave out names and other private details.");
      if (!editing) next();
      else help.hidden = !missing();
      sendOnEnter(input, form);
      title.focus();
      form.onsubmit = async (event) => {
        event.preventDefault();
        const description = input.value.trim();
        if (!description || waiting) return;
        const typed = !dictated;
        dictated = false;
        stop();
        input.value = "";
        const short = description.toLowerCase().replace(/[.!?]+$/, "").trim().replace(/’/g, "'");
        if (missing() && (/\?$/.test(description) ||
            /^(?:what|why|how|who|which|when|where|does|do i|should i|is (?:it|this|that)|can you|could you|explain|clarify|i don[’']t understand|give me an example)\b/i.test(description))) {
          await askAbout(description);
          return;
        }
        addTurn("You", description);
        const approving = /^(yes|yes,? that's right|that's right|correct|i confirm|confirm)$/.test(short);
        const decline = /^(no|no,? that's wrong|that's wrong|not right)$/.test(short);
        if (!missing() && /^(run the check|check my answers)$/.test(short)) {
          await accept();
          return;
        }
        if (Object.keys(pending).length && (approving || decline)) {
          if (approving) await accept();
          else {
            pending = {};
            confirm.hidden = true;
            reply("Okay. Tell me what the answer should be.");
            if (missing()) reply(missing().question);
            input.focus();
          }
          return;
        }
        // While confirming a proposal, a bare correction belongs to its sole
        // field (or needs clarification), not a different missing question.
        const pendingKeys = Object.keys(pending);
        const focus = pendingKeys.length === 1 ? pendingKeys[0]
          : pendingKeys.length > 1 ? null : missing()?.key;
        pending = {};
        confirm.hidden = true;
        waiting = true;
        input.readOnly = sendButton.disabled = switchMode.disabled = true;
        const busy = node("p", "Checking your answer…");
        busy.setAttribute("role", "status");
        form.append(busy);
        try {
          const proposed = await send({
            action: "suggest", key: selection.key, snapshot, description, focus: focus ?? null,
          });
          if (!active()) return;
          pending = proposed.facts;
          const future = visible({...answers, ...pending});
          const fields = future.filter((f) => Object.hasOwn(pending, f.key));
          pending = Object.fromEntries(fields.map(({key}) => [key, pending[key]]));
          if (typed && proposed.direct === true && fields.length === 1 && fields[0].key === focus) {
            waiting = false;
            await accept();
            return;
          }
          if (fields.length) {
            const complete = future.every((f) => Object.hasOwn(pending, f.key) || Object.hasOwn(answers, f.key));
            const values = fields.map((f) => {
              const value = pending[f.key];
              const label = f.choices?.find(([key]) => key === value)?.[1] ?? present(value);
              return `${f.label}: ${label}`;
            }).join(". ");
            reply(`${values}. Is that right?` + (complete ? " If yes, I’ll run the check." : ""));
            confirm.textContent = complete ? "Confirm and run" : "Yes, that’s right";
            confirm.hidden = false;
          } else {
            reply("I couldn’t pick out a clear answer. Try stating just the answer.");
            next();
          }
        } catch (error) {
          if (active()) {
            reply(error.message);
            next();
          }
        } finally {
          if (active()) {
            busy.remove();
            input.readOnly = sendButton.disabled = switchMode.disabled = waiting = false;
            input.focus();
          }
        }
      };
    }

    function question(message = "", prompt = "") {
      destroy();
      card.replaceChildren();
      const fields = visible();
      const field = fields[step];
      const title = heading(prompt || field.question);
      const conditionallyShown = selection.fields.some((f) => f.when || f.when_any);
      const position = node("p", conditionallyShown ? `Question ${step + 1}` : `Question ${step + 1} of ${fields.length}`);
      const form = node("form");
      const label = node("label", field.label);
      const hasAnswer = Object.hasOwn(answers, field.key);
      const hasSuggestion = !hasAnswer && Object.hasOwn(suggestions, field.key);
      const consent = !!selection.external_provider && field.key === "consent";
      const value = consent ? "" : hasAnswer ? answers[field.key] : hasSuggestion ? suggestions[field.key] : "";
      let readAnswer;
      if (message) card.append(node("p", message));
      card.append(position);
      if (!consent && step > 0 && fields.slice(0, step).some(f => Object.hasOwn(suggestions, f.key) || Object.hasOwn(f, "default"))) {
        const previous = fields.slice(0, step).map(f => {
          const value = answers[f.key];
          const label = f.choices?.find(([key]) => key === value)?.[1] ?? value;
          return f.label + ": " + label;
        });
        card.append(node("p", previous.join(" · ") + ". Use Back to change an answer."));
      }
      if (consent) card.append(node("p", `Address to share: ${answers.address}`));
      const editField = window.AskLitFieldEditors?.get(field.format);
      if (editField) {
        readAnswer = editField(form, value, selection, send, {node, button, selectControl});
      } else if (field.choices) {
        const choice = selectControl(field.label, field.choices, value);
        if (field.choices.length > 15) {
          const search = node("input");
          search.type = "search";
          const filter = node("label", "Filter choices");
          filter.append(search);
          search.addEventListener("input", () => {
            const term = search.value.trim().toLowerCase();
            const matches = field.choices.filter(([, text]) => text.toLowerCase().includes(term));
            const options = selectControl(field.label, matches, choice.select.value).select;
            const selected = options.value;
            choice.select.replaceChildren(...options.children);
            choice.select.value = selected;
          });
          form.append(filter);
        }
        form.append(choice.label);
        readAnswer = () => choice.select.value;
      } else if (field.type === "boolean") {
        const choices = node("fieldset");
        choices.className = "rule-check-choices";
        choices.append(node("legend", field.label));
        for (const [key, text] of [[true, "Yes"], [false, "No"]]) {
          const choice = node("label", text);
          const radio = node("input");
          radio.type = "radio";
          radio.name = "rule-check-answer";
          radio.required = true;
          radio.value = String(key);
          radio.checked = value === key;
          choice.prepend(radio);
          choices.append(choice);
        }
        form.append(choices);
        readAnswer = () => choices.querySelector("input:checked").value === "true";
      } else {
        const input = node("input");
        input.type = field.format === "date" ? "date" : field.type;
        input.required = true;
        if (field.type === "number") {
          input.step = field.whole ? "1" : "any";
          input.inputMode = field.whole ? "numeric" : "decimal";
          input.min = field.whole ? 1 : -1e12;
          input.max = 1e12;
        } else {
          input.maxLength = 160;
          input.pattern = ".*\\S.*";
        }
        input.value = String(value);
        label.append(input);
        form.append(label);
        readAnswer = () => field.type === "number" ? input.valueAsNumber : input.value.trim();
      }
      if (hasSuggestion) form.append(node("p", "Suggested from what you wrote. Change it if it’s wrong."));
      const actions = node("div");
      actions.className = "actions";
      actions.append(node("button", consent ? "Continue" : step === fields.length - 1 &&
        !selection.fields.some((f) => Object.hasOwn(f.when || {}, field.key) ||
                                     Object.hasOwn(f.when_any || {}, field.key)) ? "Check my answers" : "Next"));
      actions.append(button(step === 0 ? "Start over" : "Back", () => {
        if (step === 0) start(true);
        else { step--; question(); }
      }, "quiet"));
      if (!selection.manual_only) actions.append(button("Talk through it", () => conversation(), "quiet"));
      form.append(actions);
      card.append(form);
      fieldHelp(field, form, actions);
      form.onsubmit = (event) => {
        event.preventDefault();
        answers[field.key] = readAnswer();
        if (consent && answers[field.key] !== true) {
          start(true);
          const first = card.querySelector("h3");
          first?.after(node("p", "No address was shared."));
          return;
        }
        const activeKeys = new Set(visible().map((item) => item.key));
        answers = Object.fromEntries(Object.entries(answers).filter(([key]) => activeKeys.has(key)));
        if (step >= visible().length - 1) run();
        else { step++; question(); }
      };
      title.focus();
    }

    async function run() {
      destroy();
      card.replaceChildren();
      const title = heading("Checking your answers…");
      title.focus();
      const fields = visible();
      const results = Object.fromEntries(fields.map((field) => [field.key, answers[field.key]]));
      let result;
      try {
        result = await send({action:"run", key:selection.key, snapshot, confirmed:true, facts:results});
      } catch (error) {
        if (root.contains(title)) {
          if (mode === "conversation") conversation(error.message);
          else {
            if (selection.external_provider) {
              // A failed submission needs editable inputs and fresh permission.
              delete answers.consent;
              step = 0;
            }
            question(error.message);
          }
        }
        return;
      }
      if (!root.contains(title)) return;
      if (result.requires_field && !requested.has(result.requires_field)) {
        requested.add(result.requires_field);
        const index = visible().findIndex((field) => field.key === result.requires_field);
        if (index !== -1) {
          const message = result.follow_up || "One more answer is needed.";
          if (mode === "conversation") conversation(message);
          else { step = index; question(message); }
          return;
        }
      }
      title.textContent = result.rule.title;
      const explanation = node("p", result.answer);
      explanation.className = "rule-check-answer";
      const review = node("details");
      review.append(node("summary", "Answers we used"));
      const list = node("dl");
      for (const field of fields) {
        const value = results[field.key];
        list.append(node("dt", field.label),
          node("dd", typeof value === "boolean" ? value ? "Yes" : "No" : field.choices?.find(([key]) => key === value)?.[1] ?? String(value)));
      }
      review.append(list);
      card.append(explanation);
      if (result.source_mode === "published_table") {
        card.append(node("p", "This figure comes from the published HHS table for the year you selected."));
      }
      if (result.source_url && result.source_label) {
        const source = node("a", result.source_label);
        source.href = result.source_url;
        source.rel = "noopener noreferrer";
        const citation = node("p");
        citation.append(source);
        card.append(citation);
      }
      if (Array.isArray(result.resources)) {
        const links = publishedResources(result.resources);
        if (links.children.length) card.append(links);
      }
      const {kind, groups} = result.rule;
      if (kind !== "unavailable" && (groups.length || kind === "general")) {
        card.append(ruleSummary(result.rule));
      }
      const calculated = result.calculation || result.calculated;
      if (calculated?.length) {
        const breakdown = node("details");
        breakdown.append(node("summary", result.calculation ? "How we estimated it" : "Calculated facts"));
        const figures = node("dl");
        for (const {label, value} of calculated) {
          figures.append(node("dt", label), node("dd", value));
        }
        breakdown.append(figures);
        card.append(breakdown);
      }
      if (selection.key === "federal_poverty_guideline" && !requested.has("annual_income")) {
        card.append(button("Compare annual income", () => {
          requested.add("annual_income");
          step = visible().findIndex((field) => field.key === "annual_income");
          mode = "cards";
          question();
        }));
      }
      const actions = node("div");
      actions.className = "actions";
      actions.append(
        button("Change an answer", () => {
          step = 0;
          if (mode === "conversation") conversation("Tell me which answer you want to change and its new value.", true);
          else question();
        }),
        button("Start over", () => start(true), "quiet"));
      card.append(review, actions);
      if (!selection.manual_only) mountVoice(card, {getReply: () => `${result.rule.title}. ${result.answer}`});
      // Announce the result even if the loading heading still holds focus.
      explanation.setAttribute("role", "status");
      const text = explanation.textContent;
      explanation.textContent = "";
      requestAnimationFrame(() => { explanation.textContent = text; });
    }
    start();
  }

  function showTool(message, result, root) {
    if (result.tool_title) {
      const label = node("strong", "Used “" + result.tool_title + "”");
      label.className = "tool-result-label";
      message.prepend(label);
    }
    if (result.tool_links?.length) {
      const links = publishedResources(result.tool_links);
      if (links.children.length) message.append(links);
    }
    if (root && (result.tool_picker || result.guided_check)) mounted.get(root)?.show?.(message, result);
  }

  return {mount, showTool, askCurrent, clearTurns: (root) => mounted.get(root)?.clearTurns(), reset: (root) => mounted.get(root)?.reset(), stop: (root) => mounted.get(root)?.stop()};
})();
