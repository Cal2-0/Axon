"""
Axon Backend — Bulk Investigation Scanner
Processes address batches with bounded concurrency, isolated DB sessions per worker,
and verifiable batch report persistence.
"""
import asyncio
import logging
import time
import uuid
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from core.config import get_etherscan_keys
from core.http_client import http_manager
from core.scoring import attach_report_metadata, persist_scan_artifacts
from database.db import SessionLocal, run_sync
from database.models import InvestigationLog
from modules.btc_scorer import scan_btc_wallet
from modules.clustering import build_bulk_intelligence
from modules.coin_identifier import resolve_chain_identity
from modules.contract_scanner import scan_contract
from modules.sol_scorer import scan_sol_wallet
from modules.tron_scorer import scan_tron_wallet
from modules.wallet_scorer import scan_wallet

logger = logging.getLogger("axon.bulk_scanner")


async def _is_contract(address: str) -> bool:
    keys = get_etherscan_keys()
    if not keys:
        return False
    url = (
        "https://api.etherscan.io/v2/api?chainid=1&module=proxy&action=eth_getCode"
        f"&address={address}&tag=latest&apikey={keys[0]}"
    )
    res = await http_manager.get_json(url, provider="etherscan", timeout=10.0, retries=1)
    if isinstance(res, dict):
        result_str = str(res.get("result", "0x"))
        return result_str.startswith("0x") and len(result_str) > 2
    return False


async def _process_address(
    address: str,
    semaphore: asyncio.Semaphore,
    batch_id: str,
    case_id: Optional[int] = None,
) -> Dict[str, Any]:
    """Process one address in isolation with its own SQLAlchemy session."""
    async with semaphore:
        worker_db = SessionLocal()
        try:
            identity = await resolve_chain_identity(address)
            if not identity.get("valid"):
                return {"address": address, "status": "error", "error": "Unrecognized address format"}

            family = identity.get("family", "")
            if family == "Bitcoin":
                result = await scan_btc_wallet(address, worker_db, depth="quick", case_id=case_id)
                entity_type = "wallet"
            elif family == "Solana":
                result = await scan_sol_wallet(address, worker_db, depth="quick", case_id=case_id)
                entity_type = "wallet"
            elif family == "Tron":
                result = await scan_tron_wallet(address, worker_db, depth="quick", case_id=case_id)
                entity_type = "wallet"
            elif family == "EVM Compatible":
                if await _is_contract(address):
                    result = await scan_contract(address, worker_db, depth="quick", case_id=case_id)
                    entity_type = "contract"
                else:
                    result = await scan_wallet(address, worker_db, depth="quick", case_id=case_id)
                    entity_type = "wallet"
            else:
                return {"address": address, "status": "error", "error": f"Unsupported Chain ({family or 'Unknown'})"}

            # Tag the latest InvestigationLog for this address with batch_id
            def _tag_batch_log():
                log = (
                    worker_db.query(InvestigationLog)
                    .filter(InvestigationLog.entity_address.ilike(address.strip()))
                    .order_by(InvestigationLog.scan_timestamp.desc())
                    .first()
                )
                if log:
                    log.bulk_batch_id = batch_id
                    if case_id is not None:
                        log.case_id = case_id
                    worker_db.commit()
                    return log.entity_type
                return entity_type

            entity_type = await run_sync(_tag_batch_log)
            risk_obj = (result or {}).get("risk", {})
            return {
                "address": address,
                "status": "success",
                "entity_type": entity_type,
                "score": risk_obj.get("score", 0),
                "label": risk_obj.get("label", "LOW"),
                "data": result,
            }
        except Exception as exc:
            logger.warning("Bulk scan error for %s: %s", address, exc)
            return {"address": address, "status": "error", "error": str(exc)}
        finally:
            worker_db.close()


async def run_bulk_scan(addresses: List[str], db: Session, case_id: Optional[int] = None) -> dict:
    batch_id = str(uuid.uuid4())
    semaphore = asyncio.Semaphore(3)
    logger.info("Starting bulk batch %s for %d addresses", batch_id, len(addresses))

    tasks = [_process_address(addr.strip(), semaphore, batch_id, case_id) for addr in addresses if addr and addr.strip()]
    results = await asyncio.gather(*tasks)

    successful = [r for r in results if r["status"] == "success"]
    failed = [r for r in results if r["status"] == "error"]
    successful.sort(key=lambda x: x.get("score", 0), reverse=True)

    summary = {"CRITICAL": 0, "HIGH": 0, "MEDIUM": 0, "LOW": 0, "MINIMAL": 0}
    for r in successful:
        label = r.get("label") or r["data"].get("risk", {}).get("label", "LOW")
        if label in summary:
            summary[label] += 1

        mixer_exposure = bool((r["data"].get("mixer") or {}).get("detected"))
        exchange_exposure = bool((r["data"].get("exchange") or {}).get("detected"))

        signals = r["data"].get("signals") or (r["data"].get("risk") or {}).get("factors", [])
        for s in signals:
            reason = (s[0] if isinstance(s, (list, tuple)) else s.get("reason", "")).lower()
            if "mixer" in reason or "sanctioned" in reason or "coinjoin" in reason:
                mixer_exposure = True
            if "exchange" in reason or "legitimate" in reason:
                exchange_exposure = True

        r["data"]["mixer_exposure"] = mixer_exposure
        r["data"]["exchange_exposure"] = exchange_exposure

    intelligence = build_bulk_intelligence(successful)

    response_data: Dict[str, Any] = {
        "bulk_batch_id": batch_id,
        "case_id": case_id,
        "total_processed": len(tasks),
        "successful": len(successful),
        "failed": len(failed),
        "summary": summary,
        "results": successful,
        "errors": failed,
        "intelligence": intelligence,
    }

    scan_ts = time.time()
    report_meta = attach_report_metadata(
        response_data,
        prefix="AXON-B",
        address=batch_id,
        scan_timestamp=scan_ts,
        node_sources=["AXON Multi-Chain Bulk Orchestrator"],
    )

    try:
        max_risk = max((r.get("score", 0) for r in successful), default=0)
        persist_scan_artifacts(
            db,
            address=batch_id,
            entity_type="bulk_batch",
            chain="mixed",
            scan_depth="quick",
            risk_score=max_risk,
            entity_class="Bulk Batch Investigation",
            triggered_signals=[],
            response_data=response_data,
            report_metadata=report_meta,
            scan_timestamp=scan_ts,
            case_id=case_id,
            bulk_batch_id=batch_id,
        )
    except Exception as exc:
        logger.error("Error saving bulk batch %s to DB: %s", batch_id, exc)
        db.rollback()

    return response_data
