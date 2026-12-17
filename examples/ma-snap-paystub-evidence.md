# Suggest gross pay from a pay stub (SNAP test)

In **Tools → Benefits**, select the Massachusetts SNAP estimator and enable
**Suggest income from a pay stub**. The participant
chooses question cards and can expand the option on the income question.
A text-based PDF (1 MB, two pages) can supply a labeled current gross pay
amount, and a frequency when explicitly labeled. The exact matching line
and page are shown before the participant adds the amount. They can edit that
amount, enter a missing pay frequency, add other sources, or skip the option.

The reader looks for a single, clearly labeled current gross amount in
extractable text. For screenshots, unlabeled columns, year-to-date or net
figures, or conflicting amounts, enter the current gross pay manually.
Confirm which income counts before continuing. If PDF conversion is unavailable, paste only the current gross pay
and optionally the pay frequency, on separate lines. Fictional example:

```text
Current Gross Pay: $200.00
Pay frequency: Weekly
```

One-time PDF conversion uses the existing Linux document process with
Landlock and seccomp. The file stays out of conversations, application
storage, and model requests. The processor matches pasted text against the expected
labels and returns only the matching lines. Normal
preview and published access checks, snapshot checks, file limits, and rate
limits apply independently of the chat attachment setting.
