"""
Axon Backend — Scan Router
"""
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from core.scan_jobs import scan_job_manager
from core.taint import TaintModel, trace_taint_from_transfers
from database.db import get_db
from database.models import AttributionRecord
from limiter import limiter
from modules.ai_analyst import generate_dual_analysis
from modules.bulk_scanner import run_bulk_scan
from modules.coin_identifier import resolve_chain_identity
from modules.contract_scanner import scan_contract
from modules.cross_chain import detect_address_type, get_cross_chain_holdings
from modules.fund_tracer import run_trace
from modules.report_generator import generate_pdf_report
from modules.wallet_scorer import scan_wallet
from providers.bitquery_provider import BitqueryProvider
from providers.etherscan_provider import EtherscanProvider
from schemas.models import BulkScanRequest, DeepDiveRequest, ScanRequest

router = APIRouter()


class AsyncJobRequest(BaseModel):
    address: str
    kind: str = Field("wallet", pattern="^(wallet|contract)$")
    depth: str = Field("quick", pattern="^(quick|deep)$")
    case_id: int | None = None
    chain_id: str = "1"


class TaintTraceRequest(BaseModel):
    address: str
    chain: str = "ETH"
    model: TaintModel = "fifo"
    max_hops: int = Field(3, ge=1, le=5)
    taint_threshold: float = Field(0.01, ge=0.0, le=1.0)
    limit: int = Field(50, ge=1, le=200)


@router.post("/wallet")
@limiter.limit("15/minute")
async def post_scan_wallet(request: Request, req: ScanRequest, db: Session = Depends(get_db)):
    native_info = detect_address_type(req.address)
    chain_type = native_info["type"]
    kwargs = {
        "depth": req.depth,
        "case_id": req.case_id,
        "examiner_name": req.examiner_name,
        "agency": req.agency,
        "case_reference": req.case_reference,
    }

    if chain_type == "BTC":
        from modules.btc_scorer import scan_btc_wallet
        return await scan_btc_wallet(req.address, db, **kwargs)
    if chain_type == "SOLANA":
        from modules.sol_scorer import scan_sol_wallet
        return await scan_sol_wallet(req.address, db, **kwargs)
    if chain_type == "TRON":
        from modules.tron_scorer import scan_tron_wallet
        return await scan_tron_wallet(req.address, db, **kwargs)
    if chain_type == "EVM":
        return await scan_wallet(req.address, db, **kwargs)

    raise HTTPException(
        status_code=400,
        detail="Unsupported Chain. Only EVM, BTC, SOLANA, and TRON are currently supported for deep investigations.",
    )


@router.post("/contract")
@limiter.limit("15/minute")
async def post_scan_contract(request: Request, req: ScanRequest, db: Session = Depends(get_db)):
    return await scan_contract(
        req.address,
        db,
        depth=req.depth,
        case_id=req.case_id,
        chain_id=req.chain_id or "1",
    )


@router.get("/wallet/{address}/cross-chain-holdings")
@limiter.limit("20/minute")
async def get_wallet_cross_chain_holdings(request: Request, address: str):
    return await get_cross_chain_holdings(address)


@router.post("/deep-dive")
@limiter.limit("5/minute")
async def post_deep_dive(request: Request, req: DeepDiveRequest):
    return await generate_dual_analysis(req.evidence_context, req.entity_type)


@router.post("/bulk")
@limiter.limit("3/minute")
async def post_scan_bulk(request: Request, req: BulkScanRequest, db: Session = Depends(get_db)):
    return await run_bulk_scan(req.addresses, db, case_id=req.case_id)


@router.get("/chain-resolution/{address}")
@limiter.limit("60/minute")
async def get_chain_resolution(request: Request, address: str):
    return await resolve_chain_identity(address)


@router.get("/trace/{address}")
@limiter.limit("10/minute")
async def get_fund_trace(request: Request, address: str, max_hops: int = 3, db: Session = Depends(get_db)):
    return await run_trace(address, db, max_hops=max_hops)


@router.get("/report/{report_id}/pdf")
async def get_report_pdf(report_id: str, db: Session = Depends(get_db)):
    try:
        pdf_bytes = generate_pdf_report(report_id, db)
        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={"Content-Disposition": f"attachment; filename=AXON_Report_{report_id}.pdf"},
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/jobs")
@limiter.limit("15/minute")
async def create_scan_job(request: Request, req: AsyncJobRequest):
    """Create an async scan job and return `job_id` immediately for SSE streaming."""
    job = scan_job_manager.create_and_start(
        address=req.address,
        kind=req.kind,
        depth=req.depth,
        case_id=req.case_id,
        chain_id=req.chain_id,
    )
    return {"job_id": job.job_id, "status": job.status}


@router.get("/jobs/{job_id}")
async def get_scan_job(job_id: str):
    job = scan_job_manager.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Scan job not found")
    return {
        "job_id": job.job_id,
        "status": job.status,
        "pct": job.pct,
        "events": job.events,
        "result": job.result,
        "error": job.error,
    }


@router.get("/jobs/{job_id}/events")
async def stream_scan_job_events(job_id: str):
    """Stream live Server-Sent Events (SSE) step telemetry for an async scan job."""
    if not scan_job_manager.get(job_id):
        raise HTTPException(status_code=404, detail="Scan job not found")
    return StreamingResponse(
        scan_job_manager.stream_events(job_id),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.delete("/jobs/{job_id}")
async def cancel_scan_job(job_id: str):
    """Request cooperative cancellation of an in-flight scan job."""
    if not await scan_job_manager.cancel(job_id):
        raise HTTPException(status_code=404, detail="Scan job not found")
    return {"job_id": job_id, "status": "cancelled"}


@router.post("/trace/taint")
@limiter.limit("10/minute")
async def post_taint_trace(request: Request, req: TaintTraceRequest, db: Session = Depends(get_db)):
    """Run Poison, Haircut, or FIFO taint propagation across normalized transfers."""
    eth_provider = EtherscanProvider()
    transfers = await eth_provider.get_transfers(
        req.address, chain=req.chain, limit=req.limit, scan_id=f"taint-{req.address[:10]}", vault_db=db
    )
    if not transfers:
        bq_provider = BitqueryProvider()
        transfers = await bq_provider.get_transfers(
            req.address, chain=req.chain, limit=req.limit, scan_id=f"taint-{req.address[:10]}", vault_db=db
        )

    def _attr_lookup(addr: str):
        rec = db.query(AttributionRecord).filter(AttributionRecord.address.ilike(addr)).first()
        if rec:
            return {"is_known": True, "name": rec.entity_name, "type": rec.entity_type}
        return None

    return trace_taint_from_transfers(
        req.address,
        transfers,
        model=req.model,
        max_hops=req.max_hops,
        taint_threshold=req.taint_threshold,
        attribution_lookup=_attr_lookup,
    )


@router.post("/trace/full")
async def trace_full_pipeline(req: TaintTraceRequest, db: Session = Depends(get_db)):
    """
    Unified forensic tracing pipeline:
    Etherscan + Bitquery ingest -> swap/bridge matching -> historical USD pricing ->
    multi-model taint propagation -> behavioral detectors -> multi-evidence clustering.
    """
    from core.cluster_evidence import build_evidence_clusters
    from core.detectors import analyze_behavioral_patterns
    from core.pricing import get_historical_usd_price
    from core.swaps_bridges import detect_swaps_and_bridges
    from core.taint import trace_taint_from_transfers
    from modules.intel_lookup import lookup_attribution
    from providers.bitquery_provider import BitqueryProvider
    from providers.etherscan_provider import EtherscanProvider

    eth = EtherscanProvider()
    transfers = await eth.get_transfers(req.address, chain=req.chain, limit=80, vault_db=db, include_internal=True)
    if not transfers:
        bq = BitqueryProvider()
        transfers = await bq.get_transfers(req.address, chain=req.chain, limit=80, vault_db=db)

    swap_bridge = detect_swaps_and_bridges(transfers)
    enriched_transfers = transfers + swap_bridge["synthetic_swap_legs"]

    # Historical USD valuation for first 25 distinct (asset, day) buckets to respect API budgets
    seen_buckets = {}
    for t in enriched_transfers:
        day_ts = int(t.ts) - (int(t.ts) % 86400) if t.ts else 0
        key = (t.asset, day_ts)
        if key not in seen_buckets and len(seen_buckets) < 25:
            p_info = await get_historical_usd_price(t.asset, t.ts, db=db)
            seen_buckets[key] = p_info
        p_info = seen_buckets.get(key)
        if p_info and t.usd_at_ts is None:
            t.usd_at_ts = round(t.amount * p_info["usd_price"], 2)

    def _attr_lookup(addr: str):
        info = lookup_attribution(db, addr)
        return info if info.get("is_known") else None

    taint_res = trace_taint_from_transfers(
        req.address,
        enriched_transfers,
        model=req.model,
        max_hops=req.max_hops,
        taint_threshold=req.taint_threshold,
        attribution_lookup=_attr_lookup,
    )
    alerts = analyze_behavioral_patterns(req.address, enriched_transfers)
    clusters = build_evidence_clusters(enriched_transfers, attribution_lookup=_attr_lookup)

    return {
        **taint_res,
        "swaps": swap_bridge["swaps"],
        "bridges": swap_bridge["bridges"],
        "bridge_matches": swap_bridge["bridge_matches"],
        "behavioral_alerts": alerts,
        "clusters": clusters,
    }


@router.get("/approvals/{address}")
async def get_wallet_approvals(address: str, chain: str = "ETH", db: Session = Depends(get_db)):
    """Inspect live ERC-20 / NFT unlimited token approvals and return unsigned revoke calldata."""
    from core.approvals import scan_wallet_approvals
    return await scan_wallet_approvals(address, db, chain=chain)
