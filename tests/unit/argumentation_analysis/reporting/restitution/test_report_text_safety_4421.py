"""The report page must never inject report contents as React HTML."""

from pathlib import Path


def test_report_component_never_uses_dangerous_html_insertion():
    root = Path(__file__).resolve().parents[5]
    component = (
        root
        / "services/web_api/interface-web-argumentative/src/components/ReportText.js"
    )
    assert "dangerouslySetInnerHTML" not in component.read_text(encoding="utf-8")
