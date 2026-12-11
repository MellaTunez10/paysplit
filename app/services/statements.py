import csv
from io import StringIO
from uuid import UUID

from fpdf import FPDF
from sqlalchemy.orm import Session

from app.services.transactions import get_transaction_history


def _get_all_transactions(db: Session, user_id: UUID) -> list[dict]:
    items = []
    offset = 0
    batch_size = 100

    while True:
        result = get_transaction_history(
            db=db,
            user_id=user_id,
            limit=batch_size,
            offset=offset,
        )
        items.extend(result["items"])

        if len(items) >= result["total"]:
            break

        offset += batch_size

    return items


def generate_csv_statement(db: Session, user_id: UUID) -> bytes:
    transactions = _get_all_transactions(db, user_id)
    output = StringIO()

    writer = csv.writer(output)
    writer.writerow(
        [
            "Transaction ID",
            "Type",
            "Reference",
            "Amount (Kobo)",
            "Currency",
            "Status",
            "Date",
        ]
    )

    for item in transactions:
        writer.writerow(
            [
                item["id"],
                item["type"],
                item["reference"],
                item["amount_kobo"],
                item["currency"],
                item["status"],
                item["created_at"],
            ]
        )

    return output.getvalue().encode("utf-8-sig")


def generate_pdf_statement(db: Session, user_id: UUID) -> bytes:
    transactions = _get_all_transactions(db, user_id)

    pdf = FPDF(orientation="L", unit="mm", format="A4")
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()

    pdf.set_font("Helvetica", "B", 18)
    pdf.cell(0, 12, "PaySplit Account Statement", new_x="LMARGIN", new_y="NEXT")

    pdf.set_font("Helvetica", size=9)
    pdf.cell(
        0,
        8,
        f"Total transactions: {len(transactions)}",
        new_x="LMARGIN",
        new_y="NEXT",
    )
    pdf.ln(4)

    widths = [45, 25, 55, 35, 25, 35, 55]
    headers = [
        "Transaction ID",
        "Type",
        "Reference",
        "Amount (Kobo)",
        "Currency",
        "Status",
        "Date",
    ]

    pdf.set_font("Helvetica", "B", 8)
    for width, header in zip(widths, headers, strict=True):
        pdf.cell(width, 9, header, border=1)
    pdf.ln()

    pdf.set_font("Helvetica", size=7)

    for item in transactions:
        values = [
            str(item["id"]),
            str(item["type"]),
            str(item["reference"]),
            str(item["amount_kobo"]),
            str(item["currency"]),
            str(item["status"]),
            str(item["created_at"]),
        ]

        for width, value in zip(widths, values, strict=True):
            pdf.cell(width, 8, value[:35], border=1)
        pdf.ln()

    return bytes(pdf.output())
