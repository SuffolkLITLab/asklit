/* Repeatable income and optional one-time evidence for the SNAP estimator. */
window.AskLitFieldEditors ??= new Map();
window.AskLitFieldEditors.set("income_sources", (form, original, selection, send, {node, button, selectControl}) => {
  const readStub = selection.paystub ? send : null;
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
});
