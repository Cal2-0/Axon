"""
AXON Bharatiya Sakshya Adhiniyam (BSA), 2023 Section 63(4) Certificate Renderer (`plan.md` §9.5).

Generates a court-ready Section 63 electronic-record integrity certificate pre-filled
with report SHA-256, Merkle root, Ed25519 signature metadata, and RFC 3161 TSA status.
Review with legal counsel before court submission.
"""
import io
import platform
import time
from typing import Optional

from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from reportlab.lib import colors


def generate_bsa63_certificate_pdf(
    *,
    report_id: str,
    entity_address: str,
    entity_type: str,
    report_hash: str,
    merkle_root: Optional[str] = None,
    key_id: Optional[str] = None,
    tsa_provider: Optional[str] = None,
    tsa_timestamp: Optional[float] = None,
    signer_name: str = "Authorized Investigating Officer / System Administrator",
) -> io.BytesIO:
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=letter, rightMargin=54, leftMargin=54, topMargin=54, bottomMargin=54)
    styles = getSampleStyleSheet()
    story = []

    story.append(Paragraph("<b>CERTIFICATE UNDER SECTION 63(4) OF THE BHARATIYA SAKSHYA ADHINIYAM, 2023</b>", styles["Title"]))
    story.append(Paragraph("<i>(Electronic Record Admissibility & Cryptographic Integrity Attestation — Legal Review Required)</i>", styles["Normal"]))
    story.append(Spacer(1, 14))

    utc_now = time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime())
    tsa_time_str = time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime(tsa_timestamp)) if tsa_timestamp else "Not Yet Timestamped"

    intro = (
        f"I, <b>{signer_name}</b>, do hereby solemnly certify that the electronic forensic output "
        f"identified as Report ID <b>{report_id}</b> concerning blockchain entity <b>{entity_address}</b> ({entity_type}) "
        f"was produced during the regular course of automated forensic investigation using the AXON v3 Platform "
        f"running on <b>{platform.node() or 'AXON Host'}</b> ({platform.system()} {platform.release()})."
    )
    story.append(Paragraph(intro, styles["Normal"]))
    story.append(Spacer(1, 12))

    rows = [
        ["Field", "Recorded Forensic Value"],
        ["Report Identifier", report_id],
        ["Target Address / Contract", entity_address],
        ["Report Payload SHA-256", report_hash],
        ["Evidence Merkle Root", merkle_root or "N/A"],
        ["Ed25519 Signing Key ID", key_id or "Local Instance Key"],
        ["RFC 3161 TSA Provider", tsa_provider or "Not Applied"],
        ["RFC 3161 TSA Timestamp", tsa_time_str],
        ["Certificate Generated", utc_now],
    ]
    tbl = Table(rows, colWidths=[160, 330])
    tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0f172a")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 8.5),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f8fafc")]),
            ]
        )
    )
    story.append(tbl)
    story.append(Spacer(1, 14))

    stat_clauses = [
        "1. Throughout the material period, the computer resource operating AXON was functioning properly and no tampering occurred.",
        "2. Raw provider API responses were persisted canonically with individual SHA-256 digests combined into the Merkle Root above.",
        "3. Any modification of a single byte alters the SHA-256 digest and invalidates the Ed25519 signature & verification endpoint (/verify).",
        "4. This certificate is an auto-generated statutory template aligned with BSA s.63(4) and ISO/IEC 27037; consult legal counsel prior to filing.",
    ]
    for clause in stat_clauses:
        story.append(Paragraph(clause, styles["Normal"]))
        story.append(Spacer(1, 6))

    story.append(Spacer(1, 22))
    story.append(Paragraph("Signature of Person in Lawful Control: _____________________________", styles["Normal"]))
    story.append(Spacer(1, 8))
    story.append(Paragraph("Countersigned Hash-Expert / Forensic Analyst: _______________________", styles["Normal"]))

    doc.build(story)
    buf.seek(0)
    return buf
