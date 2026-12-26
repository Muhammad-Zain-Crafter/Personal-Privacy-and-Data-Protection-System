# Testing (phase 7)

Run all tests with `.venv\Scripts\python.exe -m pytest`. Only fake personal data is used.

Tested on 25 December 2026 with Windows 11 and Python 3.14: **307 tests, all passed.**

## Testing plan from the requirements (section 11)

These run in the real window, in `tests/test_requirements.py`.

| # | Test | Expected result | Result |
|---|---|---|---|
| 1 | File containing a sample CNIC and email | Both are detected | Passed |
| 2 | Redacted PDF searched for the original value | Value is not found | Passed |
| 3 | Photo with GPS metadata cleaned | No GPS data remains | Passed |
| 4 | Encrypt, then decrypt with the correct password | Output matches the original | Passed |
| 5 | Decrypt with a wrong password | Access is refused with a message | Passed |
| 6 | Encrypted file altered | Tampering is reported | Passed |

## Other requirements (section 6)

| Requirement | How it was checked | Result |
|---|---|---|
| Nothing is sent over the internet | The main functions ran while every network call made by Python was watched | None made |
| Passwords and keys are never saved | Every file written was searched for the password, and an encrypted file for its keys | Not found |
| Originals are never overwritten | Seven files compared before and after all actions | Unchanged |
| Damaged files give clear messages | Thousands of randomly damaged files | Clear message or normal result each time |
| 20 pages in under 10 seconds | A simple 20-page PDF, and 20 pages with 1,800 findings | 0.6 s, and under 10 s |

## Bugs found and fixed

| Bug | Fix |
|---|---|
| Some damaged PDF and DOCX files caused an internal error instead of a clear message | Every reading error now gives a clear message |
| Passwords in a table column under the heading "Password" were missed | Table headings are now read in TXT, DOCX and PDF files |
| Labels such as `pw:`, `PIN 4821`, `Wifi key:` and `Password :-` were missed | Added to the rules |
| A value split over two lines was missed, which is common in PDF files | The rules now continue on the next line |
| Invisible characters inside a value hid it | They are ignored during the search and removed with the value |
| `4111.1111.1111.1111` and `0300 / 1234567` were missed | Added to the rules |
| Lists of years and decimal numbers could be reported as cards | Stricter card check |
| A file with a very long name could not be saved | The middle of the name is shortened |

## Known limits

- Pattern matching can miss data or flag harmless text, so the user should review the results.
  Long tables of plain numbers cause the most false alarms.
- Text inside pictures and scanned pages is not read. The application shows a warning.
- A password without a label, or in an unusual table layout, is not found.
- Not tested: Linux, Python 3.10 to 3.13, and opening the results in Microsoft Word.
