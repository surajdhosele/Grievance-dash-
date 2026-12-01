from html.parser import HTMLParser
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class Document(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tags = []
        self.links = []

    def handle_starttag(self, tag, attributes):
        attrs = dict(attributes)
        self.tags.append((tag, attrs))
        if tag == "a":
            self.links.append(attrs)


def test_document_has_language_skip_link_and_single_main_landmark():
    parser = Document()
    parser.feed((ROOT / "frontend/index.html").read_text(encoding="utf-8"))
    html = next(attrs for tag, attrs in parser.tags if tag == "html")
    assert html.get("lang") == "en"
    assert any(link.get("class") == "skip-link" and link.get("href") == "#main-content" for link in parser.links)
    mains = [attrs for tag, attrs in parser.tags if tag == "main"]
    assert len(mains) == 1
    assert mains[0].get("id") == "main-content"
    assert mains[0].get("aria-labelledby") == "mainHeading"


def test_initial_controls_have_accessible_names_and_live_status():
    parser = Document()
    parser.feed((ROOT / "frontend/index.html").read_text(encoding="utf-8"))
    assert any(tag == "nav" and attrs.get("aria-label") for tag, attrs in parser.tags)
    assert any(tag == "select" and attrs.get("id") == "periodFilter" and attrs.get("aria-label") for tag, attrs in parser.tags)
    assert any(tag == "button" and attrs.get("id") == "notifications" and attrs.get("aria-label") for tag, attrs in parser.tags)
    assert any(tag == "input" and attrs.get("id") == "fileInput" and attrs.get("aria-label") for tag, attrs in parser.tags)
    assert any(tag == "div" and attrs.get("role") == "status" and attrs.get("aria-live") == "polite" for tag, attrs in parser.tags)


def test_dynamic_views_keep_heading_labels_and_keyboard_support():
    app = (ROOT / "frontend/app.js").read_text(encoding="utf-8")
    styles = (ROOT / "frontend/accessibility.css").read_text(encoding="utf-8")
    assert '<h1 id="mainHeading" tabindex="-1">' in app
    assert 'aria-current' in app and 'scope="col"' in app
    assert 'role="switch" aria-checked=' in app
    assert 'aria-label="Search complaints by ID, area, or category"' in app
    assert ':focus-visible' in styles
    assert 'prefers-reduced-motion: reduce' in styles


def test_no_demo_password_is_shipped_in_browser_code():
    source = (ROOT / "frontend/app.js").read_text(encoding="utf-8")
    assert "JansevaDemo!181" not in source
    assert "admin@janseva.demo" not in source
