"""
AXON Label Sync, OFAC SDN Parser & Multi-Format Threat Feed Importer (`plan.md` §8.1).
"""
import csv
import io
import re
import time
from typing import Any, Dict, List

from sqlalchemy.orm import Session

from core.address_utils import normalize_address
from database.models import AttributionRecord, CandidateEntity, MaliciousWallet

EVM_ADDR_RE = re.compile(r"0x[a-fA-F0-9]{40}")
BTC_ADDR_RE = re.compile(r"\b(?:bc1[a-z0-9]{25,62}|[13][a-km-zA-HJ-NP-Z1-9]{25,34})\b")
TRON_ADDR_RE = re.compile(r"\bT[a-km-zA-HJ-NP-Z1-9]{33}\b")

OFAC_SDN_CSV_URL = "https://www.treasury.gov/ofac/downloads/sdn.csv"


def parse_ofac_sdn_csv(csv_text: str) -> List[Dict[str, str]]:
    """Extract sanctioned crypto addresses and entity names from US Treasury OFAC SDN CSV rows."""
    records: List[Dict[str, str]] = []
    seen = set()
    reader = csv.reader(io.StringIO(csv_text))
    for row in reader:
        if len(row) < 2:
            continue
        entity_name = row[1].strip() or "OFAC Sanctioned Entity"
        joined = " ".join(row)
        for regex, chain in ((EVM_ADDR_RE, "ETH"), (TRON_ADDR_RE, "TRON"), (BTC_ADDR_RE, "BTC")):
            for match in regex.findall(joined):
                norm = normalize_address(match, chain)
                if norm.lower() in seen:
                    continue
                seen.add(norm.lower())
                records.append(
                    {
                        "address": norm,
                        "chain": chain,
                        "label": f"OFAC SDN: {entity_name[:120]}",
                        "category": "Sanctions",
                        "source": "OFAC-SDN",
                    }
                )
    return records


def upsert_label_rows(db: Session, rows: List[Dict[str, Any]], *, default_source: str = "csv-import") -> Dict[str, int]:
    """Upsert normalized intelligence label rows into `MaliciousWallet` + `AttributionRecord`."""
    added = 0
    updated = 0
    for item in rows:
        addr_raw = (item.get("address") or "").strip()
        if not addr_raw:
            continue
        chain = (item.get("chain") or ("ETH" if addr_raw.startswith("0x") else "BTC")).upper()
        addr = normalize_address(addr_raw, chain)
        label = (item.get("label") or item.get("entity_name") or "Imported Threat").strip()[:190]
        cat = (item.get("category") or "Scam").strip()[:45]
        src = (item.get("source") or default_source).strip()[:45]
        sanctioned = bool(item.get("sanctioned") or "sanction" in cat.lower() or "ofac" in src.lower())
        confidence = int(item.get("confidence") or (95 if sanctioned else 80))

        existing = db.query(MaliciousWallet).filter(MaliciousWallet.address.ilike(addr)).first()
        if existing:
            existing.label = label
            existing.sanctioned = existing.sanctioned or sanctioned
            existing.confidence = max(existing.confidence or 50, confidence)
            updated += 1
        else:
            db.add(
                MaliciousWallet(
                    address=addr,
                    label=label,
                    category=cat,
                    chain=chain,
                    threat_level="CRITICAL" if sanctioned else "HIGH",
                    sanctioned=sanctioned,
                    risk_score=95 if sanctioned else 82,
                    source=src,
                    confidence=confidence,
                    tags=[src, cat],
                )
            )
            added += 1

        attr = db.query(AttributionRecord).filter(AttributionRecord.address.ilike(addr)).first()
        if not attr:
            db.add(
                AttributionRecord(
                    address=addr,
                    chain=chain,
                    entity_name=label[:95],
                    entity_type="Sanctioned" if sanctioned else cat,
                    risk_level="CRITICAL" if sanctioned else "HIGH",
                )
            )
    db.commit()
    return {"added": added, "updated": updated, "total_processed": added + updated}


def parse_generic_threat_csv(csv_text: str) -> List[Dict[str, str]]:
    """Import Reactor / TRM / Maltego / generic threat CSVs (`address`, `label/entity`, `category`, `chain`)."""
    reader = csv.DictReader(io.StringIO(csv_text.strip()))
    parsed: List[Dict[str, str]] = []
    for row in reader:
        lowered = {str(k).strip().lower(): (v or "").strip() for k, v in row.items() if k}
        addr = lowered.get("address") or lowered.get("wallet") or lowered.get("indicator") or ""
        if not addr:
            continue
        parsed.append(
            {
                "address": addr,
                "label": lowered.get("label") or lowered.get("entity") or lowered.get("name") or "Imported Threat Entity",
                "category": lowered.get("category") or lowered.get("type") or "Scam",
                "chain": lowered.get("chain") or ("ETH" if addr.startswith("0x") else "BTC"),
                "source": lowered.get("source") or "csv-import",
            }
        )
    return parsed
