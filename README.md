# Personal Privacy and Data Protection System

A Python desktop application that finds sensitive information, removes metadata
and encrypts confidential files. Everything runs on your own computer.

## Setup (Windows)

    python -m venv .venv
    .venv\Scripts\python.exe -m pip install -r requirements.txt

## Commands

    .venv\Scripts\python.exe main.py                     # start the application
    .venv\Scripts\python.exe -m pytest                   # run the tests
    .venv\Scripts\python.exe -m samples.make_samples     # recreate the fake sample files

## Structure

| File | Responsibility | Phase |
|---|---|---|
| `app/logger.py` | Records actions without sensitive values | 1 (done) |
| `app/safe_save.py` | Saves results as new files, never overwriting | 1 (done) |
| `app/detector.py` | Finds sensitive data and assigns risk | 2 (done) |
| `app/password_tables.py` | Finds passwords listed under a table heading | 7 (done) |
| `app/extractor.py` | Reads text from TXT, DOCX and text-based PDF | 3 (done) |
| `app/scanner.py` | Runs the detector over a whole file | 3 (done) |
| `app/redactor.py` | Removes selected data from a copy | 3 (done) |
| `app/metadata_cleaner.py` | Shows and strips metadata | 4 (done) |
| `app/picture_metadata.py` | The JPG and PNG part of the metadata cleaner | 4 (done) |
| `app/encryption.py` | Encrypts and decrypts files | 5 (done) |
| `app/report.py` | Exports the scan report as a web page | 6 (done) |
| `app/interface.py` | Main window, file selection and background tasks | 6 (done) |
| `app/screens.py` | The four tools inside the window, and the shared style | 6 (done) |
| `app/home.py` | The home page | 7 (done) |

Text inside images and scanned pages is not read, because OCR is out of scope.

Test results, fixed bugs and known limits are in `TESTING.md`.

## Encryption

A forgotten password cannot be recovered, and neither can the encrypted file.
Encrypting makes a copy, so delete the original yourself if nobody else should
be able to read it.

## Activity log

The activity log is stored at `.privacy_protection/activity.log` in your home folder.
