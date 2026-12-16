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

  function mount(root, rules, snapshot, send, identity, voiceOptions = null, force = false) {
    if (!force && mounted.get(root)?.identity === identity) return;
    mounted.get(root)?.destroy();
    let voice;
    const stop = () => voice?.stop();
    const destroy = () => { voice?.destroy(); voice = null; };
    mounted.set(root, {identity, stop, destroy,
      reset: () => mount(root, rules, snapshot, send, identity, voiceOptions, true)});
    root.replaceChildren();
    root.hidden = !rules.length;
    if (!rules.length) return;

    const details = node("details");
    details.append(node("summary", "Check a rule"));
    const card = node("div");
    card.className = "rule-check-card";
    details.append(card);
    root.append(details);
    details.addEventListener("toggle", () => { if (!details.open) stop(); });

    let selection = rules[0];
    let answers = {};
    let suggestions = {};
    let step = 0;
    let mode = "cards";
    const shown = () => root.contains(card);
    function heading(text) {
      const title = node("h3", text);
      title.tabIndex = -1;
      card.append(title);
      return title;
    }

    function start(focus = false) {
      destroy();
      answers = {};
      suggestions = {};
      step = 0;
      card.replaceChildren();
      const title = heading(rules.length === 1 ? selection.title : "Choose a check");
      const select = node("select");
      select.setAttribute("aria-label", "Check");
      for (const rule of rules) {
        const option = node("option", rule.title);
        option.value = rule.key;
        select.append(option);
      }
      select.value = selection.key;
      const selectLabel = node("label", "Check");
      selectLabel.append(select);
      const noteLabel = node("label", "Tell us what you already know (optional)");
      const note = node("textarea");
      note.rows = 2;
      note.maxLength = 3000;
      noteLabel.append(note);
      const hint = node("p", "AI can suggest answers from what you write. Leave out names and other private details.");
      const form = node("form");
      const go = node("button", "Use question cards");
      go.className = "secondary";
      const talk = button("Talk through it", () => {
        selection = rules.find(({key}) => key === select.value);
        conversation();
      }, "");
      const status = node("p");
      status.setAttribute("role", "status");
      const optional = node("details");
      optional.append(node("summary", "Already know some answers?"), noteLabel, hint);
      selectLabel.hidden = rules.length === 1;
      const modes = node("div");
      modes.className = "actions";
      modes.append(talk, go);
      form.append(selectLabel, modes, optional, status);
      card.append(form);
      form.onsubmit = async (event) => {
        event.preventDefault();
        mode = "cards";
        selection = rules.find(({key}) => key === select.value);
        const description = note.value.trim();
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
        if (root.contains(form)) question();
      };
      if (focus) title.focus();
    }

    function mountVoice(host, options) {
      destroy();
      if (voiceOptions) voice = window.AskLitRuleVoice?.mount(host, {...voiceOptions, ...options});
    }

    function conversation(message = "", editing = false) {
      mode = "conversation";
      destroy();
      card.replaceChildren();
      const title = heading(selection.title);
      const log = node("div");
      log.className = "transcript rule-check-transcript";
      log.setAttribute("role", "log");
      log.setAttribute("aria-label", "Rule check conversation");
      const form = node("form");
      const label = node("label", "Your answer");
      const input = node("textarea");
      input.rows = 2;
      input.maxLength = 3000;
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
      actions.append(sendButton, confirm, switchMode, button("Start over", () => start(true), "quiet"));
      form.append(label, actions);
      card.append(log, form);
      let pending = {};
      let waiting = false;
      let lastReply = "";
      const active = () => root.contains(form);
      const missing = () => selection.fields.find((f) => !Object.hasOwn(answers, f.key));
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
        if (field) reply(field.question);
        else {
          reply("All answers are confirmed. Type or say “run the check,” or use the button below.");
          confirm.textContent = "Run the check";
          confirm.hidden = false;
        }
      }
      async function accept() {
        if (waiting || !active()) return;
        stop();
        const entries = Object.keys(pending);
        if (entries.length) {
          Object.assign(answers, pending);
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
        setText: (text) => { if (active() && !waiting) input.value = text.slice(0, 3000); },
        getReply: () => lastReply,
      });
      if (message) reply(message);
      reply("Answer in your own words. Leave out names and other private details.");
      if (!editing) next();
      title.focus();
      form.onsubmit = async (event) => {
        event.preventDefault();
        const description = input.value.trim();
        if (!description || waiting) return;
        stop();
        input.value = "";
        const short = description.toLowerCase().replace(/[.!?]+$/, "").trim().replace(/’/g, "'");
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
        const busy = node("p", "Checking what you said…");
        busy.setAttribute("role", "status");
        form.append(busy);
        try {
          const proposed = await send({
            action: "suggest", key: selection.key, snapshot, description, focus: focus ?? null,
          });
          if (!active()) return;
          pending = proposed.facts;
          const fields = selection.fields.filter((f) => Object.hasOwn(pending, f.key));
          if (fields.length) {
            const complete = selection.fields.every((f) => Object.hasOwn(pending, f.key) || Object.hasOwn(answers, f.key));
            const values = fields.map((f) => `${f.label}: ${present(pending[f.key])}`).join("; ");
            reply(`I heard: ${values}. Is that right?` + (complete ? " If yes, I’ll run the check." : ""));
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

    function question(message = "") {
      destroy();
      card.replaceChildren();
      const field = selection.fields[step];
      const title = heading(field.question);
      const position = node("p", `Question ${step + 1} of ${selection.fields.length}`);
      const form = node("form");
      const label = node("label", field.label);
      const hasAnswer = Object.hasOwn(answers, field.key);
      const hasSuggestion = !hasAnswer && Object.hasOwn(suggestions, field.key);
      const value = hasAnswer ? answers[field.key] : hasSuggestion ? suggestions[field.key] : "";
      let readAnswer;
      if (message) card.append(node("p", message));
      card.append(position);
      if (field.type === "boolean") {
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
          input.step = "any";
          input.inputMode = "decimal";
          input.min = -1e12;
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
      actions.append(node("button", step === selection.fields.length - 1 ? "Check my answers" : "Next"));
      actions.append(button(step === 0 ? "Start over" : "Back", () => {
        if (step === 0) start(true);
        else { step--; question(); }
      }, "quiet"));
      actions.append(button("Talk through it", () => conversation(), "quiet"));
      form.append(actions);
      card.append(form);
      form.onsubmit = (event) => {
        event.preventDefault();
        answers[field.key] = readAnswer();
        if (step === selection.fields.length - 1) run();
        else { step++; question(); }
      };
      title.focus();
    }

    async function run() {
      destroy();
      card.replaceChildren();
      const title = heading("Checking your answers…");
      title.focus();
      const results = {...answers};
      let result;
      try {
        result = await send({action:"run", key:selection.key, snapshot, confirmed:true, facts:results});
      } catch (error) {
        if (root.contains(title)) {
          if (mode === "conversation") conversation(error.message);
          else question(error.message);
        }
        return;
      }
      if (!root.contains(title)) return;
      title.textContent = result.rule.title;
      const explanation = node("p", result.answer);
      explanation.className = "rule-check-answer";
      const review = node("details");
      review.append(node("summary", "Answers we used"));
      const list = node("dl");
      for (const field of selection.fields) {
        const value = results[field.key];
        list.append(node("dt", field.label),
          node("dd", typeof value === "boolean" ? value ? "Yes" : "No" : String(value)));
      }
      review.append(list);
      card.append(explanation);
      if (result.source_mode === "published_table") {
        card.append(node("p", "The live API couldn’t verify this request. This is from the published table for the year you selected."));
      }
      if (result.source_url && result.source_label) {
        const source = node("a", result.source_label);
        source.href = result.source_url;
        source.rel = "noopener noreferrer";
        const citation = node("p");
        citation.append(source);
        card.append(citation);
      } else {
        card.append(ruleSummary(result.rule));
      }
      card.append(review,
        button("Change an answer", () => {
          step = 0;
          if (mode === "conversation") conversation("Tell me which answer you want to change and its new value.", true);
          else question();
        }),
        button("Start over", () => start(true), "quiet"));
      mountVoice(card, {getReply: () => `${result.rule.title}. ${result.answer}`});
      // Announce the result even if the loading heading still holds focus.
      explanation.setAttribute("role", "status");
      const text = explanation.textContent;
      explanation.textContent = "";
      requestAnimationFrame(() => { explanation.textContent = text; });
    }
    start();
  }

  return {mount, reset: (root) => mounted.get(root)?.reset(), stop: (root) => mounted.get(root)?.stop()};
})();
