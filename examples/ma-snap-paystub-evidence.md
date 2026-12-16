# Suggest gross pay from a pay stub (SNAP test)

In Studio, select the Massachusetts SNAP built-in check and separately enable
**Offer one-time pay stub suggestions in the SNAP check**. The participant
chooses question cards and can expand the option on the income question.
A text-based PDF (1 MB, two pages) can supply a labeled current gross pay
amount, and a frequency when explicitly labeled. The exact matching line
and page are shown before the participant adds the amount. They can edit that
amount, enter a missing pay frequency, add other sources, or skip the option.
The spreadsheet of resource listings and these participant files are unrelated.

The reader deliberately does not interpret PDF screenshots, untitled table
columns, YTD/net pay, or competing values, and does not decide which income
counts. If PDF conversion is unavailable, paste only the current gross pay
and optionally the pay frequency, on separate lines. Fictional example:

```text
Current Gross Pay: $200.00
Pay frequency: Weekly
```

One-time PDF conversion uses the existing Linux document process with
Landlock and seccomp. The file stays out of conversations, application
storage, and model requests. Text pasted into the fallback is checked against
the narrow expected labels, not interpreted by a model. The processor
returns only matching evidence, not the rest of the document. Normal
preview and published access checks, snapshot checks, file limits, and rate
limits apply independently of the chat attachment setting.
