from datetime import datetime, timedelta, timezone
import io
import zipfile

import pytest
from fastapi import HTTPException
from starlette.requests import Request

from app import main
from app.main import TOKENS


def test_demo_bearer_tokens_are_issued_and_expire():
    token = main._issue_token("reviewer@local.test")
    assert main.current_user(f"Bearer {token}")["email"] == "reviewer@local.test"

    user, _ = TOKENS[token]
    TOKENS[token] = (user, datetime.now(timezone.utc) - timedelta(seconds=1))
    with pytest.raises(HTTPException) as expired:
        main.current_user(f"Bearer {token}")
    assert expired.value.status_code == 401
    assert token not in TOKENS


def test_bearer_header_is_required_and_scheme_is_case_insensitive():
    with pytest.raises(HTTPException):
        main.current_user(None)
    token = main._issue_token("reviewer@local.test")
    assert main.current_user(f"bEaReR {token}")["role"] == "admin"


def test_loopback_check_rejects_remote_clients():
    def request_for(host):
        return Request({"type": "http", "method": "GET", "path": "/", "headers": [], "client": (host, 1)})

    assert main._is_loopback_request(request_for("127.0.0.1"))
    assert main._is_loopback_request(request_for("::1"))
    assert not main._is_loopback_request(request_for("198.51.100.2"))


def test_csv_parser_accepts_bom_and_normalizes_headers():
    raw = "\ufeffCOMPLAINT_ID,district,department,category,status,text\nA-1,Bhopal,Water,Leak,Pending,Water issue".encode()
    rows = main._read_import_rows(raw, "data.csv")
    assert rows == [{
        "complaint_id": "A-1", "district": "Bhopal", "department": "Water",
        "category": "Leak", "status": "Pending", "text": "Water issue",
    }]


def test_csv_parser_rejects_duplicate_headers_and_mismatched_rows():
    duplicate = b"complaint_id,district,department,category,status,text,text\n"
    with pytest.raises(HTTPException) as error:
        main._read_import_rows(duplicate, "data.csv")
    assert error.value.status_code == 400

    wrong_width = b"complaint_id,district,department,category,status,text\nA-1,Bhopal,Water,Leak,Pending\n"
    with pytest.raises(HTTPException):
        main._read_import_rows(wrong_width, "data.csv")


def test_csv_parser_limits_file_size_and_record_count():
    with pytest.raises(HTTPException) as oversized:
        main._read_import_rows(b"x" * (main.MAX_UPLOAD_BYTES + 1), "data.csv")
    assert oversized.value.status_code == 413

    header = b"complaint_id,district,department,category,status,text\n"
    body = b"".join(f"R-{i},Bhopal,Water,Leak,Pending,Text\n".encode() for i in range(main.MAX_IMPORT_ROWS + 1))
    with pytest.raises(HTTPException) as too_many:
        main._read_import_rows(header + body, "data.csv")
    assert too_many.value.status_code == 413


def test_redaction_applies_to_all_imported_text_fields():
    assert main._clean_text("Call 555 123 4567 or mail a@example.test") == "Call [REDACTED] or mail [REDACTED]"


def test_xlsx_zip_expansion_is_capped():
    raw = io.BytesIO()
    with zipfile.ZipFile(raw, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("xl/sharedStrings.xml", "0" * 2_000_000)
    with pytest.raises(HTTPException) as error:
        main._validate_xlsx_container(raw.getvalue())
    assert error.value.status_code == 400
