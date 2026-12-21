# Hosted tools review

The review covered the changes based on AskLit `17b3584`, including the guided forms, chat routing, manual entry, result sharing and print controls. Claude reviewed the full change set. Gemini Neon reviewed the calculator module through agy after broader runs timed out. The examples below describe behavior before the fixes and the corresponding regression checks.

| Finding | Change and verification |
| --- | --- |
| Manual input ending in a question mark could be sent to the AI field explanation handler. | Manual fields take text literally. An explicit help button sends a generic field question. Chromium checks covered a document, a CourtListener search and a CFO goal. |
| “20 percent of 80” could run as either 16 or 25% with valid quoted spans. | Arithmetic and fee inputs proposed by the model now require review. An API test covers both model selections. |
| A New Bedford Superior Court search showed only Taunton. | The MA adapter displays the locations returned for a match. Tests cover Taunton, Fall River, New Bedford and a Vermont ZIP spanning two counties. |
| Subtracting a day and rolling forward could return the date of the event. | Addition offers rolling forward, subtraction offers rolling back, and elapsed counts omit both options. The answer separates the calendar date from the adjustment. Chromium checks confirmed that changing directions clears the previous choice. Each year used for holiday lookup must be supported. |
| The form finder ranked access to a sealed record above a petition to seal, and matched “file for divorce” against unrelated filings. | Goal terms and more specific title matches now guide ranking. Tests cover opposing goals, generic words and an unavailable topic catalog. The state catalog is the fallback. |
| Credits exceeding losses appeared as negative damages. | The result shows the difference as excess credits. It warns about timing when applying credits after interest or a multiplier. Tests cover excess credits and partial payments. |
| A missing form cost one model-call reservation, and a model outage could hide the preparation text. | The form details action loads the listing without a model call. AI questions resolve the listing and recheck access before reserving a call. Tests check the counter, an invalid selection and revoked access. |
| The checklist model could not see a date from a guided tool. | The original separation remains intentional. Participants can select, edit and add a result to a message before sending it. Tests check that the original inputs stay out of the message. |
| A blank line could reset numbered Markdown steps. A nonblocking print dialog could outlive the temporary document. | List items retain explicit numbers. The print document stays mounted through the browser’s afterprint event. Checked with Chromium print styles and a simulated delayed event. |
| A synthetic page with the right section number and wrong title could be displayed. | Section extraction now checks additional source-specific identifiers. Tests cover title mismatches and Vermont suffix formatting. Live spot checks included MA chapter 239 section 8A, Vermont title 9 section 4456a, title 9A section 1-101 and US title 42 section 1983. |

## Limits

The search ranking uses English keywords. New catalog wording can change the results. Public-holiday data does not cover special court closures. The statute checks verify page identity, and users still need to check the complete law and its effective date. CourtListener API responses were simulated. The review did not exercise a paid production credential or native print dialogs on every platform.

## Repeating the automated checks

Run `python -m pytest -q tests/hosted` in an environment with the hosted dependencies and `node --test tests/hosted/*.test.cjs` for the browser scripts. The focused tests are in `tests/hosted/test_basic_tools.py` and `tests/hosted/rule-check.test.cjs`.
