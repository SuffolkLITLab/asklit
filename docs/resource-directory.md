# Build a resource directory for AskLIT

Start with the [sample spreadsheet (CSV)](../examples/ma-public-resource-directory.csv). Open it in Excel or Google Sheets, replace the example rows, and export the sheet as a UTF-8 CSV. AskLIT does not read an Excel workbook or a live Google Sheets link.

## 1. Fill in the spreadsheet

Use these column names in this order. Keep all seven headers, even when optional cells are blank.

```csv
town,intent,title,url,phone,description,updated
Cambridge,legal_aid,Massachusetts Legal Resource Finder,https://masslrf.org/,,Find civil legal help.,
```

| Column | What to enter |
| --- | --- |
| `town` | The city or town the resource serves, not necessarily the town where its office is. If a sheet includes same-name towns in different states, use the state in the sheet and in the search, for example `Cambridge, MA`. |
| `intent` | `legal_aid` for legal help or referrals; `court_help` for court information or services. |
| `title` | The name you want people to see. |
| `url` | A public HTTPS link, ideally the provider’s page for that service. |
| `phone`, `description`, `updated` | Optional public phone number, a short plain-language description, and the date you last checked the listing (`YYYY-MM-DD`). |

Use one row per resource, town, and kind of help. If a provider serves two towns, use two rows with the same title and link. Use only public information; leave out client details, private contacts, and internal notes. A CSV can contain up to 5,000 rows or 2 MB, with at most eight listings per town and kind of help.

## 2. Upload it and turn on the lookup

1. **Platform operator** — Go to **Admin → Organizations → Manage organization → Tool approvals** and approve **Find local legal resources**. In **Tools → Calculations and lookups**, expand the CSV instructions on the tool and upload the file. You can also use **Public resource directory** under **Manage organization**.
2. **AskLIT author:** In the builder, open **Tools → Calculations and lookups**, select **Find local legal resources**, and save. If it is missing, ask the operator to check both the upload and the approval.
3. **Try it before publishing:** In Preview, ask “Where can I find legal aid in Cambridge?” using a town in your directory. Check the linked results. You can also select **Tools and rules → Find local legal resources** to test manually. Try a town you included with the right kind of help, then try a town you left out. Click a result to verify the link. Publish when ready.

AskLit stores the validated rows in the organization’s database, separate from the knowledge base. The original spreadsheet stays with you. A platform operator can download the current listings as a CSV beside the tool, edit the file, and upload it again. An upload replaces the whole directory for that organization rather than adding rows. Published AskLITs using the directory pick up later uploads without republishing. If an upload is rejected, fix the reported row and retry; the old directory stays in place.

## Counties, states, ZIP codes, and mixed service areas

**The current CSV matches town names only.** A county or state in the `town` column will not match the towns inside it. A ZIP lookup does not feed into this directory. Until mixed service areas are implemented, list only the towns you have confirmed. Do not use the result to decide eligibility or where to file.

**Proposed format, not accepted by the current importer:** Keep the provider’s contact details on one resource row with a stable ID. On a separate coverage sheet, give that ID one row for each area served. A provider serving five counties and three additional towns would have **one resource row and eight coverage rows**; a person who matches both a county and a town would still see it once. For ambiguous ZIPs, ask which town only when the answer changes the results.
