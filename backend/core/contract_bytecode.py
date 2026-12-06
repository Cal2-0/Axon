"""
AXON Real Multi-Layer Contract Engine (`plan.md` §7):
  - L0: Sourcify verified source / ABI lookup
  - L3: Pure-Python EVM bytecode disassembler (accurate PUSH1..PUSH32 stride walking,
        PUSH4 selector extraction, SELFDESTRUCT/DELEGATECALL/CREATE2/ORIGIN opcodes,
        and drainer selector detection)
  - L6: EIP-1967 / Beacon proxy slot inspection via JSON-RPC `eth_getStorageAt`
"""
import hashlib
import logging
from typing import Any, Dict, List, Optional, Tuple

from core.config import get_alchemy_key
from core.http_client import http_manager

logger = logging.getLogger("axon.contract_bytecode")

# EIP-1967 storage slots (keccak256("eip1967.proxy.*") - 1)
EIP1967_IMPL_SLOT = "0x360894a13ba1a3210667c828492db98dca3e2076cc3735a920a3ca505d382bbc"
EIP1967_ADMIN_SLOT = "0xb53127684a568b3173ae13b9f8a6016e243e63b6e8ee1178d6a717850b5d6103"
EIP1967_BEACON_SLOT = "0xa3f0ad74e5423aebfd80d3ef4346578335a9a72aeaee59ff6cb3582b35133d50"

KNOWN_SELECTORS: Dict[str, Tuple[str, str]] = {
    "0x095ea7b3": ("approve(address,uint256)", "standard"),
    "0xa22cb465": ("setApprovalForAll(address,bool)", "privilege"),
    "0xd505accf": ("permit(address,address,uint256,uint256,uint8,bytes32,bytes32)", "permit_drainer_vector"),
    "0xa9059cbb": ("transfer(address,uint256)", "standard"),
    "0x23b872dd": ("transferFrom(address,address,uint256)", "standard"),
    "0x40c10f19": ("mint(address,uint256)", "privilege_mint"),
    "0x8456cb59": ("pause()", "privilege_pause"),
    "0x3f4ba83a": ("unpause()", "privilege_pause"),
    "0xf2fde38b": ("transferOwnership(address)", "admin"),
    "0x715018a6": ("renounceOwnership()", "admin"),
    "0xe4997dc5": ("addBlackList(address)", "privilege_blacklist"),
    "0x0ecb93c0": ("addBlacklist(address)", "privilege_blacklist"),
    "0xac9650d8": ("multicall(bytes[])", "router_drainer_vector"),
    "0x3659cfe6": ("upgradeTo(address)", "proxy_upgrade"),
    "0x4f1ef286": ("upgradeToAndCall(address,bytes)", "proxy_upgrade"),
}

_CHAIN_RPC_SLUG = {
    "1": "eth-mainnet",
    "10": "opt-mainnet",
    "137": "polygon-mainnet",
    "8453": "base-mainnet",
    "42161": "arb-mainnet",
}


def analyze_evm_bytecode(bytecode_hex: str) -> Dict[str, Any]:
    """
    Disassemble EVM runtime bytecode respecting PUSH1..PUSH32 immediate operands
    so constant data is never misclassified as executable opcodes.
    """
    raw = (bytecode_hex or "").strip().lower()
    if raw.startswith("0x"):
        raw = raw[2:]
    if not raw or len(raw) % 2 != 0:
        return {
            "executed": False,
            "byte_length": 0,
            "bytecode_sha256": None,
            "selectors": [],
            "dangerous_opcodes": {},
            "findings": [],
        }

    try:
        data = bytes.fromhex(raw)
    except ValueError:
        return {
            "executed": False,
            "byte_length": 0,
            "bytecode_sha256": None,
            "selectors": [],
            "dangerous_opcodes": {},
            "findings": [],
        }

    bytecode_sha256 = hashlib.sha256(data).hexdigest()
    counts = {"SELFDESTRUCT": 0, "DELEGATECALL": 0, "CREATE2": 0, "ORIGIN": 0, "CALL": 0, "SSTORE": 0}
    selectors_seen: Dict[str, Dict[str, str]] = {}

    i = 0
    n = len(data)
    while i < n:
        op = data[i]
        if 0x60 <= op <= 0x7F:
            push_len = op - 0x5F
            if op == 0x63 and i + 4 < n:
                # 4-byte PUSH4 candidate for Solidity dispatcher selector
                sel = "0x" + data[i + 1 : i + 5].hex()
                if sel in KNOWN_SELECTORS and sel not in selectors_seen:
                    sig, tag = KNOWN_SELECTORS[sel]
                    selectors_seen[sel] = {"selector": sel, "signature": sig, "category": tag}
            i += 1 + push_len
            continue

        if op == 0xFF:
            counts["SELFDESTRUCT"] += 1
        elif op == 0xF4:
            counts["DELEGATECALL"] += 1
        elif op == 0xF5:
            counts["CREATE2"] += 1
        elif op == 0x32:
            counts["ORIGIN"] += 1
        elif op == 0xF1:
            counts["CALL"] += 1
        elif op == 0x55:
            counts["SSTORE"] += 1
        i += 1

    findings: List[Dict[str, str]] = []
    if counts["SELFDESTRUCT"] > 0:
        findings.append({
            "name": "Bytecode: SELFDESTRUCT Opcode Present (L3)",
            "severity": "High",
            "layer": "L3_bytecode",
            "description": f"Disassembly found {counts['SELFDESTRUCT']} reachable SELFDESTRUCT instruction(s) in runtime bytecode.",
        })
    if counts["DELEGATECALL"] > 0:
        findings.append({
            "name": "Bytecode: DELEGATECALL Instruction (L3)",
            "severity": "Medium",
            "layer": "L3_bytecode",
            "description": f"Disassembly found {counts['DELEGATECALL']} DELEGATECALL opcode(s) (proxy forwarding or external code execution).",
        })
    if counts["ORIGIN"] > 0:
        findings.append({
            "name": "Bytecode: tx.origin (ORIGIN) Opcode (L3)",
            "severity": "High",
            "layer": "L3_bytecode",
            "description": f"Disassembly found {counts['ORIGIN']} ORIGIN (0x32) opcode(s), vulnerable to phishing call-forwarding.",
        })
    if counts["CREATE2"] > 0:
        findings.append({
            "name": "Bytecode: CREATE2 Deterministic Deployment (L3)",
            "severity": "Info",
            "layer": "L3_bytecode",
            "description": f"Detected {counts['CREATE2']} CREATE2 opcode(s), sometimes used by vanity/metamorphic drainer factories.",
        })

    return {
        "executed": True,
        "layer": "L3",
        "byte_length": n,
        "bytecode_sha256": bytecode_sha256,
        "selectors": list(selectors_seen.values()),
        "dangerous_opcodes": counts,
        "findings": findings,
    }


async def fetch_sourcify_verification(address: str, chain_id: str = "1") -> Dict[str, Any]:
    """Layer L0: Query public Sourcify repository for exact/partial verified match."""
    url = f"https://sourcify.dev/server/v2/contract/{chain_id}/{address}"
    data = await http_manager.get_json(url, provider="default", timeout=6.0, retries=0)
    if isinstance(data, dict) and data.get("match"):
        return {"verified": True, "match": data.get("match"), "source": "sourcify_v2"}
    return {"verified": False, "match": None, "source": "sourcify_v2"}


async def inspect_proxy_slots(address: str, chain_id: str = "1") -> Dict[str, Any]:
    """Layer L6: Inspect EIP-1967 implementation, admin, and beacon slots via Alchemy JSON-RPC."""
    key = get_alchemy_key()
    slug = _CHAIN_RPC_SLUG.get(str(chain_id))
    if not key or not slug:
        return {"executed": False, "is_proxy": False}

    rpc_url = f"https://{slug}.g.alchemy.com/v2/{key}"

    async def _slot(slot_hex: str) -> Optional[str]:
        resp = await http_manager.post_json(
            rpc_url,
            provider="default",
            json_body={"jsonrpc": "2.0", "method": "eth_getStorageAt", "params": [address, slot_hex, "latest"], "id": 1},
            timeout=6.0,
            retries=0,
        )
        if resp is not None and resp.status_code == 200:
            res = (resp.json() or {}).get("result") or ""
            if isinstance(res, str) and len(res) == 66 and int(res, 16) != 0:
                return "0x" + res[-40:].lower()
        return None

    impl = await _slot(EIP1967_IMPL_SLOT)
    admin = await _slot(EIP1967_ADMIN_SLOT)
    beacon = await _slot(EIP1967_BEACON_SLOT)
    code_resp = await http_manager.post_json(
        rpc_url,
        provider="default",
        json_body={"jsonrpc": "2.0", "method": "eth_getCode", "params": [address, "latest"], "id": 2},
        timeout=6.0,
        retries=0,
    )
    runtime_code = (code_resp.json() or {}).get("result") if (code_resp is not None and code_resp.status_code == 200) else ""

    return {
        "executed": True,
        "layer": "L6",
        "is_proxy": bool(impl or beacon),
        "implementation": impl,
        "admin": admin,
        "beacon": beacon,
        "runtime_bytecode": runtime_code or "",
    }
