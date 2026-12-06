"""
AXON Async Scan Job Manager with Server-Sent Events (SSE) progress streaming
and cooperative cancellation (`plan.md` §4.2).
"""
import asyncio
import json
import logging
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, AsyncGenerator, Dict, List, Optional

from core.config import get_redis_url
from database.db import SessionLocal
from modules.cross_chain import detect_address_type

logger = logging.getLogger("axon.scan_jobs")


def _try_sync_redis_save(job_id: str, payload: Dict[str, Any]) -> None:
    """Best-effort write of job state to Redis when REDIS_URL is configured and reachable."""
    url = get_redis_url()
    if not url:
        return
    try:
        import redis
        r = redis.from_url(url, socket_connect_timeout=1.0, socket_timeout=1.0)
        r.setex(f"axon:scan_job:{job_id}", 86400, json.dumps(payload, default=str))
    except Exception as exc:
        logger.debug("Redis job state mirror skipped: %s", exc)


def _try_sync_redis_get(job_id: str) -> Optional[Dict[str, Any]]:
    url = get_redis_url()
    if not url:
        return None
    try:
        import redis
        r = redis.from_url(url, socket_connect_timeout=1.0, socket_timeout=1.0)
        raw = r.get(f"axon:scan_job:{job_id}")
        return json.loads(raw) if raw else None
    except Exception:
        return None


@dataclass
class ScanJob:
    job_id: str
    address: str
    kind: str = "wallet"
    depth: str = "quick"
    case_id: Optional[int] = None
    chain_id: str = "1"
    status: str = "queued"
    pct: int = 0
    cancelled: bool = False
    events: List[Dict[str, Any]] = field(default_factory=list)
    result: Optional[Dict[str, Any]] = None
    error: Optional[str] = None
    _cond: asyncio.Condition = field(default_factory=asyncio.Condition)

    async def emit(self, step: str, status: str, pct: int, detail: str, extra: Optional[Dict[str, Any]] = None) -> None:
        ev: Dict[str, Any] = {
            "job_id": self.job_id,
            "step": step,
            "status": status,
            "pct": pct,
            "detail": detail,
            "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        }
        if extra:
            ev.update(extra)
        self.pct = pct
        self.events.append(ev)
        _try_sync_redis_save(
            self.job_id,
            {
                "job_id": self.job_id,
                "address": self.address,
                "kind": self.kind,
                "depth": self.depth,
                "status": self.status,
                "pct": self.pct,
                "events": self.events[-20:],
                "error": self.error,
            },
        )
        async with self._cond:
            self._cond.notify_all()


class ScanJobManager:
    def __init__(self, max_retained: int = 100) -> None:
        self._jobs: Dict[str, ScanJob] = {}
        self._max_retained = max_retained

    def get(self, job_id: str) -> Optional[ScanJob]:
        job = self._jobs.get(job_id)
        if job:
            return job
        cached = _try_sync_redis_get(job_id)
        if cached:
            restored = ScanJob(
                job_id=cached["job_id"],
                address=cached.get("address", ""),
                kind=cached.get("kind", "wallet"),
                depth=cached.get("depth", "quick"),
                status=cached.get("status", "completed"),
                pct=cached.get("pct", 100),
                events=cached.get("events", []),
                error=cached.get("error"),
            )
            self._jobs[job_id] = restored
            return restored
        return None

    def create_and_start(
        self,
        *,
        address: str,
        kind: str = "wallet",
        depth: str = "quick",
        case_id: Optional[int] = None,
        chain_id: str = "1",
    ) -> ScanJob:
        if len(self._jobs) >= self._max_retained:
            oldest = next(iter(self._jobs))
            self._jobs.pop(oldest, None)

        job_id = f"job_{uuid.uuid4().hex[:12]}"
        job = ScanJob(
            job_id=job_id,
            address=address.strip(),
            kind=kind,
            depth=depth,
            case_id=case_id,
            chain_id=chain_id,
        )
        self._jobs[job_id] = job
        asyncio.create_task(self._run_job(job))
        return job

    async def cancel(self, job_id: str) -> bool:
        job = self._jobs.get(job_id)
        if not job:
            return False
        job.cancelled = True
        job.status = "cancelled"
        await job.emit("cancelled", "cancelled", job.pct, "Scan cancelled by investigator.")
        return True

    async def _run_job(self, job: ScanJob) -> None:
        job.status = "running"
        db = SessionLocal()
        try:
            await job.emit("identify_chain", "running", 10, f"Identifying chain specification for {job.address[:12]}...")
            if job.cancelled:
                return

            addr_info = detect_address_type(job.address)
            chain_type = addr_info["type"]
            await job.emit("identify_chain", "done", 20, f"Detected {addr_info['coin']} ({addr_info.get('address_version', '')})")
            if job.cancelled:
                return

            await job.emit("fetch_and_score", "running", 45, f"Fetching on-chain history, OSINT, and running 5-layer scoring ({job.depth})...")
            if job.kind == "contract":
                from modules.contract_scanner import scan_contract
                result = await scan_contract(job.address, db, depth=job.depth, case_id=job.case_id, chain_id=job.chain_id)
            elif chain_type == "BTC":
                from modules.btc_scorer import scan_btc_wallet
                result = await scan_btc_wallet(job.address, db, depth=job.depth, case_id=job.case_id)
            elif chain_type == "SOLANA":
                from modules.sol_scorer import scan_sol_wallet
                result = await scan_sol_wallet(job.address, db, depth=job.depth, case_id=job.case_id)
            elif chain_type == "TRON":
                from modules.tron_scorer import scan_tron_wallet
                result = await scan_tron_wallet(job.address, db, depth=job.depth, case_id=job.case_id)
            elif chain_type == "EVM":
                from modules.wallet_scorer import scan_wallet
                result = await scan_wallet(job.address, db, depth=job.depth, case_id=job.case_id)
            else:
                raise ValueError("Unsupported Chain. Only EVM, BTC, SOLANA, and TRON are supported.")

            if job.cancelled:
                return

            await job.emit("ai_and_evidence", "done", 85, "Persisted verification hash, Ed25519 signature, and analyst synthesis.")
            job.result = result
            job.status = "completed"
            await job.emit("complete", "done", 100, "Investigation complete.", {"result": result})
        except Exception as exc:
            logger.exception("Scan job %s failed", job.job_id)
            job.error = str(exc)
            job.status = "error"
            await job.emit("error", "error", job.pct, f"Scan failed: {exc}")
        finally:
            db.close()

    async def stream_events(self, job_id: str) -> AsyncGenerator[str, None]:
        job = self._jobs.get(job_id)
        if not job:
            yield f"data: {json.dumps({'step': 'error', 'status': 'error', 'detail': 'Job not found'})}\n\n"
            return

        cursor = 0
        while True:
            while cursor < len(job.events):
                ev = job.events[cursor]
                cursor += 1
                yield f"data: {json.dumps(ev, default=str)}\n\n"
                if ev.get("status") in ("error", "cancelled") or ev.get("step") == "complete":
                    return

            async with job._cond:
                if cursor >= len(job.events):
                    try:
                        await asyncio.wait_for(job._cond.wait(), timeout=15.0)
                    except asyncio.TimeoutError:
                        yield ": keepalive\n\n"


scan_job_manager = ScanJobManager()
