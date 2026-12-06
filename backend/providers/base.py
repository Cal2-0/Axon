"""
Unified Transfer data model & ChainDataProvider abstract interface.
"""
from abc import ABC, abstractmethod
from typing import Literal, Optional, List
from pydantic import BaseModel, Field

TransferKind = Literal[
    "native", "erc20", "internal", "utxo", "swap_leg", "bridge_leg", "contract_call"
]


class NormalizedTransfer(BaseModel):
    chain: str
    tx_hash: str
    log_index: int = 0
    ts: int = 0
    block: int = 0
    from_addr: str
    to_addr: str
    asset: str = "ETH"
    amount: float = Field(default=0.0, ge=0.0)
    usd_at_ts: Optional[float] = None
    kind: TransferKind = "native"
    evidence_ref: Optional[str] = None


class ChainDataProvider(ABC):
    """Swappable blockchain data provider adapter."""

    provider_name: str = "base"

    @abstractmethod
    async def get_transfers(
        self,
        address: str,
        *,
        chain: str = "ETH",
        limit: int = 50,
        scan_id: Optional[str] = None,
    ) -> List[NormalizedTransfer]:
        """Fetch and normalize incoming/outgoing transfers for an address."""
