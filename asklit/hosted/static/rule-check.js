/* Guided rule checks. Only confirmed, typed answers reach the decision table. */
window.AskLitChecks = (() => {
  const mounted = new WeakMap();
  const continueChat = Symbol("continueChat");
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

  function allowedChoice(field, choice, answers) {
    return Object.entries(field.choice_when?.[choice] || {}).every(([key, expected]) => answers[key] === expected);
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

  // Render a small Markdown subset as text nodes only. No HTML or remote images.
  function renderDraft(markdown) {
    const article = node("article");
    article.className = "document-preview";
    let list;
    for (const line of markdown.split(/\r?\n/)) {
      const heading = line.match(/^(#{1,4})\s+(.+)/);
      const item = line.match(/^\s*([-*+] |\d+\. )(.+)/);
      if (item) {
        const type = /^\d/.test(item[1]) ? "ol" : "ul";
        if (list?.localName !== type) {
          list = node(type);
          article.append(list);
        }
        const li = node("li", item[2].replace(/^\[ \] /, "☐ ").replace(/^\[x\] /i, "☑ "));
        if (type === "ol") li.value = parseInt(item[1], 10);
        if (/^\[[ x]\] /i.test(item[2])) li.className = "draft-task";
        list.append(li);
      } else {
        list = null;
        if (heading) article.append(node("h" + heading[1].length, heading[2]));
        else if (line.trim()) article.append(node("p", line));
      }
    }
    return article;
  }

  function draftControls(markdown) {
    const panel = node("details");
    panel.className = "document-controls";
    const edit = node("textarea");
    edit.setAttribute("aria-label", "Edit Markdown");
    edit.rows = 10;
    edit.value = markdown;
    const preview = node("div");
    const update = () => preview.replaceChildren(renderDraft(edit.value));
    edit.addEventListener("input", update);
    update();
    const print = button("Print / Save PDF", () => {
      if (document.getElementById("print-document")) return;
      const page = renderDraft(edit.value);
      page.id = "print-document";
      document.body.append(page);
      // Some browsers return from print before they capture the page.
      const cleanup = () => page.remove();
      window.addEventListener("afterprint", cleanup, {once: true});
      try { window.print(); } catch (error) {
        window.removeEventListener("afterprint", cleanup);
        cleanup();
        throw error;
      }
    });
    panel.append(node("summary", "Preview, edit or save PDF"), edit, preview, print);
    return panel;
  }

  function formDiscussion(record, send, data) {
    const panel = node("details");
    panel.append(node("summary", "Review this form and ask questions"));
    const preparation = node("div");
    const conversation = node("div");
    conversation.setAttribute("aria-live", "polite");
    const input = node("input");
    input.placeholder = "Ask about this form";
    input.setAttribute("aria-label", "Ask about " + record.title);
    input.maxLength = 3000;
    const history = [];
    const ask = button("Ask", () => submit(input.value.trim()));
    input.addEventListener("keydown", e => {
      if (e.key === "Enter") {
        e.preventDefault();
        submit(input.value.trim());
      }
    });
    async function submit(question) {
      if (!question || ask.disabled) return;
      ask.disabled = input.disabled = true;
      const pending = node("p", "Checking the form…");
      conversation.append(node("strong", question), pending);
      try {
        const result = await send({...data, action:"explain", focus:"goal", form_url:record.url, question, history});
        pending.textContent = result.explanation;
        history.push({question, explanation:result.explanation});
        if (history.length > 4) history.shift();
        input.value = "";
      } catch (error) {
        pending.textContent = error.message;
      } finally {
        ask.disabled = input.disabled = false;
      }
    }
    const review = button("Ask AI if this form fits", () => submit("What does this form prepare and how can I tell if it fits?"));
    panel.append(preparation, conversation, review, input, ask);
    let loaded = false;
    panel.addEventListener("toggle", async () => {
      if (!panel.open || loaded) return;
      loaded = true;
      preparation.textContent = "Loading form instructions…";
      try {
        const result = await send({...data, action: "form_details", form_url: record.url});
        preparation.replaceChildren(node("strong", "Who can use this form"),
          node("p", result.eligibility || "Check with the provider."),
          node("strong", "Before you start"), node("p", result.preparation || "No instructions listed."));
      } catch (error) {
        loaded = false;
        preparation.textContent = error.message;
      }
    });
    return panel;
  }

  function publishedResources(records, discuss) {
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
      const interview = discuss && destination.pathname.includes("/forms/");
      item.append(interview ? node("strong", record.title) : title);
      if (record.description) item.append(node("p", record.description));
      if (record.phone || record.updated) {
        const details = [record.phone, record.updated && "Listed as updated " + record.updated]
          .filter(Boolean).join(" · ");
        item.append(node("p", details));
      }
      if (interview) {
        title.textContent = "Open on Court Forms Online";
        title.target = "_blank";
        item.append(discuss(record), title);
      }
      list.append(item);
    }
    return list;
  }

  function formButton(open) {
    const control = button("Open as form", open, "quiet open-tool-form");
    control.setAttribute("aria-haspopup", "dialog");
    return control;
  }

  function mount(root, rules, snapshot, send, identity, voiceOptions = null, force = false) {
    const previous = mounted.get(root);
    if (!force && previous && previous.identity === identity) {
      previous.updateSnapshot(snapshot);
      return;
    }
    mounted.get(root)?.destroy(root.dataset?.thread === "transcript");
    root.replaceChildren();
    root.hidden = !rules.length;
    const thread = root.ownerDocument?.getElementById(root.dataset.thread) || root;
    const composer = root.ownerDocument?.getElementById(root.dataset.composer);
    const checklist = composer?.form?.querySelector('button[name="checklist"]');
    const canDraft = rules.some(rule => rule.tool && rule.key === "markdown_document_v1");
    function updateChecklist() {
      if (checklist) checklist.hidden = !canDraft || !!active;
    }
    const turns = new Set();
    let active, paused;
    updateChecklist();
    function clearTurns(keepResults = false) {
      active = paused = null;
      updateChecklist();
      for (const turn of turns) turn.dispose(keepResults);
      turns.clear();
    }
    function append(role, text) {
      const message = node("div", text);
      message.className = "message " + role;
      thread.append(message);
      message.scrollIntoView?.({block: "nearest"});
      return message;
    }
    function activate(turn) {
      if (active && active !== turn) active.pause();
      if (turn && turn.key === paused) paused = undefined;
      active = turn;
      updateChecklist();
    }
    function launch(rule, check = {}, message) {
      const turn = interaction(rule, check, message);
      turns.add(turn);
      return turn;
    }
    function picker(container, manual) {
      const label = node("label", "Choose a tool or rule");
      const select = node("select");
      for (const tools of [true, false]) {
        const group = node("optgroup");
        group.label = tools ? "Tools" : "Rules";
        for (const rule of rules.filter(r => !!r.tool === tools)) {
          const option = node("option", rule.title);
          option.value = rule.key;
          group.append(option);
        }
        if (group.children.length) select.append(group);
      }
      select.value = rules[0].key;
      label.append(select);
      const controls = node("div");
      controls.className = "actions";
      function begin(asForm) {
        const rule = rules.find(r => r.key === select.value);
        if (manual) container.open = false;
        const turn = launch(rule, {}, manual ? null : container);
        turn.begin(asForm);
      }
      controls.append(button("Start in chat", () => begin(false), ""), formButton(() => begin(true)));
      container.append(label, controls);
    }
    function discussionFor(key) {
      if (key !== "court_forms_v1" || !rules.some(rule => rule.tool && rule.key === key)) return;
      const data = {key, snapshot};
      return record => formDiscussion(record, send, data);
    }
    mounted.set(root, {
      discussionFor,
      identity, updateSnapshot: value => { snapshot = value; }, clearTurns, destroy: clearTurns, pausedRule: () => paused,
      stop: () => { for (const turn of turns) turn.stop(); },
      reset: () => { clearTurns(); mount(root, rules, snapshot, send, identity, voiceOptions, true); },
      receive: (text, dictated) => active?.receive(text, dictated),
      show(message, result) {
        const check = result.guided_check;
        const rule = rules.find(r => r.key === (check?.key || result.tool_used));
        if (check && (!rule || check.snapshot !== snapshot)) {
          activate(null);
          message.textContent = "This check changed. Reload the page and start a new conversation.";
        } else if (check) {
          launch(rule, check, message).begin(false);
        } else if (result.tool_picker === snapshot) {
          activate(null);
          picker(message, false);
        } else {
          activate(null);
          if (rule && result.tool_inputs) {
            launch(rule, {suggestions: result.tool_inputs}, message).offerForm();
          }
        }
      },
    });
    if (!rules.length) return;
    const details = node("details");
    details.append(node("summary", root.dataset?.label || "Tools and rules"));
    root.append(details);
    picker(details, true);

    function interaction(selection, check, initial) {
      const requested = new Set(check.requested || []);
      const discussions = new Map();
      const messages = new Set();
      const visible = (values = answers) => activeFields(selection, values, requested);
      const data = {key: selection.key, get snapshot() { return snapshot; }};
      const external = selection.external_provider;
      const shared = selection.key === "opinions_v1" ? "query" : "address";
      let answers = {...check.suggestions};
      if (external) delete answers.consent;
      for (const field of selection.fields) {
        if (field.key !== check.focus && Object.hasOwn(field, "default"))
          answers[field.key] ??= field.default;
      }
      let pending = {};
      let correction;
      let card = initial;
      let controls, dialog, voice;
      let busy = false, disposed = false;
      const missing = () => correction || visible().find(f => !Object.hasOwn(answers, f.key));
      const stop = () => voice?.stop();
      function pause() {
        stop();
        if (active === turn) { active = null; updateChecklist(); }
        controls?.remove();
      }
      function dispose(keep) {
        disposed = true;
        pause();
        dialog?.remove();
        voice?.destroy();
        for (const item of messages) {
          if (!keep) item.replaceChildren();
          else item.querySelectorAll("button").forEach(b => b.remove());
        }
      }
      const turn = {key: selection.key, begin, receive, pause, stop, dispose, offerForm};
      function begin(asForm) {
        activate(turn);
        prompt(check.clarification, true);
        if (asForm) openForm();
      }
      function label(field, value) {
        return field.choices?.find(([key]) => key === value)?.[1] ??
          (typeof value === "boolean" ? value ? "Yes" : "No" : String(value));
      }
      function summary(values) {
        return selection.fields.filter(f => Object.hasOwn(values, f.key))
          .map(f => f.label + ": " + label(f, values[f.key])).join(". ");
      }
      function focusChat() {
        card.scrollIntoView?.({block: "nearest"});
        composer?.focus({preventScroll: true});
      }
      function say(text, first = false) {
        controls?.remove();
        if (first && initial) card = initial;
        else card = append("assistant", "");
        messages.add(card);
        card.replaceChildren();
        card.className = "message assistant tool-reply";
        if (first) {
          const title = node("strong", selection.title);
          title.className = "tool-result-label";
          card.append(title);
        }
        card.append(node("span", text));
        return card;
      }
      function offerForm() {
        messages.add(card);
        controls = node("div");
        controls.className = "actions tool-controls";
        controls.append(formButton(openForm));
        if (active === turn) {
          if (selection.manual_only && missing()) {
            controls.append(button("Ask AI about this field", async () => {
              if (busy || disposed || active !== turn) return;
              busy = true;
              try {
                const reply = await explain(missing(), "Explain this field without using my answers.");
                if (!disposed && active === turn) prompt(reply);
              } catch (error) {
                if (!disposed && active === turn) prompt(error.message);
              } finally { busy = false; }
            }, "quiet"));
          }
          if (!selection.tool && !external) controls.append(button("Pause rule", suspend, "quiet"));
          controls.append(button("Cancel", cancel, "quiet"));
        }
        card.append(controls);
      }
      function suspend() {
        pause();
        paused = selection.key;
        controls = node("div");
        controls.className = "actions tool-controls";
        controls.append(button("Resume rule", () => {
          if (disposed || busy) return;
          activate(turn);
          prompt();
        }, "quiet"));
        card.append(controls);
        composer?.focus({preventScroll: true});
      }
      function cancel() {
        if (busy) return;
        pause();
        say(external ? "Lookup canceled." : "Check canceled.");
        focusChat();
      }
      function prompt(message, first = false) {
        const field = missing();
        const parts = [];
        if ((first || !field) && !external && Object.keys(answers).length) parts.push(summary(answers) + ".");
        if (message) parts.push(message);
        if (Object.keys(pending).length) {
          parts.push(summary(pending) + ". Is that right?");
        } else if (!field) {
          parts.push("Ready to check these answers? Reply yes or open the form to edit them.");
        } else if (!first || !check.clarification) {
          if (external && field.key === "consent") parts.push((shared === "query" ? "Search to share: " : "Address to share: ") + answers[shared]);
          parts.push(field.question);
          if (field.hint) parts.push(field.hint);
          if (field.choices?.length) {
            const choices = field.choices.filter(([key]) => allowedChoice(field, key, answers));
            parts.push(choices.length <= 10 ? choices.map(c => c[1]).join(" · ")
              : "Open the form to search the available choices.");
          }
        }
        say(parts.join("\n\n"), first);
        offerForm();
        focusChat();
      }
      async function explain(field, question) {
        const history = discussions.get(field.key) || [];
        const {explanation, continue_chat} = await send({...data, action: "explain", focus: field.key, question, history});
        if (continue_chat && !selection.tool && !external) return continueChat;
        discussions.set(field.key, [...history, {question, explanation}].slice(-4));
        return explanation;
      }
      function merge(values) {
        if (correction && Object.hasOwn(values, correction.key)) correction = null;
        Object.assign(answers, values);
        for (const field of selection.fields) {
          if (!allowedChoice(field, answers[field.key], answers)) delete answers[field.key];
        }
        answers = Object.fromEntries(visible().filter(f => Object.hasOwn(answers, f.key))
          .map(f => [f.key, answers[f.key]]));
        pending = {};
      }
      async function advance(values) {
        merge(values);
        if (missing()) prompt();
        else await run();
      }
      function receive(text, dictated = false) {
        if (!text || disposed || dialog) return;
        if (busy) return false;
        return respond(text, dictated);
      }
      async function respond(text, dictated) {
        busy = true;
        controls?.remove();
        const user = append("user", text);
        messages.add(user);
        const waiting = append("assistant", "Thinking…");
        try {
          const result = await processReply(text, dictated);
          if (result === continueChat && !disposed && active === turn) {
            user.remove();
            messages.delete(user);
            suspend();
            return continueChat;
          }
        } catch (error) {
          if (!disposed && active === turn) prompt(error.message);
        } finally {
          waiting.remove();
          busy = false;
        }
        return card.querySelector?.(".rule-check-answer, span")?.textContent || card.textContent;
      }
      async function processReply(text, dictated) {
        const short = text.toLowerCase().replace(/[.!]+$/, "").trim().replace(/’/g, "'");
        if (/^(cancel|stop|quit|never mind|nevermind)$/.test(short)) {
          busy = false;
          cancel();
          return;
        }
        if (/^(?:open (?:as |the )?form|edit (?:my )?answers|change an answer)$/.test(short)) {
          offerForm();
          return openForm();
        }
        if (text.length > 3000) return prompt("Please use a shorter reply.");
        const yes = /^(yes|yes,? that's right|that's right|correct|confirm|run the check|check my answers)$/.test(short);
        const no = /^(no|no,? that's wrong|that's wrong|not right)$/.test(short);
        const keys = Object.keys(pending);
        const field = keys.length === 1 ? selection.fields.find(f => f.key === keys[0]) : missing();
        if (!selection.tool && !external && /^(?:pause|pause (?:this |the )?rule|back to chat)$/.test(short)) {
          suspend();
          return;
        }
        if (field && !selection.manual_only && (/\?$/.test(text) ||
            /^(what|why|how|who|which|when|where|does|do i|should i|is (it|this|that)|can you|could you|tell me|help me|explain|clarify|i don['’]t understand|give me an example)\b/i.test(text))) {
          const reply = await explain(field, text);
          if (reply === continueChat) return continueChat;
          if (!disposed && active === turn) prompt(reply);
          return;
        }
        if (keys.length && yes) return advance(pending);
        if (keys.length && no) {
          pending = {};
          return prompt();
        }
        if (!field) {
          if (yes) return run();
          offerForm();
          return openForm();
        }
        if (external && field.key === "consent") {
          if (no) { busy = false; return cancel(); }
          if (short === "yes" && !dictated) return advance({consent: true});
          return prompt("Type yes or no, or open the form to change the " + shared + ".");
        }
        if (selection.manual_only) {
          if (text.length > (field.max_length || 160)) return prompt("Please use a shorter answer.");
          const match = field.choices?.find(c => c.some(v => v.toLowerCase() === short));
          if (field.choices && !match) return prompt("Choose a listed option or open the form.");
          const value = match ? match[0] : text;
          if (dictated) {
            pending = {[field.key]: value};
            return prompt();
          }
          return advance({[field.key]: value});
        }
        const focus = keys.length > 1 ? null : field.key;
        const proposed = await send({...data, action: "suggest", description: text, focus});
        if (disposed || active !== turn) return;
        const values = proposed.facts;
        const combined = {...answers, ...values};
        const fields = visible(combined).filter(f => Object.hasOwn(values, f.key) && allowedChoice(f, values[f.key], combined));
        if (!fields.length) return prompt("I couldn’t identify an answer. Try a short reply or open the form.");
        pending = Object.fromEntries(fields.map(f => [f.key, values[f.key]]));
        if (!dictated && proposed.direct && fields.length === 1 && fields[0].key === focus) return advance(pending);
        prompt();
      }
      function openForm(issue) {
        if (dialog || disposed) return;
        stop();
        const values = {...answers, ...pending};
        if (external) delete values.consent;
        const original = {...values};
        dialog = node("dialog");
        dialog.className = "tool-form";
        dialog.setAttribute("aria-label", selection.title);
        const form = node("form");
        dialog.append(node("h2", selection.title));
        if (typeof issue === "string") dialog.append(node("p", issue));
        dialog.append(form);
        const inputs = new Map();
        const all = new Set(selection.fields.map(f => f.key));
        for (const field of selection.fields) {
          const optional = field.on_demand && !requested.has(field.key);
          const group = node("fieldset");
          group.className = "tool-field";
          group.append(node("legend", field.question));
          if (field.hint) group.append(node("p", field.hint));
          const read = fieldEditor(group, field, values[field.key]);
          if (optional) {
            group.querySelectorAll("[required]").forEach(control => control.required = false);
            group.append(node("small", "Optional"));
          }
          inputs.set(field.key, {group, read, field});
          form.append(group);
        }
        function refresh() {
          for (const [key, {group, read, field}] of inputs) {
            if (field.choice_when) {
              const select = group.querySelector("select");
              for (const option of select.options) {
                option.disabled = option.hidden = !allowedChoice(field, option.value, values);
              }
              if (!allowedChoice(field, select.value, values)) select.value = "";
            }
            const enabled = activeFields(selection, values, all).some(f => f.key === key);
            group.hidden = group.disabled = !enabled;
            const value = enabled ? read() : undefined;
            if (value === undefined || value === "" || Number.isNaN(value)) delete values[key];
            else values[key] = value;
          }
        }
        function changed(event) {
          if (external && inputs.get(shared)?.group.contains(event.target)) {
            inputs.get("consent")?.group.querySelectorAll("input").forEach(input => input.checked = false);
          }
          refresh();
        }
        form.addEventListener("input", changed);
        form.addEventListener("change", changed);
        refresh();
        function close() {
          dialog.close();
          dialog.remove();
          dialog = null;
        }
        function useForm() {
          correction = null;
          for (const field of selection.fields) {
            if (field.on_demand && Object.hasOwn(values, field.key)) requested.add(field.key);
          }
          answers = {};
          merge(values);
          close();
          activate(turn);
        }
        function resume() {
          refresh();
          // Permission is valid only for an explicit submission of this form.
          if (external) delete values.consent;
          for (const [key, {group}] of inputs) {
            if (!group.hidden && group.querySelector(":invalid")) delete values[key];
          }
          if (Object.keys({...original, ...values}).every(key => values[key] === original[key])) {
            close();
            composer?.focus({preventScroll: true});
            return;
          }
          useForm();
          prompt();
        }
        dialog.addEventListener("cancel", e => { e.preventDefault(); resume(); });
        const actions = node("div");
        actions.className = "actions";
        actions.append(node("button", "Check my answers"), button("Back to chat", resume));
        form.append(actions);
        form.onsubmit = async event => {
          event.preventDefault();
          refresh();
          if (external && values.consent !== true) {
            close();
            activate(turn);
            cancel();
            return;
          }
          useForm();
          if (missing()) return prompt();
          const waiting = append("assistant", "Checking your answers…");
          busy = true;
          try { await run(); } finally { waiting.remove(); busy = false; }
        };
        card.append(dialog);
        dialog.showModal();
      }

      function fieldEditor(form, field, value) {
        const label = node("label", field.label);
        let readAnswer;
        if (field.choices) {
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
          const choices = node("div");
          choices.className = "rule-check-choices";
          choices.setAttribute("role", "radiogroup");
          choices.setAttribute("aria-label", field.label);
          for (const [key, text] of [[true, "Yes"], [false, "No"]]) {
            const choice = node("label", text);
            const radio = node("input");
            radio.type = "radio";
            radio.name = field.key;
            radio.required = true;
            radio.value = String(key);
            radio.checked = value === key;
            choice.prepend(radio);
            choices.append(choice);
          }
          form.append(choices);
          readAnswer = () => {
            const selected = choices.querySelector("input:checked");
            return selected ? selected.value === "true" : undefined;
          };
        } else {
          const input = node(field.key === "markdown" ? "textarea" : "input");
          if (field.key !== "markdown") input.type = field.format === "date" ? "date" : field.type;
          input.required = true;
          if (field.type === "number") {
            input.step = field.whole ? "1" : "any";
            input.inputMode = field.whole ? "numeric" : "decimal";
            input.min = field.whole ? 1 : -1e12;
            input.max = 1e12;
          } else {
            input.maxLength = field.max_length || 160;
            input.pattern = ".*\\S.*";
          }
          input.value = String(value ?? "");
          label.append(input);
          form.append(label);
          readAnswer = () => field.type === "number" ? input.valueAsNumber : input.value.trim();
        }
        return readAnswer;
      }

      async function run() {
        controls?.remove();
        const fields = visible();
        const results = Object.fromEntries(fields.map(field => [field.key, answers[field.key]]));
        if (external) delete answers.consent;
        let result;
        try {
          result = await send({...data, action: "run", confirmed: true, facts: results});
        } catch (error) {
          if (disposed || active !== turn) return;
          if (!external && fields.length > 1 && error.status === 422) {
            prompt(error.message);
            openForm(error.message);
            return;
          }
          correction = external ? fields.find(field => field.key === shared) : fields.at(-1);
          prompt(error.message);
          return;
        }
        if (disposed || active !== turn) return;
        if (result.requires_field && !requested.has(result.requires_field)) {
          requested.add(result.requires_field);
          if (missing()) return prompt(result.follow_up);
        }
        pause();
        say(result.rule.title);
        card.className = "message assistant tool-result";
        const explanation = node("p", result.answer);
        explanation.className = "rule-check-answer";
        const review = node("details");
        review.append(node("summary", "Answers we used"));
        const list = node("dl");
        for (const field of fields) {
          list.append(node("dt", field.label), node("dd", label(field, results[field.key])));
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
          const links = publishedResources(result.resources, discussionFor(selection.key));
          if (links.children.length) card.append(links);
        }
        if (selection.key === "markdown_document_v1") card.append(draftControls(result.answer));
        const {kind, groups} = result.rule;
        if (kind !== "unavailable" && (groups.length || kind === "general")) {
          card.append(ruleSummary(result.rule));
        }
        const calculated = result.calculated;
        if (calculated?.length) {
          const breakdown = node("details");
          breakdown.append(node("summary", "Calculated facts"));
          const figures = node("dl");
          for (const {label, value} of calculated) {
            figures.append(node("dt", label), node("dd", value));
          }
          breakdown.append(figures);
          card.append(breakdown);
        }
        card.append(review);
        if (canDraft && composer && selection.key !== "markdown_document_v1") {
          const share = node("details");
          const text = node("textarea");
          text.setAttribute("aria-label", "Review result to include in a checklist");
          text.rows = 5;
          text.value = result.answer;
          const note = node("p", "Only this edited result will be added to your message. Review it before sending it to AI.");
          const use = button("Add to message", () => {
            if (active) {
              note.textContent = "Finish or cancel the current guided check before adding a result to chat.";
              return;
            }
            const message = [composer.value.trim(), "Make a checklist for me using this result:", text.value.trim()].filter(Boolean).join("\n\n");
            if (composer.maxLength > 0 && message.length > composer.maxLength) {
              note.textContent = "Shorten the result before adding it to your message.";
              return;
            }
            composer.value = message;
            share.open = false;
            composer.focus();
          });
          share.append(node("summary", "Include this result in a checklist"), note, text, use);
          card.append(share);
        }
        offerForm();
        if (selection.key === "federal_poverty_guideline" && !requested.has("annual_income")) {
          controls.append(button("Compare annual income", () => {
            requested.add("annual_income");
            activate(turn);
            prompt();
          }, "quiet"));
        }
        if (!selection.manual_only && voiceOptions) {
          voice = window.AskLitRuleVoice?.mount(card, {...voiceOptions,
            getReply: () => result.rule.title + ". " + result.answer});
        }
        explanation.setAttribute("role", "status");
        focusChat();
      }
      return turn;
    }
  }

  function showTool(message, result, root) {
    if (result.tool_used === "markdown_document_v1" && result.answer) message.append(draftControls(result.answer));
    if (result.tool_title) {
      const label = node("strong", "Used “" + result.tool_title + "”");
      label.className = "tool-result-label";
      message.prepend(label);
    }
    if (result.tool_links?.length) {
      const links = publishedResources(result.tool_links, mounted.get(root)?.discussionFor(result.tool_used));
      if (links.children.length) message.append(links);
    }
    if (root) mounted.get(root)?.show?.(message, result);
  }

  function reply(root, input, spokenText) {
    const text = (spokenText ?? input.value).trim();
    const response = mounted.get(root)?.receive(text, spokenText !== undefined);
    if (response === false) return Promise.resolve(null);
    if (response && spokenText === undefined) {
      input.value = "";
      return response.then(result => {
        if (result === continueChat && !input.value) input.value = text;
        return result;
      });
    }
    return response;
  }

  return {mount, showTool, reply, continueChat, pausedRule: root => mounted.get(root)?.pausedRule(),
    clearTurns: (root) => mounted.get(root)?.clearTurns(), reset: (root) => mounted.get(root)?.reset(), stop: (root) => mounted.get(root)?.stop()};
})();
