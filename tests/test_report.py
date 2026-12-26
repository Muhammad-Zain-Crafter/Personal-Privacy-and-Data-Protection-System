from app.detector import detect
from app.report import export_report, summarise
from app.scanner import ScanResult, scan_file
from samples import make_samples as s


def test_report_shows_masked_values_only(folder, tmp_path):
    result = scan_file(folder / "personal.docx")
    path = export_report(folder / "personal.docx", result, tmp_path)
    page = path.read_text(encoding="utf-8")
    assert path.name == "personal_report.html"
    for value in (s.EMAIL, s.PHONE, s.CNIC, s.CARD, s.IBAN, s.PASSWORD):
        assert value not in page
    for text in ("CNIC", "Table 1, row 2", "High", "a***@example.com", "6 findings: 3 high risk, 2 medium, 1 low"):
        assert text in page
    assert "http" not in page  # nothing is loaded from the internet


def test_text_from_a_file_cannot_become_code_in_the_report(tmp_path):
    result = ScanResult(detect("a@b.example.com", source="<script>x</script>"), ["<b>warning</b>"])
    page = export_report(tmp_path / "a&b.txt", result).read_text(encoding="utf-8")
    assert "<script>" not in page and "<b>" not in page
    assert "a&amp;b.txt" in page


def test_summary():
    assert summarise(ScanResult([], [])) == "No private information found"
    assert summarise(ScanResult([], ["Page 1 was not read."])) == "Not everything could be checked"
    assert summarise(ScanResult(detect("a@example.com"), [])) == "1 finding: 1 low risk"
