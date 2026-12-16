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
  const types = [["number", "Number"], ["text", "Text"], ["boolean", "Yes / No"]];
  const ops = [
    ["equals", "is"], ["not_equals", "is not"],
    ["greater_than", "is greater than"], ["greater_than_or_equal", "is at least"],
    ["less_than", "is less than"], ["less_than_or_equal", "is at most"],
  ];

  function field(parent, label, value, set, { choices, type } = {}) {
    const wrapper = el("label", label + " ");
    const input = el(choices ? "select" : "input");
    if (choices) choices.forEach(([key, text]) => option(input, key, text));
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

  function mutate(change) {
    change();
    markDirty();
  }

  function refresh(change, focusId) {
    mutate(change);
    draw();
    document.getElementById(focusId)?.focus();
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
      field(panel, "When to use this rule", rule.description, (v) => mutate(() => rule.description = v));

      const facts = el("fieldset", undefined, "rule-section");
      facts.append(el("legend", "Facts to ask for"));
      rule.fields.forEach((fact, j) => {
        const group = el("fieldset", undefined, "rule-fact");
        group.append(el("legend", "Fact " + (j + 1)));
        field(group, "Label", fact.label, (v) => mutate(() => fact.label = v)).id = key + "-fact-" + j;
        field(group, "Fact ID", fact.key, (v) => mutate(() => {
          for (const row of rule.rows) for (const c of row.conditions) if (c.field === fact.key) c.field = v;
          const old = fact.key;
          fact.key = v;
          group.parentElement.parentElement.querySelectorAll("[data-rule-fact] option").forEach((entry) => {
            if (entry.value === old) entry.value = v;
          });
        }));
        field(group, "Question if missing", fact.question, (v) => mutate(() => fact.question = v));
        field(group, "Type", fact.type, (v) => refresh(() => {
          fact.type = v;
          for (const row of rule.rows) for (const c of row.conditions) if (c.field === fact.key) {
            c.op = "equals";
            c.value = v === "number" ? 0 : v === "boolean" ? false : "";
          }
        }, key + "-fact-" + j), {choices: types});
        group.append(action("Remove fact " + (j + 1), () => {
          if (rule.rows.some((r) => r.conditions.some((c) => c.field === fact.key))) {
            throw new Error("Remove this fact from the decision table first.");
          }
          refresh(() => rule.fields.splice(j, 1), key + "-add-fact");
        }, "quiet"));
        facts.append(group);
      });
      const addFact = action("Add fact", () => {
        let n = 1;
        while (rule.fields.some((f) => f.key === "fact_" + n)) n++;
        refresh(() => rule.fields.push({key: "fact_" + n, label: "", question: "", type: "number"}), key + "-fact-" + rule.fields.length);
      });
      addFact.id = key + "-add-fact";
      facts.append(addFact);
      panel.append(facts);

      const table = el("fieldset", undefined, "rule-section");
      table.append(el("legend", "Decision table"), el("p", "The first row where all conditions match supplies the answer."));
      rule.rows.forEach((row, j) => {
        const group = el("fieldset", undefined, "rule-row");
        const rowId = key + "-row-" + j;
        group.append(el("legend", "Row " + (j + 1)));
        field(group, "Answer", row.answer, (v) => mutate(() => row.answer = v)).id = rowId;
        row.conditions.forEach((condition, k) => {
          const conditionId = rowId + "-condition-" + k;
          const controls = el("fieldset", undefined, "rule-condition");
          controls.append(el("legend", "Condition " + (k + 1)));
          const type = rule.fields.find((f) => f.key === condition.field)?.type ?? "text";
          const changeType = () => {
            const t = rule.fields.find((f) => f.key === condition.field)?.type;
            condition.value = t === "number" ? 0 : t === "boolean" ? false : "";
            condition.op = "equals";
          };
          const factSelect = field(controls, "Fact", condition.field, (v) => refresh(() => {
            condition.field = v;
            changeType();
          }, conditionId), {choices: rule.fields.map((f) => [f.key, f.label || f.key])});
          factSelect.id = conditionId;
          factSelect.dataset.ruleFact = "";
          field(controls, "Comparison", condition.op, (v) => mutate(() => condition.op = v), {choices: type === "number" ? ops : ops.slice(0, 2)});
          field(controls, "Value", condition.value, (v) => mutate(() => {
            condition.value = type === "number" ? (v === "" ? null : Number(v)) : type === "boolean" ? v === "true" : v;
          }), type === "boolean" ? {choices: [["false", "No"], ["true", "Yes"]]} : {type});
          controls.append(action("Remove condition " + (k + 1), () => refresh(() => row.conditions.splice(k, 1), rowId + "-add"), "quiet"));
          group.append(controls);
        });
        const add = action("Add condition", () => {
          const f = rule.fields[0];
          if (!f) throw new Error("Add a fact first.");
          refresh(() => row.conditions.push({field: f.key, op: "equals", value: f.type === "number" ? 0 : f.type === "boolean" ? false : ""}), rowId + "-condition-" + row.conditions.length);
        });
        add.id = rowId + "-add";
        group.append(add);
        if (j > 0) group.append(action("Move row " + (j + 1) + " up", () => refresh(() => {
          [rule.rows[j - 1], rule.rows[j]] = [rule.rows[j], rule.rows[j - 1]];
        }, key + "-row-" + (j - 1)), "quiet"));
        group.append(action("Remove row " + (j + 1), () => refresh(() => rule.rows.splice(j, 1), key + "-add-row"), "quiet"));
        table.append(group);
      });
      const addRow = action("Add row", () => refresh(() => rule.rows.push({conditions: [], answer: ""}), key + "-row-" + rule.rows.length));
      addRow.id = key + "-add-row";
      table.append(addRow);
      field(table, "Answer when no row matches", rule.fallback, (v) => mutate(() => rule.fallback = v));
      panel.append(table);

      const test = el("details", undefined, "rule-test");
      test.append(el("summary", "Test this rule"));
      const inputs = new Map();
      for (const f of rule.fields) {
        inputs.set(f, field(test, f.label || f.key, "", () => {}, f.type === "boolean"
          ? {choices: [["", "Not supplied"], ["false", "No"], ["true", "Yes"]]}
          : {type: f.type}));
      }
      const result = el("p");
      result.setAttribute("role", "status");
      test.append(action("Run test", async () => {
        const values = Object.fromEntries([...inputs].filter(([, input]) => input.value !== "").map(([f, input]) =>
          [f.key, f.type === "number" ? input.valueAsNumber : f.type === "boolean" ? input.value === "true" : input.value]));
        result.textContent = "";
        const outcome = await api(path + "/test", "POST", {rule, facts: values});
        result.textContent = outcome.status === "missing"
          ? "Still needed: " + outcome.missing.join(", ")
          : outcome.status === "no_match" ? "No row matched. " + (outcome.answer ?? "") : outcome.answer;
      }), result);
      panel.append(test);

      if (canPublish) panel.append(action("Publish to organization", async () => {
        if (!confirm("Share this rule with other AskLIT builders in this organization?")) return;
        const ruleKey = rule.key;
        if (dirty) await save();
        if (bot.id !== id) return;
        await api(path + "/library", "POST", {version: bot.version, key: ruleKey});
        if (bot.id !== id) return;
        if (!$("tab-rules").hidden) renderRules("Rule published to the organization library.");
      }));
      panel.append(action("Remove rule " + (i + 1), () => refresh(() => rules.splice(i, 1), "add-rule"), "quiet"));
      root.append(panel);
    });
    const addRule = action("Add rule", () => {
      let n = 1;
      while (rules.some((r) => r.key === "rule_" + n)) n++;
      refresh(() => rules.push({key: "rule_" + n, title: "", description: "", fields: [], rows: [], fallback: ""}), "rule-" + rules.length);
    });
    addRule.id = "add-rule";
    root.append(addRule);
  }

  async function loadLibrary() {
    const response = await api(path + "/library");
    if (generation !== ruleRenderGeneration || bot?.id !== id || $("tab-rules").hidden) return;
    canPublish = response.can_publish;
    library.replaceChildren(el("h3", "Organization rule library"));
    if (!response.rules.length) library.append(el("p", "No shared rules yet."));
    if (!canPublish) library.append(el("p", "Publishing is only available to administrators outside the default workspace."));
    for (const rule of response.rules) {
      const item = el("details");
      item.append(el("summary", rule.title), el("p", rule.description));
      const facts = el("ul");
      rule.fields.forEach((f) => facts.append(el("li", f.label || f.key)));
      if (facts.children.length) item.append(facts);
      item.append(action("Add a copy to this AskLIT", () => {
        if (rules.some((r) => r.key === rule.key)) throw new Error("This AskLIT already has a rule with that ID.");
        refresh(() => rules.push(structuredClone(rule)), "rule-" + rules.length);
        status.textContent = "Copy added. Save to keep it.";
      }));
      library.append(item);
    }
    draw();
  }

  draw();
  void loadLibrary().catch((error) => {
    if (generation === ruleRenderGeneration && bot?.id === id && !$("tab-rules").hidden) status.textContent = error.message;
  });
}
