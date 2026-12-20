/* Rules editor. Rule definitions are evaluated only by the server. */
let ruleRenderGeneration = 0;
function renderRules(message = "") {
  const generation = ++ruleRenderGeneration;
  const id = bot.id;
  const path = "/bots/" + id + "/rules";
  const root = $("rule-editor");
  const library = $("rule-library");
  const status = $("rule-status");
  root.replaceChildren();
  library.replaceChildren();
  status.textContent = message;
  const rules = bot.config.rules ??= [];
  let canPublish = false;
  const types = [["number", "Number"], ["text", "Text"], ["boolean", "Yes / No"], ["date", "Date"]];
  const calculationTypes = [...types,
    ["time", "Time"], ["date_time", "Date and time"],
    ["days_time_duration", "Days and time duration"], ["years_months_duration", "Years and months duration"],
    ["list", "List"], ["context", "Context"], ["range", "Range"],
  ];
  const tableFact = (fact) => types.some(([type]) => type === fact.type);
  const ops = [
    ["equals", "is"], ["not_equals", "is not"],
    ["greater_than", "is greater than"], ["greater_than_or_equal", "is at least"],
    ["less_than", "is less than"], ["less_than_or_equal", "is at most"],
  ];

  function field(parent, label, value, set, { choices, type, multiline } = {}) {
    const wrapper = el("label", label + " ");
    const input = el(choices ? "select" : multiline ? "textarea" : "input");
    if (choices) {
      input.setAttribute("aria-label", label);
      choices.forEach(([key, text]) => option(input, key, text));
    }
    else if (multiline) input.rows = 2;
    else {
      input.type = type || "text";
      if (type === "number") input.step = "any";
    }
    input.value = value ?? "";
    input.addEventListener(choices ? "change" : "input", () => set(input.value));
    wrapper.append(input);
    parent.append(wrapper);
    return input;
  }

  function expandableEditor(input) {
    // Explicit line breaks already give the editor height. Only long lines need width.
    function measure() {
      const longest = Math.max(...input.value.split("\n").map(line => line.length));
      input.style.setProperty("--line-length", longest);
    }
    input.classList.add("expandable-editor");
    input.addEventListener("focus", measure);
    input.addEventListener("input", measure);
  }

  function mutate(change) {
    change();
    markDirty();
  }

  function refresh(change, focusId) {
    mutate(change);
    draw();
    document.getElementById(focusId)?.focus();
  }

  function draftRule(rule, i, row, openerId) {
    const whole = !rule;
    const dialog = el("dialog", undefined, "rule-draft-dialog");
    const title = el("h2", whole ? "Draft rule with AI" : row ? "Describe a change" : "Describe a row");
    title.id = "rule-draft-title";
    dialog.setAttribute("aria-labelledby", title.id);
    dialog.append(title, el("p", whole
      ? "Describe the questions, conditions and answers. Use fictional examples. You can review and edit the draft before saving."
      : "Use the facts already in this rule and fictional examples."));
    const model = field(dialog, "Drafting model", me.rule_model_preset, clearProposal,
      {choices: me.models.map(key => [key, me.model_labels[key] || key])});
    const description = field(dialog, whole ? "What should the rule do?" : row ? "What should change?" : "When should this row match?", "",
      clearProposal, {multiline: true});
    description.maxLength = whole ? 6000 : 2000;
    if (whole) description.rows = 5;
    const example = whole
      ? "For example, ask how many people are attending. For up to 30 people, recommend Room A. For larger groups, recommend Room B."
      : row ? "For example, increase the room capacity to 40."
      : "For example, the group needs at most 30 seats.";
    const hint = el("p", example, "muted");
    hint.id = "rule-draft-example";
    description.setAttribute("aria-describedby", hint.id);
    dialog.append(hint);
    const answer = whole ? null : field(dialog, "Answer", row?.answer ?? "", () => {
      apply.disabled = !proposal || !answer.value.trim();
    }, {multiline: true});
    if (answer) answer.maxLength = 1000;
    const replies = new Map();
    const followUps = el("div");
    const preview = el("div");
    const feedback = el("p");
    feedback.setAttribute("role", "status");
    let proposal = null;
    let busy = false;
    const before = row && JSON.stringify(row);
    const fieldSnapshot = rule && JSON.stringify([rule.fields, rule.computed_facts]);
    const actions = el("div", undefined, "actions dialog-actions");
    const apply = action(whole ? "Add to editor" : "Apply to table", () => {
      if (!active() || !proposal || (answer && !answer.value.trim())) return;
      if (whole) {
        dialog.close();
        refresh(() => rules.push(proposal), "rule-" + rules.length);
        status.textContent = "Rule added. Review and test it before saving.";
        return;
      }
      const next = {conditions: proposal, answer: answer.value.trim()};
      const position = row ? rule.rows.indexOf(row)
        : (rule.rows.length && !rule.rows.at(-1).conditions.length ? rule.rows.length - 1 : rule.rows.length);
      dialog.close();
      refresh(() => rule.rows.splice(position, row ? 1 : 0, next), "rule-" + i + "-row-" + position);
      status.textContent = "Row updated. Save the AskLIT to keep it.";
    });
    apply.disabled = true;
    const generateLabel = whole ? "Generate draft" : "Draft conditions";
    const draft = action(generateLabel, async () => {
      clearProposal();
      if (!description.value.trim()) {
        feedback.textContent = whole ? "Describe the rule first." : "Describe when the row should match or what should change.";
        description.focus();
        return;
      }
      const clarifications = [];
      for (const [question, input] of replies) {
        if (!input.value.trim()) {
          feedback.textContent = "Enter your answer before continuing.";
          input.focus();
          return;
        }
        clarifications.push({question, answer: input.value.trim()});
      }
      busy = true;
      for (const input of replies.values()) input.readOnly = true;
      description.readOnly = model.disabled = true;
      feedback.textContent = whole ? "Drafting and checking the rule. Studio may ask the model for one correction." : "Drafting conditions…";
      try {
        const inputs = {description: description.value.trim(), model_preset: model.value, clarifications};
        const result = whole ? await api(path + "/draft", "POST", inputs)
          : await api(path + "/draft-row", "POST", {
            ...inputs, fields: rule.fields,
            calculated: (rule.computed_facts || []).filter(tableFact).map(({key, label, type}) => ({key, label, type})),
            current_conditions: row?.conditions ?? [],
          });
        if (!active()) return;
        if (result.status === "clarify") {
          const question = result.question;
          if (replies.has(question)) {
            feedback.textContent = "The model asked this again. Add detail to your answer and continue.";
            replies.get(question).focus();
            return;
          }
          if (replies.size >= 12) {
            feedback.textContent = question + " Add further details to the original description and try again.";
            return;
          }
          const reply = field(followUps, question, "", clearProposal, {multiline: true});
          reply.maxLength = 2000;
          replies.set(question, reply);
          draft.textContent = "Send answer";
          feedback.textContent = "Answer the question above to continue drafting.";
          reply.focus();
          return;
        }
        draft.textContent = generateLabel;
        if (whole) {
          proposal = result.rule;
          const base = proposal.key.slice(0, 36);
          for (let n = 2; rules.some(r => r.key === proposal.key); n++) proposal.key = base + "_" + n;
          preview.append(el("h3", proposal.title), el("p", proposal.description));
          const facts = [...proposal.fields, ...(proposal.computed_facts || [])];
          for (const fact of facts) preview.append(el("p", fact.key + " · " + (fact.question || fact.expression)));
          const rows = el("ol");
          for (const entry of proposal.rows) {
            const conditions = entry.conditions.map(c =>
              c.field + " " + ops.find(([key]) => key === c.op)[1] + " " + JSON.stringify(c.value));
            rows.append(el("li", (conditions.join(" and ") || "Always") + " → " + entry.answer));
          }
          preview.append(rows, el("p", "Otherwise → " + proposal.fallback));
          feedback.textContent = "Review the draft or change your description and generate it again.";
          apply.disabled = false;
          return;
        }
        proposal = result.conditions;
        preview.append(el("h3", "Proposed conditions"));
        const list = el("ul");
        for (const c of proposal) {
          const fact = [...rule.fields, ...(rule.computed_facts || [])].find((f) => f.key === c.field);
          const comparison = ops.find(([key]) => key === c.op)[1];
          const value = typeof c.value === "boolean" ? (c.value ? "Yes" : "No")
            : typeof c.value === "string" ? JSON.stringify(c.value) : String(c.value);
          list.append(el("li", (fact.label || fact.key) + " " + comparison + " " + value));
        }
        preview.append(list);
        feedback.textContent = "Review the conditions and answer before applying.";
        apply.disabled = !answer.value.trim();
      } catch (error) {
        if (dialog.open) feedback.textContent = error.message;
      } finally {
        busy = false;
        for (const input of replies.values()) input.readOnly = false;
        description.readOnly = model.disabled = false;
      }
    });
    const cancel = action("Cancel", () => dialog.close(), "quiet");
    actions.append(cancel, draft, apply);
    dialog.append(followUps, feedback, preview, actions);
    document.body.append(dialog);
    dialog.addEventListener("close", () => {
      dialog.remove();
      if (document.activeElement === document.body && bot?.id === id && !$("tab-rules").hidden) {
        document.getElementById(openerId)?.focus();
      }
    });
    dialog.showModal();
    description.focus();

    function active() {
      return dialog.open && generation === ruleRenderGeneration && bot?.id === id &&
        bot.config.rules === rules && (whole ? rules.length < 8 : rules[i] === rule && JSON.stringify([rule.fields, rule.computed_facts]) === fieldSnapshot &&
        (row ? rule.rows.includes(row) && JSON.stringify(row) === before : rule.rows.length < 20));
    }

    function clearProposal() {
      if (busy) return;
      proposal = null;
      preview.replaceChildren();
      feedback.textContent = "";
      apply.disabled = true;
    }
  }

  async function chooseExample() {
    const examples = await api("/rules/examples");
    if (generation !== ruleRenderGeneration || bot?.id !== id || $("tab-rules").hidden) return;
    if (bot.config.rules !== rules || rules.length >= 8) return;
    const dialog = $("rule-examples-dialog");
    const list = $("rule-examples-list");
    list.replaceChildren();
    for (const rule of examples) {
      const card = el("button", undefined, "card");
      card.type = "button";
      card.append(el("span", rule.title, "example-title"), el("span", rule.description, "example-summary muted"));
      card.disabled = rules.some(r => r.key === rule.key);
      if (card.disabled) card.append(el("span", "Already added", "example-badge"));
      card.onclick = () => {
        dialog.close();
        refresh(() => rules.push(structuredClone(rule)), "rule-" + rules.length);
        status.textContent = "Example added. Review and test the rule, then save to keep it.";
      };
      list.append(card);
    }
    $("rule-examples-close").onclick = () => dialog.close();
    dialog.showModal();
  }

  const showAll = new WeakSet();

  function tableDialog(title) {
    const dialog = el("dialog", undefined, "rule-draft-dialog");
    dialog.setAttribute("aria-label", title);
    const heading = el("div", undefined, "dialog-header");
    heading.append(el("h2", title), action("Close", () => dialog.close(), "quiet"));
    dialog.append(heading);
    dialog.addEventListener("close", () => dialog.remove(), {once: true});
    document.body.append(dialog);
    return dialog;
  }

  // Keep comparisons on the same fact together, e.g. age >= 18 and age < 65.
  function editCell(row, fact, matches, number, apply) {
    const dialog = tableDialog("Row " + number + " · " + (fact.label || fact.key));
    const form = el("form");
    dialog.append(form);
    const limits = 8 - row.conditions.length + matches.length;
    const entries = [];
    const list = el("div");
    const add = action("Add another comparison", () => append().focus());
    const buttons = el("div", undefined, "actions dialog-actions");
    const save = el("button", "Apply");
    buttons.append(save, action("Use any value", () => {
      dialog.close();
      apply([]);
    }, "secondary"));
    form.append(list, add, buttons);
    function append(condition = {}) {
      const group = el("div", undefined, "rule-comparison");
      const comparison = el("select");
      comparison.setAttribute("aria-label", "Comparison");
      const choices = ["number", "date"].includes(fact.type) ? ops : ops.slice(0, 2);
      for (const [value, label] of choices) option(comparison, value, label);
      comparison.value = condition.op || "equals";
      const input = el(fact.type === "boolean" ? "select" : "input");
      if (fact.type === "boolean") {
        option(input, "true", "Yes");
        option(input, "false", "No");
      } else {
        input.type = fact.type;
        if (fact.type === "number") input.step = "any";
        if (fact.type === "text") input.maxLength = 160;
      }
      input.required = true;
      input.setAttribute("aria-label", "Value");
      input.value = condition.value ?? (fact.type === "boolean" ? "true" : "");
      const remove = action("Remove", () => {
        group.remove();
        entries.splice(entries.indexOf(entry), 1);
        update();
        add.focus();
      }, "quiet");
      const entry = {comparison, input, remove};
      entries.push(entry);
      group.append(comparison, input, remove);
      list.append(group);
      update();
      return input;
    }
    function update() {
      add.disabled = entries.length >= limits;
      for (const entry of entries) entry.remove.hidden = entries.length === 1;
    }
    if (matches.length) matches.forEach(append);
    else append();
    form.onsubmit = (event) => {
      event.preventDefault();
      const next = entries.map(({comparison, input}) => ({
        field: fact.key, op: comparison.value,
        value: fact.type === "number" ? input.valueAsNumber :
          fact.type === "boolean" ? input.value === "true" : input.value,
      }));
      dialog.close();
      apply(next);
    };
    dialog.showModal();
    entries[0].input.focus();
  }

  function decisionTable(rule, i, key, allFacts) {
    const section = el("fieldset", undefined, "rule-section rule-decisions");
    section.append(el("legend", "Decision table"));
    const intro = el("p");
    intro.append(el("strong", "Each row gives one answer. "),
      "AskLit reads from top to bottom and uses the first row where all conditions match. “Any” accepts every value.");
    section.append(intro);
    const available = allFacts.filter(tableFact);
    const used = available.filter(f => rule.rows.some(row => row.conditions.some(c => c.field === f.key)));
    const compact = available.length > 4 && used.length && used.length < available.length;
    const columns = compact && !showAll.has(rule) ? used : available;
    if (compact) {
      const toggle = el("label", undefined, "choice");
      const check = el("input");
      check.type = "checkbox";
      check.id = key + "-all-columns";
      check.checked = showAll.has(rule);
      check.onchange = () => {
        if (check.checked) showAll.add(rule);
        else showAll.delete(rule);
        draw();
        $(check.id).focus();
      };
      toggle.append(check, "Show all " + available.length + " facts as columns");
      section.append(el("p", "The table shows one column per condition variable. Other facts can supply values to formulas and answers.", "muted"));
      section.append(toggle);
    }
    if (available.length) {
      const hint = el("p", "To include a value in an answer, wrap its variable name in double braces, like ", "muted");
      hint.append(el("code", "{{" + available.at(-1).key + "}}"), ".");
      section.append(hint);
    }
    const viewport = el("div", undefined, "rule-table-scroll");
    viewport.tabIndex = 0;
    const table = el("table", undefined, "rule-table");
    table.setAttribute("aria-label", "Decision table for " + (rule.title || "rule " + (i + 1)));
    const width = Math.max(1, columns.length);
    table.style.setProperty("--conditions-width", (width * 7.25 + 3.6) + "rem");
    const head = el("thead");
    const band = el("tr");
    const order = el("th", "Row", "rule-order");
    order.scope = "col";
    order.rowSpan = 2;
    const when = el("th", "If all conditions match", "rule-if");
    when.colSpan = width;
    when.scope = "colgroup";
    const then = el("th", "Then give this answer", "rule-then");
    then.scope = "col";
    then.rowSpan = 2;
    band.append(order, when, then);
    const labels = el("tr");
    if (!columns.length) labels.append(el("th", "Add a fact above to define conditions."));
    for (const fact of columns) {
      const th = el("th", fact.label || fact.key);
      th.scope = "col";
      labels.append(th);
    }
    head.append(band, labels);
    const body = el("tbody");
    function answerCell(label, value, id, change) {
      const cell = el("td", undefined, "rule-answer");
      const wrapper = el("div", undefined, "rule-answer-box");
      const input = el("textarea");
      input.id = id;
      input.rows = 2;
      input.maxLength = 1000;
      input.setAttribute("aria-label", label);
      input.value = value;
      expandableEditor(input);
      wrapper.dataset.answer = value;
      input.oninput = () => mutate(() => {
        wrapper.dataset.answer = input.value;
        change(input.value);
      });
      wrapper.append(input);
      cell.append(el("span", "Answer", "rule-mobile-label"), wrapper);
      return cell;
    }
    if (!rule.rows.length) {
      const blank = el("tr");
      const cell = el("td", "Add a row to pair conditions with an answer.", "rule-blank");
      cell.colSpan = width + 2;
      blank.append(cell);
      body.append(blank);
    }
    rule.rows.forEach((row, j) => {
      const number = j + 1;
      const rowId = key + "-row-" + j;
      const tr = el("tr");
      const index = el("th", undefined, "rule-order");
      index.scope = "row";
      const menu = action("•••", () => {
        const dialog = tableDialog("Row " + number);
        const buttons = el("div", undefined, "actions");
        function move(offset) {
          dialog.close();
          const target = j + offset;
          refresh(() => {
            [rule.rows[target], rule.rows[j]] = [row, rule.rows[target]];
          }, key + "-row-" + target + "-menu");
        }
        if (j) buttons.append(action("Move up", () => move(-1)));
        if (number < rule.rows.length) buttons.append(action("Move down", () => move(1)));
        const revise = action("Revise with AI", () => {
          dialog.close();
          draftRule(rule, i, row, menu.id);
        });
        revise.disabled = !rule.fields.length;
        buttons.append(revise, action("Remove row", () => {
          dialog.close();
          refresh(() => rule.rows.splice(j, 1), key + "-add-row");
        }, "secondary danger"));
        dialog.append(buttons);
        dialog.showModal();
      }, "quiet");
      menu.id = rowId + "-menu";
      menu.title = "Row " + number + " actions";
      menu.setAttribute("aria-label", menu.title);
      menu.setAttribute("aria-haspopup", "dialog");
      index.append(el("span", "Row ", "rule-mobile-label"), String(number), menu);
      if (!row.conditions.length && number < rule.rows.length) {
        section.append(el("p", "Row " + number + " matches every case. Add a condition or move it to the end.", "error"));
      }
      tr.append(index);
      if (!columns.length) tr.append(el("td", "Always matches"));
      columns.forEach(fact => {
        const cell = el("td", undefined, "rule-input");
        const id = rowId + "-fact-" + allFacts.indexOf(fact);
        const matches = row.conditions.filter(c => c.field === fact.key);
        const apply = next => refresh(() => {
          row.conditions = [...row.conditions.filter(c => c.field !== fact.key), ...next];
        }, id);
        const label = fact.label || fact.key;
        const locked = !matches.length && row.conditions.length >= 8;
        let control;
        if (fact.type === "boolean" && matches.length <= 1) {
          control = el("select");
          option(control, "", "Any");
          option(control, "true", "Yes");
          option(control, "false", "No");
          if (matches.length) {
            const c = matches[0];
            control.value = String(c.op === "equals" ? c.value : !c.value);
          }
          control.onchange = () => apply(control.value === "" ? [] :
            [{field: fact.key, op: "equals", value: control.value === "true"}]);
        } else {
          const summary = matches.map(c => ops.find(([op]) => op === c.op)[1] + " " + c.value).join(" and ");
          control = action(summary || "Any", () => editCell(row, fact, matches, number, apply), "secondary");
          control.setAttribute("aria-haspopup", "dialog");
        }
        control.id = id;
        control.disabled = locked;
        if (locked) control.title = "A row can have up to eight conditions.";
        control.classList.add(matches.length ? "has-condition" : "any-condition");
        control.setAttribute("aria-label", "Row " + number + ", " + label +
          (control.tagName === "BUTTON" ? ", " + control.textContent : ""));
        cell.append(el("span", label, "rule-mobile-label"), control);
        tr.append(cell);
      });
      tr.append(answerCell("Answer for row " + number, row.answer, rowId, v => row.answer = v));
      body.append(tr);
    });
    const foot = el("tfoot");
    const fallback = el("tr");
    const otherwise = el("th");
    otherwise.scope = "row";
    otherwise.colSpan = width + 1;
    const fallbackLabel = el("div", "Otherwise", "rule-otherwise");
    fallbackLabel.append(el("span", "When no row matches", "muted"));
    otherwise.append(fallbackLabel);
    fallback.append(otherwise, answerCell("Answer when no row matches", rule.fallback,
      key + "-fallback", v => rule.fallback = v));
    foot.append(fallback);
    table.append(head, body, foot);
    viewport.append(table);
    section.append(viewport);
    const addRow = action("Add row", () => {
      const last = rule.rows.at(-1);
      const at = last && !last.conditions.length ? rule.rows.length - 1 : rule.rows.length;
      refresh(() => rule.rows.splice(at, 0, {conditions: [], answer: ""}), key + "-row-" + at);
    });
    addRow.id = key + "-add-row";
    addRow.disabled = rule.rows.length >= 20;
    const describe = action("Describe a row", () => draftRule(rule, i, null, key + "-describe"));
    describe.id = key + "-describe";
    describe.disabled = !rule.fields.length || rule.rows.length >= 20;
    const actions = el("div", undefined, "actions");
    actions.append(addRow, describe);
    section.append(actions);
    return section;
  }

  function lookupTables(rule, key) {
    const tables = rule.lookup_tables || [];
    const section = el("fieldset", undefined, "rule-section");
    section.append(el("legend", "Lookup tables"));
    const bar = el("div", undefined, "heading");
    const add = action("Add lookup table", () => edit(tables.length));
    add.id = key + "-add-lookup";
    add.disabled = tables.length >= 8;
    bar.append(el("span", "Match an input to a number or text value in a formula.", "muted"), add);
    section.append(bar);
    const grid = el("div", undefined, "lookup-grid");
    tables.forEach((table, index) => {
      const button = action("", () => edit(index), "lookup-preview");
      button.id = key + "-lookup-" + index;
      button.setAttribute("aria-label", "Edit lookup table " + table.key);
      button.append(el("strong", table.key), el("span", "Edit"));
      for (const row of table.rows.slice(0, 8)) {
        button.append(el("span", row.match), el("span", String(row.value)));
      }
      if (table.rows.length > 8) button.append(el("span", "+" + (table.rows.length - 8) + " more"));
      grid.append(button);
    });
    if (tables.length) section.append(grid);
    return section;

    function edit(index) {
      const table = tables[index];
      const dialog = tableDialog(table ? "Edit lookup table" : "New lookup table");
      const form = el("form");
      dialog.append(form);
      const identity = el("div", undefined, "lookup-identity");
      const sample = el("code");
      function updateSample(name) {
        sample.textContent = 'lookup("' + (name || "rates") + '", input)';
      }
      const name = field(identity, "Table name", table?.key, updateSample);
      name.pattern = "[a-z][a-z0-9_]{0,39}";
      name.title = "Start with a lowercase letter. Use lowercase letters, numbers and underscores.";
      name.maxLength = 40;
      name.required = true;
      name.autocapitalize = "none";
      const type = field(identity, "Result type", typeof table?.rows[0].value === "string" ? "text" : "number",
        () => {}, {choices: [["number", "Number"], ["text", "Text"]]});
      const help = el("p");
      updateSample(table?.key);
      help.append("Use ", sample, " with your input variable. Matches are case-sensitive. Add a third argument for a default value.");
      const list = el("div", undefined, "lookup-rows");
      list.append(el("strong", "Match"), el("strong", "Result"), el("span"));
      const rows = [];
      const addRow = action("Add row", () => append().focus());
      function append(row = {}) {
        const match = el("input");
        const value = el("input");
        match.value = row.match ?? "";
        value.value = row.value ?? "";
        match.maxLength = 80;
        value.maxLength = 160;
        match.required = value.required = true;
        const remove = action("Remove", () => {
          rows.splice(rows.indexOf(entry), 1);
          for (const control of [match, value, remove]) control.remove();
          update();
        }, "quiet");
        const entry = {match, value, remove};
        rows.push(entry);
        list.append(match, value, remove);
        update();
        return match;
      }
      function update() {
        addRow.hidden = rows.length >= 64;
        rows.forEach(({match, value, remove}, j) => {
          match.setAttribute("aria-label", "Match " + (j + 1));
          value.setAttribute("aria-label", "Result " + (j + 1));
          remove.setAttribute("aria-label", "Remove lookup row " + (j + 1));
          remove.hidden = rows.length === 1;
          value.inputMode = type.value === "number" ? "decimal" : "text";
        });
      }
      type.onchange = update;
      for (const row of table?.rows || [{}]) append(row);
      const actions = el("div", undefined, "actions dialog-actions");
      const save = el("button", "Apply");
      save.type = "submit";
      actions.append(save);
      if (table) actions.append(action("Remove table", () => {
        dialog.close();
        refresh(() => tables.splice(index, 1), add.id);
      }, "secondary danger"));
      form.append(identity, help, list, addRow, actions);
      form.oninput = event => event.target.setCustomValidity("");
      form.onsubmit = event => {
        event.preventDefault();
        function invalid(input, message) {
          input.setCustomValidity(message);
          input.reportValidity();
          input.setCustomValidity("");
        }
        if (tables.some(t => t !== table && t.key === name.value))
          return invalid(name, "Choose a unique table name.");
        const entries = [];
        for (const row of rows) {
          const match = row.match.value.trim();
          const raw = row.value.value.trim();
          if (!match || entries.some(entry => entry.match === match))
            return invalid(row.match, "Enter a unique match.");
          const value = type.value === "number" ? Number(raw) : raw;
          if (!raw || (type.value === "number" && (!Number.isFinite(value) || Math.abs(value) > 1e12)))
            return invalid(row.value, "Enter a valid " + type.value + " result.");
          entries.push({match, value});
        }
        dialog.close();
        refresh(() => {
          tables[index] = {key: name.value, rows: entries};
          rule.lookup_tables = tables;
        }, key + "-lookup-" + index);
      };
      dialog.showModal();
    }
  }

  function draw() {
    root.replaceChildren();
    rules.forEach((rule, i) => {
      const key = "rule-" + i;
      const panel = el("fieldset", undefined, "rule-card");
      panel.append(el("legend", "Rule " + (i + 1)));
      const identity = el("div", undefined, "rule-identity");
      panel.append(identity);
      field(identity, "Name", rule.title, (v) => mutate(() => rule.title = v)).id = key;
      field(identity, "Rule ID", rule.key, (v) => mutate(() => rule.key = v));
      field(panel, "When to use this rule", rule.description, (v) => mutate(() => rule.description = v), {multiline: true});

      for (const link of document.querySelectorAll("#rule-examples-dialog a[data-example-keys]")) {
        if (link.dataset.exampleKeys.split(" ").includes(rule.key)) panel.append(link.cloneNode(true));
      }

      const calculated = rule.computed_facts ??= [];
      const allFacts = [...rule.fields, ...calculated];

      function definitions(isCalculated) {
        const items = isCalculated ? calculated : rule.fields;
        const kind = isCalculated ? "Calculation" : "Fact";
        const prefix = isCalculated ? "calc" : "fact";
        const section = el("fieldset", undefined, "rule-section rule-definitions");
        const title = isCalculated ? "Calculated facts (FEEL)" : "Facts to ask for";
        section.append(el("legend", title));
        const toolbar = el("div", undefined, "heading");
        const add = action(isCalculated ? "Add calculated fact" : "Add fact", () => {
          let n = 1;
          while (allFacts.some(f => f.key === prefix + "_" + n)) n++;
          const fact = {key: prefix + "_" + n, label: "", type: "number"};
          if (isCalculated) fact.expression = "";
          else fact.question = "";
          refresh(() => items.push(fact), key + "-" + prefix + "-" + items.length);
        });
        add.id = key + "-add-" + prefix;
        add.disabled = items.length >= (isCalculated ? 20 : 16);
        if (isCalculated) {
          const help = el("details", undefined, "feel-help");
          const guide = el("a", "Open the FEEL guide and examples (new tab)");
          guide.href = "/static/feel.html";
          guide.target = "_blank";
          guide.rel = "noopener";
          const example = el("p", "For example, use ");
          example.append(el("code", "weekly_pay * 52"), " to calculate annual pay from a question with the variable name ", el("code", "weekly_pay"), ".");
          help.append(el("summary", "What is FEEL?"),
            el("p", "FEEL stands for Friendly Enough Expression Language. Formulas use variable names from your questions and earlier calculations."),
            example, guide);
          toolbar.append(help);
        } else {
          toolbar.append(el("span", "Use the label as a column heading and the variable name in formulas.", "muted"));
        }
        toolbar.append(add);
        section.append(toolbar);
        if (!items.length) return section;
        const list = el("div", undefined, "definition-list");
        const head = el("div", undefined, "definition-line definition-head");
        const content = isCalculated ? "FEEL expression" : "Question to ask";
        const headings = ["Label", "Variable name", content, "Type"];
        head.setAttribute("aria-hidden", "true");
        for (const text of ["#", ...headings]) head.append(el("span", text));
        list.append(head);

        items.forEach((fact, j) => {
          const id = key + "-" + prefix + "-" + j;
          const name = kind + " " + (j + 1);
          const line = el("div", undefined, "definition-line");
          line.setAttribute("role", "group");
          line.setAttribute("aria-label", name);
          line.append(el("span", String(j + 1), "definition-index"));
          // A partially typed name may temporarily match another variable.
          const references = rule.rows.flatMap(row => row.conditions).filter(c => c.field === fact.key);
          const used = references.length > 0;
          function cell(index, input) {
            const wrapper = el("label", undefined, "definition-cell");
            wrapper.append(el("span", headings[index], "definition-caption"), input);
            input.setAttribute("aria-label", name + " " + headings[index]);
            line.append(wrapper);
            return input;
          }
          function textCell(index, prop, limit) {
            const input = cell(index, el("textarea"));
            input.rows = 1;
            input.maxLength = limit;
            input.value = fact[prop];
            input.parentElement.dataset.content = input.value;
            input.oninput = () => mutate(() => {
              fact[prop] = input.value;
              input.parentElement.dataset.content = input.value;
            });
            return input;
          }
          const label = textCell(0, "label", 80);
          label.id = id;
          const variable = cell(1, el("input"));
          variable.value = fact.key;
          variable.maxLength = 40;
          variable.autocapitalize = "none";
          variable.spellcheck = false;
          variable.pattern = "[a-z][a-z0-9_]{0,39}";
          variable.required = true;
          variable.title = "Start with a lowercase letter. Use lowercase letters, numbers and underscores.";
          variable.oninput = () => mutate(() => {
            for (const condition of references) condition.field = variable.value;
            fact.key = variable.value;
          });
          label.onchange = variable.onchange = () => {
            const testInput = inputs.get(fact);
            if (testInput) {
              const text = fact.label || fact.key;
              testInput.parentElement.firstChild.textContent = text + " ";
              testInput.setAttribute("aria-label", text);
            }
            const next = decisionTable(rule, i, key, allFacts);
            decisions.replaceWith(next);
            decisions = next;
          };
          const detail = textCell(2, isCalculated ? "expression" : "question", isCalculated ? 500 : 200);
          expandableEditor(detail);
          if (isCalculated) {
            detail.spellcheck = false;
            detail.parentElement.classList.add("definition-formula");
          }
          const type = cell(3, el("select"));
          for (const [value, text] of isCalculated ? calculationTypes : types) {
            option(type, value, text);
            if (used && !tableFact({type: value})) type.lastChild.disabled = true;
          }
          type.id = id + "-type";
          type.value = fact.type;
          type.onchange = () => {
            if (used) {
              type.value = fact.type;
              status.textContent = "Remove this variable’s conditions before changing its type.";
              type.setCustomValidity(status.textContent);
              type.reportValidity();
              type.setCustomValidity("");
              return;
            }
            refresh(() => { fact.type = type.value; }, type.id);
          };
          const menu = action("•••", () => {
            const dialog = tableDialog(name + " · " + (fact.label || fact.key));
            const actions = el("div", undefined, "actions");
            function move(offset) {
              const target = j + offset;
              dialog.close();
              refresh(() => {
                [items[target], items[j]] = [fact, items[target]];
              }, key + "-" + prefix + "-" + target);
            }
            if (j) actions.append(action("Move up", () => move(-1)));
            if (j + 1 < items.length) actions.append(action("Move down", () => move(1)));
            const remove = action("Remove " + kind.toLowerCase(), () => {
              dialog.close();
              refresh(() => items.splice(j, 1), add.id);
            }, "secondary danger");
            remove.disabled = used;
            if (used) dialog.append(el("p", "Remove this fact’s conditions from the decision table before deleting it."));
            if (calculated.length) dialog.append(el("p", "If you rename a variable, update any formulas and answers that use it. Each formula can use only earlier calculations."));
            actions.append(remove);
            dialog.append(actions);
            dialog.showModal();
          }, "quiet");
          menu.title = name + " actions";
          menu.setAttribute("aria-label", menu.title);
          menu.setAttribute("aria-haspopup", "dialog");
          line.append(menu);
          list.append(line);
        });
        section.append(list);
        return section;
      }

      panel.append(definitions(false), lookupTables(rule, key), definitions(true));
      let decisions = decisionTable(rule, i, key, allFacts);
      panel.append(decisions);

      const test = el("details", undefined, "rule-test");
      test.append(el("summary", "Test this rule"));
      const inputs = new Map();
      for (const f of rule.fields) {
        inputs.set(f, field(test, f.label || f.key, "", () => {}, f.type === "boolean"
          ? {choices: [["", "Not supplied"], ["false", "No"], ["true", "Yes"]]}
          : {type: f.type}));
      }
      const result = el("div");
      result.setAttribute("role", "status");
      let testVersion = 0;
      panel.addEventListener("input", () => {
        testVersion++;
        decisions.querySelector(".matched-row")?.classList.remove("matched-row");
        result.replaceChildren();
      });
      test.append(action("Run test", async () => {
        const values = Object.fromEntries([...inputs].filter(([, input]) => input.value !== "").map(([f, input]) =>
          [f.key, f.type === "number" ? input.valueAsNumber : f.type === "boolean" ? input.value === "true" : input.value]));
        result.textContent = "";
        decisions.querySelector(".matched-row")?.classList.remove("matched-row");
        const version = ++testVersion;
        const outcome = await api(path + "/test", "POST", {rule, facts: values});
        if (version !== testVersion) return;
        result.textContent = outcome.status === "missing"
          ? "Still needed: " + outcome.missing.join(", ")
          : outcome.status === "calculation_unavailable" ? outcome.issue
          : outcome.answer;
        if (outcome.row || outcome.status === "no_match") {
          const match = outcome.row ? "tbody tr:nth-child(" + outcome.row + ")" : "tfoot tr";
          decisions.querySelector(match)?.classList.add("matched-row");
          result.prepend(el("strong", outcome.row ? "Row " + outcome.row + " matched. " : "Otherwise. "));
        }
        if (outcome.calculated?.length) {
          const values = el("ul");
          outcome.calculated.forEach(({label, value}) => values.append(el("li", `${label}: ${value}`)));
          result.append(values);
        }
      }), result);
      panel.append(test);

      {
        const sharing = el("div", undefined, "actions rule-sharing");
        sharing.hidden = !canPublish;
        sharing.append(action("Share with my organization", async () => {
          if (!confirm("Share this rule with your organization? If you’re an administrator, this replaces any library rule with the same ID.")) return;
          const ruleKey = rule.key;
          if (dirty) await save();
          if (bot.id !== id) return;
          await api(path + "/library", "POST", {version: bot.version, key: ruleKey});
          if (bot.id !== id) return;
          if (!$("tab-rules").hidden) renderRules("Rule shared with your organization.");
        }, "quiet"));
        sharing.append(el("span", "Save to use this rule here. Share to let other builders copy it.", "muted"));
        panel.append(sharing);
      }
      panel.append(action("Remove rule " + (i + 1), () => refresh(() => rules.splice(i, 1), "add-rule"), "quiet"));
      root.append(panel);
    });
    const addRule = action("Add blank rule", () => {
      let n = 1;
      while (rules.some((r) => r.key === "rule_" + n)) n++;
      refresh(() => rules.push({key: "rule_" + n, title: "", description: "", fields: [], rows: [], fallback: ""}), "rule-" + rules.length);
    });
    addRule.id = "add-rule";
    addRule.disabled = rules.length >= 8;
    const generate = action("Draft rule with AI", () => draftRule(null, null, null, "draft-rule"), "primary");
    generate.id = "draft-rule";
    generate.disabled = rules.length >= 8 || !me.models.length;
    const actions = el("div", undefined, "actions");
    const examples = action("Start with an example", chooseExample);
    examples.disabled = rules.length >= 8;
    actions.append(generate, examples, addRule);
    root.prepend(actions);
  }

  async function loadLibrary() {
    const response = await api(path + "/library");
    if (generation !== ruleRenderGeneration || bot?.id !== id || $("tab-rules").hidden) return;
    canPublish = response.can_publish;
    library.replaceChildren();
    if (!response.rules.length) library.append(el("p", "No shared rules yet."));
    if (!canPublish) library.append(el("p", "Only administrators and approved authors can share rules with the organization."));
    for (const rule of response.rules) {
      const item = el("section");
      item.append(el("h3", rule.title), el("p", rule.description));
      const facts = el("ul");
      rule.fields.forEach((f) => facts.append(el("li", f.label || f.key)));
      if (facts.children.length) item.append(facts);
      item.append(action("Add a copy to this AskLIT", () => {
        if (rules.length >= 8) throw new Error("Use up to eight rules per AskLit.");
        if (rules.some((r) => r.key === rule.key)) throw new Error("This AskLIT already has a rule with that ID.");
        refresh(() => rules.push(structuredClone(rule)), "rule-" + rules.length);
        status.textContent = "Copy added. Save to keep it.";
      }));
      library.append(item);
    }
    // Keep focused inputs and in-progress test answers intact.
    root.querySelectorAll(".rule-sharing").forEach(item => item.hidden = !canPublish);
  }

  draw();
  void loadLibrary().catch((error) => {
    if (generation === ruleRenderGeneration && bot?.id === id && !$("tab-rules").hidden) status.textContent = error.message;
  });
}
