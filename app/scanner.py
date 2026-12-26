"""Runs the detector over a whole file."""

from dataclasses import dataclass

from app.detector import detect
from app.extractor import open_document


@dataclass(frozen=True)
class ScanResult:
    findings: list
    warnings: list  # what could not be checked; always show these to the user


def scan_file(path):
    document = open_document(path)
    return ScanResult(find_in_blocks(document.blocks), document.warnings)


def find_in_blocks(blocks):
    findings = []
    for number, block in enumerate(blocks):
        for finding in detect(block.text, block.source, block.show_line, number, block.passwords):
            if block.only is None or any(finding.start < end and start < finding.end for start, end in block.only):
                findings.append(finding)
    return findings
