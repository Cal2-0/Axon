"""
Centralized configuration and API key pool management for AXON.
"""
import logging
import os
from functools import lru_cache
from typing import List


def configure_logging() -> None:
    """Configure structured logging once across the backend."""
    level_name = os.getenv("LOG_LEVEL", "INFO").upper()
    level = getattr(logging, level_name, logging.INFO)
    logging.basicConfig(
        level=level,
        format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
        datefmt="%Y-%m-%dT%H:%M:%SZ",
    )


def is_demo_mode() -> bool:
    """Return True only when AXON_DEMO_MODE is explicitly enabled."""
    return os.getenv("AXON_DEMO_MODE", "false").strip().lower() == "true"


def get_etherscan_keys() -> List[str]:
    """Return configured Etherscan API keys."""
    keys = [
        os.getenv("ETHERSCAN_API_KEY", "").strip(),
        os.getenv("ETHERSCAN_API_KEY_2", "").strip(),
    ]
    return [k for k in keys if k]


def get_alchemy_key() -> str:
    return os.getenv("ALCHEMY_API_KEY", "").strip()


def get_helius_key() -> str:
    return os.getenv("HELIUS_API_KEY", "").strip()


def get_trongrid_key() -> str:
    return os.getenv("TRONGRID_API_KEY", "").strip()


def get_coingecko_key() -> str:
    return os.getenv("COINGECKO_API_KEY", "").strip()


def get_github_token() -> str:
    return os.getenv("GITHUB_TOKEN", "").strip()


def get_groq_keys() -> List[str]:
    """Return all configured Groq API keys (supports comma-separated, numbered, or underscored vars)."""
    keys: List[str] = []
    for var in (
        "GROQ_API_KEYS",
        "GROQ_API_KEY",
        "GROQ_API_KEY1",
        "GROQ_API_KEY2",
        "GROQ_API_KEY3",
        "GROQ_API_KEY_1",
        "GROQ_API_KEY_2",
        "GROQ_API_KEY_3",
    ):
        val = os.getenv(var, "").strip()
        if val:
            for item in val.split(","):
                cleaned = item.strip()
                if cleaned and cleaned not in keys:
                    keys.append(cleaned)
    return keys


def get_openrouter_key() -> str:
    return os.getenv("OPENROUTER_API_KEY", "").strip()


def get_xai_key() -> str:
    return os.getenv("XAI_API_KEY", "").strip()


def get_bitquery_key() -> str:
    return (
        os.getenv("BITQUERY_API_KEY", "").strip()
        or os.getenv("BITQUERY_OAUTH_TOKEN", "").strip()
    )


def get_bitquery_oauth_creds() -> tuple[str, str]:
    """Return (BITQUERY_CLIENT_ID, BITQUERY_CLIENT_SECRET) for OAuth2 v2 token exchange."""
    return (
        os.getenv("BITQUERY_CLIENT_ID", "").strip(),
        os.getenv("BITQUERY_CLIENT_SECRET", "").strip(),
    )


def get_jwt_secret() -> str:
    return os.getenv("AXON_JWT_SECRET", "").strip()


def get_oidc_config() -> dict:
    return {
        "issuer": os.getenv("OIDC_ISSUER", "").strip(),
        "client_id": os.getenv("OIDC_CLIENT_ID", "").strip(),
        "jwks_url": os.getenv("OIDC_JWKS_URL", "").strip(),
        "audience": os.getenv("OIDC_AUDIENCE", "").strip(),
    }


def get_redis_url() -> str:
    return os.getenv("REDIS_URL", "").strip()


def get_tsa_url() -> str:
    return os.getenv("AXON_TSA_URL", "https://freetsa.org/tsr").strip()


@lru_cache(maxsize=1)
def get_axon_api_key() -> str:
    return os.getenv("AXON_API_KEY", "").strip()
