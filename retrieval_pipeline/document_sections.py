import hashlib
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
KB = ROOT / "knowledge-base"


def get_support_document_section(document_id, original_page):
    if not isinstance(original_page, int) or original_page < 1:
        raise ValueError("Original page must be a positive integer.")

    sources = json.loads(
        (KB / "sources.json").read_text(
            encoding="utf-8-sig"
        )
    )

    matches = [
        source
        for source in sources
        if source["document_id"] == document_id
    ]

    if len(matches) != 1:
        raise ValueError("Unknown or duplicate document ID.")

    source = matches[0]

    if not (
        source["approval_status"] == "APPROVED"
        and source["cleaned_review_status"] == "APPROVED"
        and source["ingestion_hold"] is False
    ):
        raise ValueError("Document is not approved.")

    path = (KB / source["ingestion_file"]).resolve()

    if path.parent != (KB / "cleaned").resolve():
        raise ValueError("Unexpected document location.")

    content = path.read_bytes()

    if (
        hashlib.sha256(content).hexdigest()
        != source["ingestion_file_hash"]
    ):
        raise ValueError("Reviewed document hash mismatch.")

    document = json.loads(content.decode("utf-8-sig"))

    if (
        document["document_id"] != document_id
        or document["source_reference"] != source["source_reference"]
    ):
        raise ValueError("Document identity mismatch.")

    if original_page not in source["retained_pdf_pages"]:
        raise ValueError("Page is outside the reviewed content.")

    pages = [
        page
        for page in document["pages"]
        if page["original_page"] == original_page
    ]

    if len(pages) != 1:
        raise ValueError("Requested page was not found uniquely.")

    return {
        "document_id": document_id,
        "document_title": source["title"],
        "original_page": original_page,
        "text": pages[0]["text"],
        "source_reference": source["source_reference"],
        "product": source["product_name"],
        "applicable_os": source.get("applicable_os", []),
        "excluded_os": source.get("excluded_os", []),
        "specialist_review_required_for": source.get(
            "specialist_review_required_for",
            [],
        ),
    }