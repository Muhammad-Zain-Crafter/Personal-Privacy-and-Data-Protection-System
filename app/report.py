"""Exports a scan as a web page that opens in any browser.

It contains only masked values, never the real ones.
"""

from collections import Counter
from datetime import datetime
from html import escape
from pathlib import Path

from app import APP_NAME
from app.detector import Risk
from app.safe_save import save_new_file

STYLE = """
body { font: 16px/1.5 "Segoe UI", sans-serif; color: #16231f; max-width: 55em; margin: 3em auto; padding: 0 1em; }
h1 { font-size: 1.6em; margin-bottom: 0; }
table { border-collapse: collapse; width: 100%; margin: 1.5em 0; }
th, td { text-align: left; padding: .5em .8em .5em 0; border-bottom: 1px solid #cfd9d5; overflow-wrap: anywhere; }
.High { color: #b3261e; font-weight: 600; } .Medium { color: #8a5a00; font-weight: 600; }
.warning { background: #fbf0d9; padding: .7em 1em; }
"""


def summarise(result):
    """For example "6 findings: 3 high risk, 2 medium, 1 low"."""
    findings = result.findings
    if not findings and result.warnings:  # must not sound as if the file is safe
        return "Not everything could be checked"
    if not findings:
        return "No private information found"
    counts = Counter(f.risk for f in findings)
    parts = [f"{counts[risk]} {risk.value.lower()}" for risk in Risk if counts[risk]]
    parts[0] += " risk"
    return f"{len(findings)} finding{'s' if len(findings) != 1 else ''}: {', '.join(parts)}"


def export_report(path, result, folder=None):
    """Save the report for a ScanResult and return its path."""
    path = Path(path)
    page = _build_page(path.name, result, datetime.now())
    return save_new_file(folder or path.parent, f"{path.stem}_report.html", page.encode("utf-8"))


def _build_page(file_name, result, time):
    rows = "\n".join(
        f'<tr><td class="{f.risk.value}">{f.risk.value}</td><td>{escape(f.type.value)}</td>'
        f"<td>{escape(f.location)}</td><td>{escape(f.masked)}</td></tr>"
        for f in result.findings
    )
    table = f"<table><tr><th>Risk</th><th>Type</th><th>Where</th><th>Masked value</th></tr>\n{rows}\n</table>"
    warnings = "\n".join(f'<p class="warning">{escape(w)}</p>' for w in result.warnings)
    return f"""<!DOCTYPE html>
<html lang="en">
<head><meta charset="utf-8"><title>Privacy report: {escape(file_name)}</title><style>{STYLE}</style></head>
<body>
<h1>Privacy report: {escape(file_name)}</h1>
<p>Scanned on {time:%d %B %Y at %H:%M}</p>
<p><strong>{summarise(result)}.</strong></p>
{warnings}
{table if result.findings else ""}
<p>Automatic checks can miss private data or flag harmless text, so please review the file yourself.</p>
<p>Created by {APP_NAME}.</p>
</body>
</html>
"""
