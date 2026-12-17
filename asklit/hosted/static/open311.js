// Turn a GeoReport v2 GET services response into an editable directory.
// No network requests or service submissions. CSV cells are untrusted.
window.AskLitOpen311 = function open311Csv(raw, town, website, headers) {
  let services;
  try {
    services = JSON.parse(raw);
  } catch {
    throw new Error("Choose a valid JSON service list.");
  }
  if (!Array.isArray(services) || !services.length || services.length > 5000)
    throw new Error("Choose an Open311 list of 1 to 5,000 services.");
  town = town.trim();
  website = website.trim();
  if (!town || !URL.canParse(website) || new URL(website).protocol !== "https:")
    throw new Error("Enter the town and its public HTTPS service website.");
  function cell(value) {
    const text = value.normalize("NFKC").replace(/\s+/gu, " ").trim();
    if (/^[=+@-]|[\p{C}]/u.test(text)) throw new Error("Use plain text in all spreadsheet cells.");
    return '"' + text.replaceAll('"', '""') + '"';
  }
  const lines = [[...headers, "service_code"].join(",")];
  for (const [index, service] of services.entries()) {
    const name = service?.service_name;
    const code = service?.service_code;
    if (typeof name !== "string" || !name.trim() || name.length > 120 ||
        !(typeof code === "string" || Number.isSafeInteger(code)) ||
        !String(code).trim() || String(code).length > 100)
      throw new Error(`Service ${index + 1} needs a service_name and service_code.`);
    const description = typeof service.description === "string" ? service.description.slice(0, 250) : "";
    lines.push([town, name, name, website, "", description, "", String(code)].map(cell).join(","));
  }
  const csv = lines.join("\n") + "\n";
  if (new Blob([csv]).size > 2 * 1024 * 1024) throw new Error("Choose fewer services to keep the CSV within 2 MB.");
  return csv;
};
