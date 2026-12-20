# Finding community and municipal services

Studio offers three tools. A platform operator can approve each separately in **Admin → Organizations → Manage organization → Tool approvals**. Authors select the approved tools in **Tools → Calculations and lookups**, save and try a question in Preview.

| Tool | Example question | What it does |
| --- | --- | --- |
| Find community help through 211 | “Where can I get help paying rent in Hartford, CT?” | Shows individual Connecticut listings for supported needs and links to local directories and topic guides. |
| Find municipal services through 311 | “How do I report a pothole in Cambridge, MA?” | Checks public service categories where available and links to reporting options. Visitors submit requests on the provider’s site. |
| Find local resources | “Where is legal aid in Cambridge?” | Searches the organization’s own listings, uploaded as CSV or Open311 JSON. |

## Coverage and data sources

The 211 and 311 tools work independently of uploaded listings. Enable both **Find local resources** and **Find community help through 211** to include matching organization listings alongside community referrals. The combined answer puts specific resources first and removes duplicate links. For example, a rent question in Boston can show an organization listing, the city’s Office of Housing Stability, Massachusetts RAFT and the 211 directory.

A city name alone can identify the state when it has one match across the four supported states. If the name occurs in several states, include a state or ZIP code. The tools support Massachusetts, Connecticut, New Jersey and Pennsylvania. Enter a state name, abbreviation or ZIP code. The 311 tool also asks for a municipality. For places with the same name, include the type and county, for example “Lancaster city, Lancaster County”.

**211** links to [Massachusetts](https://helpsteps.com/), [Connecticut](https://www.211ct.org/search), [New Jersey](https://search.nj211.org/) and [Pennsylvania](https://search.pa211.org/). Other areas use the [national locator](https://211.org/about-us/your-local-211). Each directory manages its own program listings.

For Connecticut, give a city and state or ZIP code. Studio searches the public Connecticut 211 website for supported topics such as rent payment assistance and food pantries. It sends a standard topic plus a ZIP or municipality and its Census coordinates. The form receives only these search fields and pagination. Studio shows up to four possible matches with direct links, brief eligibility and application details and phone numbers when available. The directory can include regional and national programs. Check current service areas and availability with the provider. If the public form changes or times out, follow the prefilled search link. Other states use directory links selected locally.

**311** uses [Boston Open311](https://311.boston.gov/open311/docs) and [SeeClickFix Open311](https://seeclickfix.com/open311/v2/docs). For SeeClickFix, Studio sends a representative point for the municipality from the Census Bureau. The issue, ZIP code and chat text stay out of the catalog request. Studio compares the issue to public category names locally. Coverage varies within cities and across providers. Check the exact location on the reporting site. When the catalog is unavailable or empty, Studio offers a known municipal portal or a government directory.

### Updating coverage

The offline municipality index comes from the [2025 Census Gazetteer](https://www.census.gov/geographies/reference-files/time-series/geo/gazetteer-files.2025.html). The ZIP index uses [2020 Census ZIP Code Tabulation Area relationships](https://www.census.gov/geographies/reference-files/time-series/geo/relationship-files.2020.html) with land in a single state. These areas approximate postal ZIP codes. For a missing or cross-state ZIP, use the state name. To refresh both files, run `python -m scripts.build_service_places` and review the generated changes. To add a state, check the Census geography used for its municipalities, update the generator and add reviewed provider links in `asklit/hosted/service_finders.py`.

## Build an organization directory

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
lets cities assign their own service names and codes. Studio can import a
saved JSON response from the city's **GET services** endpoint. For other
community resources, choose local categories that reflect the services your
organization offers. [Open Referral’s classification guidance](https://docs.openreferral.org/en/latest/hsds/field_guidance.html)
describes how service directories can use different taxonomies.

1. As a platform operator, open **Tools → Find local resources → How to use this tool and manage the directory**.
2. Under **Import an Open311 service list**, enter the town and public 311 website. Choose the city's UTF-8 `services.json` file (up to 2 MB and 5,000 services).
3. Choose **Import JSON** to replace the organization's directory. Each service name becomes a category and title. Visitors see a short description (up to 250 characters) and the city link you supplied. They can submit requests on that website.
4. Use **Download Open311 JSON** to retrieve the full service records, including codes, groups, keywords, long descriptions and custom fields. The town and website are separate settings for the import.

To combine towns or edit listings in a spreadsheet, choose **Download CSV for review** before importing or **Download current CSV** afterward. The spreadsheet contains only the listing fields and service code. Import the code column as text to preserve leading zeros. Save a copy of the JSON before replacing the directory with a CSV.

## 2. Upload it and turn on the lookup

1. **Platform operator** — Go to **Admin → Organizations → Manage organization → Tool approvals** and approve **Find local resources**. In **Tools → Calculations and lookups**, expand the directory instructions on the tool and upload the file. You can also use **Public resource directory** under **Manage organization**.
2. **AskLIT author:** In the builder, open **Tools → Calculations and lookups**, select **Find local resources**, and save. If it is missing, ask the operator to check both the upload and the approval.
3. **Try it before publishing:** In Preview, ask “Where can I find legal aid in Cambridge?” using a town in your directory. Check the linked results. You can also select **Tools and rules → Find local resources** to test manually. Try a town you included with the right kind of help, then try a town you left out. Click a result to verify the link. Publish when ready.

AskLit stores the validated rows in the organization’s database, separate from the knowledge base. The original spreadsheet stays with you. A platform operator can download the current listings as a CSV beside the tool, edit the file, and upload it again. An upload replaces the whole directory for that organization. Published AskLITs using the directory pick up later uploads without republishing. If an upload is rejected, fix the reported row and retry; the old directory stays in place.

## Counties, states, ZIP codes, and mixed service areas

**The current CSV matches town names.** For a county, state or ZIP code service area, enter one row for each town you have confirmed. Follow the listing’s link for current service and filing information.

**Proposed future format** Keep the provider’s contact details on one resource row with a stable ID. On a separate coverage sheet, give that ID one row for each area served. A provider serving five counties and three additional towns would have **one resource row and eight coverage rows**; a person who matches both a county and a town would still see it once. For ambiguous ZIPs, ask which town only when the answer changes the results.
