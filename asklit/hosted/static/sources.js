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
