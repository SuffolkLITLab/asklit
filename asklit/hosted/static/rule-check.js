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

  function incomeEditor(form, original, readStub) {
    const group = node("fieldset");
    group.append(node("legend", "Income sources"));
    const noneLabel = node("label", "No countable income");
    noneLabel.className = "choice";
    const none = node("input");
    none.type = "checkbox";
    none.checked = original === "none";
    noneLabel.prepend(none);
    const lines = node("fieldset");
    lines.className = "rule-income-lines";
    lines.hidden = lines.disabled = none.checked;
    const entries = node("div");
    const rows = [];
    const types = [["earned", "Earned (work)"], ["unearned", "Unearned (other income)"]];
    const frequencies = [["weekly", "Every week"], ["every two weeks", "Every two weeks"],
      ["twice monthly", "Twice a month"], ["monthly", "Once a month"]];
    const add = button("Add an income source", () => appendRow().amount.focus());
    lines.append(entries, add);
    none.addEventListener("change", () => { lines.hidden = lines.disabled = none.checked; });
    group.append(noneLabel, lines);
    form.append(group);
    if (readStub) {
      const panel = node("details");
      const fileLabel = node("label", "Text-based PDF pay stub (up to 1 MB)");
      const file = node("input");
      file.type = "file";
      file.accept = ".pdf,application/pdf";
      fileLabel.append(file);
      const status = node("p");
      status.setAttribute("role", "status");
      const evidence = node("div");
      const paste = node("details");
      const sampleLabel = node("label", "Current gross pay and pay frequency");
      const sample = node("textarea");
      sample.rows = 2;
      sample.maxLength = 240;
      sampleLabel.append(sample);
      paste.append(node("summary", "Or paste two labeled lines"), sampleLabel,
        node("p", "For example: Current Gross Pay: $200.00 and Pay frequency: Weekly, on separate lines. Leave out all other details."));
      const read = button("Read pay stub", async () => {
        evidence.replaceChildren();
        if (!file.files.length && !sample.value.trim()) {
          status.textContent = "Choose a PDF or paste the labeled lines first.";
          return;
        }
        if (file.files.length && sample.value.trim()) {
          status.textContent = "Choose either a PDF or pasted lines, not both.";
          return;
        }
        if (file.files[0]?.size > 1048576) {
          status.textContent = "Choose a PDF no larger than 1 MB.";
          return;
        }
        const data = new FormData();
        if (file.files.length) data.append("file", file.files[0], "paystub.pdf");
        else data.append("sample", sample.value.trim());
        file.value = "";
        sample.value = "";
        read.disabled = true;
        status.textContent = "Reading the pay stub…";
        try {
          const {suggestion} = await readStub(data);
          status.textContent = suggestion ? "Check the suggested amount against the pay stub." : "No clear current gross pay found. Enter it yourself.";
          if (!suggestion) return;
          const quote = ({quote, page}) => node("p", page === null ? `Pasted line: ${quote}` : `Page ${page}: ${quote}`);
          evidence.append(quote(suggestion.gross_evidence));
          if (suggestion.frequency_evidence) evidence.append(quote(suggestion.frequency_evidence));
          evidence.append(button("Use this amount", () => {
            const blank = rows.length === 1 && rows[0].amount.value === "";
            if (!blank && rows.length >= 12) {
              status.textContent = "Remove a source first, or enter the amount yourself.";
              return;
            }
            none.checked = false;
            none.dispatchEvent(new Event("change"));
            if (blank) rows[0].remove.click();
            const added = appendRow("earned", suggestion.amount, suggestion.frequency);
            evidence.replaceChildren();
            status.textContent = "Amount added. Check the amount and how often you’re paid before continuing.";
            added.amount.focus();
          }));
        } catch (error) {
          status.textContent = error.message || "Couldn’t read the pay stub. Enter your answers instead.";
        } finally { read.disabled = false; }
      });
      panel.append(node("summary", "Suggest an amount from a pay stub"),
        node("p", "AskLIT reads this file once and does not save it or send it to an AI provider."),
        fileLabel, paste, read, status, evidence);
      form.append(panel);
    }

    function refreshButtons() {
      add.disabled = rows.length >= 12;
      rows.forEach((row, index) => {
        row.legend.textContent = "Source " + (index + 1);
        row.remove.hidden = rows.length === 1;
        row.remove.setAttribute("aria-label", "Remove income source " + (index + 1));
      });
    }

    function appendRow(kind, amount, frequency) {
      const row = node("fieldset");
      row.className = "rule-income-source";
      const legend = node("legend");
      const type = selectControl("Income type", types, kind);
      const period = selectControl("How often", frequencies, frequency);
      const amountLabel = node("label", "Gross amount each time");
      const input = node("input");
      input.type = "number";
      input.inputMode = "decimal";
      input.min = "0";
      input.max = "1000000";
      input.step = "0.01";
      input.required = true;
      input.value = amount ?? "";
      amountLabel.append(input);
      const remove = button("Remove", () => {
        const index = rows.findIndex((item) => item.element === row);
        if (index < 0) return;
        rows.splice(index, 1);
        row.remove();
        refreshButtons();
        (add.disabled ? rows.at(-1).amount : add).focus();
      }, "quiet");
      row.append(legend, type.label, amountLabel, period.label, remove);
      const state = {element: row, kind: type.select, amount: input, period: period.select, remove, legend};
      rows.push(state);
      entries.append(row);
      refreshButtons();
      return state;
    }

    if (original && original !== "none") {
      for (const entry of original.split("; ")) {
        const item = /^(earned|unearned) (\d+(?:\.\d+)?) (weekly|every two weeks|twice monthly|monthly)$/.exec(entry);
        if (item) appendRow(...item.slice(1));
      }
    }
    if (!rows.length) appendRow();
    return () => none.checked ? "none" :
      rows.map(({kind, amount, period}) => `${kind.value} ${amount.value} ${period.value}`).join("; ");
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
    const requested = new Set();
    const visible = (candidate = answers) => activeFields(selection, candidate, requested);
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
      requested.clear();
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
        if (!selection.manual_only) conversation();
      }, "");
      const status = node("p");
      status.setAttribute("role", "status");
      const optional = node("details");
      optional.append(node("summary", "Already know some answers?"), noteLabel, hint);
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
      form.append(selectLabel, privacy, modes, optional, status);
      card.append(form);
      form.onsubmit = async (event) => {
        event.preventDefault();
        mode = "cards";
        selection = rules.find(({key}) => key === select.value);
        const description = selection.manual_only ? "" : note.value.trim();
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
        if (field) {
          reply(field.question);
          if (field.format === "income_sources") {
            reply("For example: earned 600 weekly; unearned 200 monthly. Say “none” if you have no countable income.");
          }
        }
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
          const future = visible({...answers, ...pending});
          const fields = future.filter((f) => Object.hasOwn(pending, f.key));
          pending = Object.fromEntries(fields.map(({key}) => [key, pending[key]]));
          if (fields.length) {
            const complete = future.every((f) => Object.hasOwn(pending, f.key) || Object.hasOwn(answers, f.key));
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
      const fields = visible();
      const field = fields[step];
      const title = heading(field.question);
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
      if (consent) card.append(node("p", `Address to share: ${answers.address}`));
      if (field.format === "income_sources") {
        readAnswer = incomeEditor(form, value, selection.paystub ? send : null);
      } else if (field.choices) {
        const choice = selectControl(field.label, field.choices, value);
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
      form.onsubmit = (event) => {
        event.preventDefault();
        answers[field.key] = readAnswer();
        if (consent && answers[field.key] !== true) {
          start(true);
          const first = card.querySelector("h3");
          first?.after(node("p", "No address was shared. Use a local place lookup if available, or enter your ZIP yourself."));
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
          else question(error.message);
        }
        return;
      }
      if (!root.contains(title)) return;
      if (result.requires_field && !requested.has(result.requires_field)) {
        requested.add(result.requires_field);
        const index = visible().findIndex((field) => field.key === result.requires_field);
        if (index !== -1) {
          const message = "This estimate also needs to check countable assets.";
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
      card.append(review,
        button("Change an answer", () => {
          step = 0;
          if (mode === "conversation") conversation("Tell me which answer you want to change and its new value.", true);
          else question();
        }),
        button("Start over", () => start(true), "quiet"));
      if (!selection.manual_only) mountVoice(card, {getReply: () => `${result.rule.title}. ${result.answer}`});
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
