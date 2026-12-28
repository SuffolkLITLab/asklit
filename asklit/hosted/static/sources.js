/* Shared source references for Studio and public chat. */
"use strict";
const AskLitSources = {
  label(source) {
    return `${source.title || source.filename}, page ${source.page}`;
  },
  resourceUrl(value) {
    try {
      const url = new URL(value);
      return ["http:", "https:"].includes(url.protocol) ? url.href : "";
    } catch { return ""; }
  },
  // Participant directions support plain text and Markdown links only.
  // Never insert author-controlled HTML or interpret other Markdown as markup.
  renderInstructions(container, value, doc = document) {
    const text = String(value || "");
    const pattern = /\[((?:\\.|[^\]\\\n]){1,1000})\]\((?:<([^>\n]+)>|([^()\s]+))\)/g;
    let cursor = 0;
    const nodes = [];
    for (const match of text.matchAll(pattern)) {
      const url = this.resourceUrl(match[2] ?? match[3]);
      if (!url) continue;
      nodes.push(doc.createTextNode(text.slice(cursor, match.index)));
      const link = doc.createElement("a");
      link.href = url;
      link.textContent = match[1].replace(/\\([\\[\]])/g, "$1");
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      nodes.push(link);
      cursor = match.index + match[0].length;
    }
    nodes.push(doc.createTextNode(text.slice(cursor)));
    container.replaceChildren(...nodes);
  },
  details(source, doc = document) {
    const details = doc.createElement("details");
    const summary = doc.createElement("summary");
    summary.textContent = this.label(source);
    const excerpt = doc.createElement("p");
    excerpt.textContent = source.content;
    details.append(summary, excerpt);
    const url = this.resourceUrl(source.url);
    if (url) {
      const link = doc.createElement("a");
      link.href = url;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      link.textContent = "Visit original resource";
      link.setAttribute("aria-label", `Visit original resource: ${source.title || source.filename} (opens in a new tab)`);
      details.append(link);
    }
    return details;
  },
};
if (typeof module !== "undefined") module.exports = AskLitSources;
