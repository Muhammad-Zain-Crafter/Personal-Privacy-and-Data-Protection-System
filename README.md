# Personal Privacy and Data Protection System

![Python](https://img.shields.io/badge/Python-3.10%2B-d63c12)
![Platform](https://img.shields.io/badge/Tested%20on-Windows%2011-18212a)
![Works offline](https://img.shields.io/badge/Works-offline-2e7d5b)

**Find out what a file reveals about you before you share it.**

A desktop application that finds private information in your documents, removes
hidden details from files and photos, and locks files with a password.
Everything happens on your own computer. Nothing is uploaded.

![Home page](docs/home.png)

## What it does

| Tool | What you can do | File types |
|---|---|---|
| **Scan and redact** | Find private information and remove it from a copy | TXT, DOCX, PDF |
| **Metadata** | See and remove hidden details such as GPS location, author and dates | DOCX, PDF, JPG, PNG |
| **Encrypt and decrypt** | Lock a file with a password and unlock it again | Any file |
| **Scan report** | Save the results as a web page, with the values masked | TXT, DOCX, PDF |
| **Activity log** | See what was done, without file names or private values | |

![Scan results](docs/scan.png)

### What a scan looks for

| Risk | Information |
|---|---|
| High | Labelled passwords, card numbers, CNIC numbers |
| Medium | IBANs, phone numbers |
| Low | Email addresses |

## Security

- **Real redaction:** the text is deleted from the copy, not just covered. The copy
  is checked again before it is saved.
- **Strong encryption:** AES-256-GCM, which also reveals if a file was changed.
- **Protected passwords:** keys are made with Scrypt and a new random salt each time.
  Passwords and keys are never saved.
- **Safe originals:** your original file is never changed. Every result is a new file.

> A forgotten password cannot be recovered, and neither can the encrypted file.

## Getting started

You need [Python](https://www.python.org/downloads/) 3.10 or newer. These commands are for Windows.

```powershell
git clone https://github.com/YOUR-USERNAME/YOUR-REPOSITORY.git
cd YOUR-REPOSITORY
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe main.py
```

To try it safely, create sample files with fake data. They are saved in `samples/files`.

```powershell
.venv\Scripts\python.exe -m samples.make_samples
```

## How to use it

1. Click **Choose a file to check**. The right tool opens for that type of file.
2. Look at the results, and tick what you want to remove.
3. Click **Save redacted copy**, and share the new file instead of the original.

## Tests

```powershell
.venv\Scripts\python.exe -m pytest
```

There are 307 automated tests, and they use only fake data. The results, the bugs
that were fixed and the known limits are in [TESTING.md](TESTING.md).

## Project structure

```text
main.py               Starts the application
app/
  home.py             Home page
  interface.py        Main window
  screens.py          The tools inside the window
  detector.py         Finds private information and sets its risk
  password_tables.py  Finds passwords listed in tables
  extractor.py        Reads text from files
  scanner.py          Scans a whole file
  redactor.py         Removes selected information
  metadata_cleaner.py Shows and removes metadata
  picture_metadata.py Metadata in JPG and PNG pictures
  encryption.py       Encrypts and decrypts files
  report.py           Exports the scan report
  logger.py           Keeps the activity log
  safe_save.py        Saves new files without overwriting
  errors.py           Clear error messages
samples/              Creates sample files with fake data
tests/                Automated tests
```

## Limits

- Automatic detection can miss things or flag harmless text, so always check the
  results yourself.
- Text inside pictures, scanned pages and handwriting is not read. The application
  warns you when this happens.
- Tested on Windows 11 with Python 3.14. Linux and older Python versions have not
  been tested.

## Future work

- Reading scanned pages with OCR
- Finding names and addresses
- Checking many files at once

## Built with

Python, CustomTkinter, PyMuPDF, python-docx, Pillow, cryptography and pytest

---

Made as a university cyber security project.