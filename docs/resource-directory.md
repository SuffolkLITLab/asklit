# Build a resource directory for AskLIT

Start with the [sample spreadsheet (CSV)](../examples/ma-public-resource-directory.csv). Open it in Excel or Google Sheets, replace the example rows, and export the sheet as a UTF-8 CSV.

## 1. Fill in the spreadsheet

Use these column names in this order. Keep all seven headers, even when optional cells are blank. For local service identifiers, append an eighth column named `service_code`.

```csv
town,intent,title,url,phone,description,updated
Cambridge,legal_aid,Massachusetts Legal Resource Finder,https://masslrf.org/,,Find civil legal help.,
Sampletown,Food assistance,Community pantry,https://example.org/food,,Check opening hours.,
Sampletown,Pothole repair,Public works,https://example.org/roads,,Report road damage.,
```

| Column | What to enter |
| --- | --- |
| `town` | The city or town the resource serves. If a sheet includes same-name towns in different states, use the state in the sheet and in the search, for example `Cambridge, MA`. |
| `intent` | Use your own category, such as Food assistance, Housing, Child care, Trash collection or Pothole repair. AskLit groups spelling variants that differ by capitalization, spaces or underscores. Existing `legal_aid` and `court_help` entries remain valid. |
| `title` | The name you want people to see. |
| `url` | A public HTTPS link, ideally the provider’s page for that service. |
| `phone`, `description`, `updated` | Optional public phone number, a short plain-language description, and the date you last checked the listing (`YYYY-MM-DD`). |

Use one row per resource, town, and kind of help. If a provider serves two towns, use two rows with the same title and link. Use only public information; leave out client details, private contacts, and internal notes. A CSV can contain up to 5,000 rows or 2 MB, with at most eight listings per town and kind of help.

## Starting with a city’s Open311 service list

[Open311 GeoReport v2](https://github.com/open311/open311.github.io/blob/master/GeoReport/v2/index.md)
lets cities assign their own service names and codes. Studio can convert a
saved JSON response from the city's **GET services** endpoint. For other
community resources, choose local categories that reflect the services your
organization offers. [Open Referral’s classification guidance](https://docs.openreferral.org/en/latest/hsds/field_guidance.html)
describes how service directories can use different taxonomies.

1. Open **Tools → Find local resources → How to use this tool and manage its CSV** as a platform operator.
2. Under **Start with an Open311 service list**, enter the town, the public 311 website and the JSON file. Click **Download CSV for review**. The conversion runs in the browser.
3. The converter uses `service_name` as the initial category and title and keeps `service_code` as a local ID. Import the code column as text in your spreadsheet to preserve leading zeros. The first 250 characters of the description are included.
4. Review the labels and links. You can group many titles under one category, replace the city website with service-specific links and combine towns in the same sheet. Keep existing listings you want to retain. Upload the complete CSV when ready.

The lookup connects people to the public links in the CSV. Visitors use the city website to submit service requests.

## 2. Upload it and turn on the lookup

1. **Platform operator** — Go to **Admin → Organizations → Manage organization → Tool approvals** and approve **Find local resources**. In **Tools → Calculations and lookups**, expand the CSV instructions on the tool and upload the file. You can also use **Public resource directory** under **Manage organization**.
2. **AskLIT author:** In the builder, open **Tools → Calculations and lookups**, select **Find local resources**, and save. If it is missing, ask the operator to check both the upload and the approval.
3. **Try it before publishing:** In Preview, ask “Where can I find legal aid in Cambridge?” using a town in your directory. Check the linked results. You can also select **Tools and rules → Find local resources** to test manually. Try a town you included with the right kind of help, then try a town you left out. Click a result to verify the link. Publish when ready.

AskLit stores the validated rows in the organization’s database, separate from the knowledge base. The original spreadsheet stays with you. A platform operator can download the current listings as a CSV beside the tool, edit the file, and upload it again. An upload replaces the whole directory for that organization. Published AskLITs using the directory pick up later uploads without republishing. If an upload is rejected, fix the reported row and retry; the old directory stays in place.

## Counties, states, ZIP codes, and mixed service areas

**The current CSV matches town names.** For a county, state or ZIP code service area, enter one row for each town you have confirmed. Follow the listing’s link for current service and filing information.

**Proposed future format** Keep the provider’s contact details on one resource row with a stable ID. On a separate coverage sheet, give that ID one row for each area served. A provider serving five counties and three additional towns would have **one resource row and eight coverage rows**; a person who matches both a county and a town would still see it once. For ambiguous ZIPs, ask which town only when the answer changes the results.
