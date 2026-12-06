"""
Axon Backend — OSINT Mentions & ENS Scraper
"""
import asyncio
import logging
import time
import warnings
from typing import Any, Dict, List

from duckduckgo_search import DDGS

from core.config import get_github_token
from core.http_client import http_manager

warnings.filterwarnings("ignore", category=RuntimeWarning, module="duckduckgo_search")
logger = logging.getLogger("axon.osint")


async def search_reddit(address: str) -> List[Dict[str, Any]]:
    """Search Reddit for mentions of the address using standard JSON search."""
    results: List[Dict[str, Any]] = []
    try:
        url = f"https://www.reddit.com/search.json?q={address}&sort=new"
        data = await http_manager.get_json(
            url,
            provider="default",
            headers={"User-Agent": "AxonForensics/2.1"},
            timeout=10.0,
            retries=1,
        )
        if isinstance(data, dict):
            for child in data.get("data", {}).get("children", [])[:5]:
                post = child.get("data", {})
                results.append(
                    {
                        "title": post.get("title", ""),
                        "subreddit": post.get("subreddit_name_prefixed", ""),
                        "url": f"https://reddit.com{post.get('permalink', '')}",
                        "upvotes": post.get("ups", 0),
                        "created_utc": post.get("created_utc", 0),
                    }
                )
    except Exception as exc:
        logger.warning("Reddit search failed for %s: %s", address, exc)
    return results


async def search_github(address: str) -> List[Dict[str, Any]]:
    """Search GitHub code/issues (uses GITHUB_TOKEN if configured to avoid 401/rate limit)."""
    results: List[Dict[str, Any]] = []
    token = get_github_token()
    headers = {
        "User-Agent": "AxonForensics/2.1",
        "Accept": "application/vnd.github.v3+json",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"

    try:
        # Code search requires auth; issue search works unauthenticated as fallback
        endpoint = (
            f"https://api.github.com/search/code?q={address}"
            if token
            else f"https://api.github.com/search/issues?q={address}"
        )
        data = await http_manager.get_json(endpoint, provider="github", headers=headers, timeout=10.0, retries=0)
        if isinstance(data, dict):
            for item in data.get("items", [])[:5]:
                repo_name = (item.get("repository") or {}).get("full_name") or item.get("repository_url", "").split("/repos/")[-1]
                results.append(
                    {
                        "repository": repo_name,
                        "file_name": item.get("name") or item.get("title", ""),
                        "url": item.get("html_url", ""),
                    }
                )
    except Exception as exc:
        logger.warning("GitHub search failed for %s: %s", address, exc)
    return results


async def search_ens(address: str) -> Dict[str, Any]:
    """Resolve ENS domain for address using ensideas public API."""
    if not (address or "").startswith("0x"):
        return {"name": None, "address": address, "displayName": None}
    try:
        url = f"https://api.ensideas.com/ens/resolve/{address}"
        data = await http_manager.get_json(url, provider="default", timeout=8.0, retries=1)
        if isinstance(data, dict):
            return {
                "name": data.get("name"),
                "address": data.get("address"),
                "displayName": data.get("displayName"),
            }
    except Exception as exc:
        logger.debug("ENS lookup failed for %s: %s", address, exc)
    return {"name": None, "address": address, "displayName": None}


def _sync_ddgs_search(query: str, max_results: int = 5) -> List[Dict[str, Any]]:
    results: List[Dict[str, Any]] = []
    try:
        with DDGS() as ddgs:
            for r in ddgs.text(query, max_results=max_results):
                results.append(
                    {
                        "title": r.get("title", ""),
                        "url": r.get("href", ""),
                        "snippet": r.get("body", ""),
                    }
                )
    except Exception as exc:
        logger.debug("DDGS search failed for %s: %s", query, exc)
    return results


async def search_web_mentions(address: str) -> Dict[str, List[Dict[str, Any]]]:
    """Use DuckDuckGo in thread executor to search Twitter/X and general web."""
    loop = asyncio.get_running_loop()
    twitter_query = f'"{address}" site:twitter.com OR site:x.com'
    general_query = f'"{address}" -site:twitter.com -site:x.com -site:reddit.com'

    try:
        twitter_results, general_results = await asyncio.wait_for(
            asyncio.gather(
                loop.run_in_executor(None, _sync_ddgs_search, twitter_query),
                loop.run_in_executor(None, _sync_ddgs_search, general_query),
            ),
            timeout=10.0,
        )
    except asyncio.TimeoutError:
        logger.warning("DDGS web search timed out for %s", address)
        twitter_results, general_results = [], []

    return {"twitter": twitter_results, "general_web": general_results}


async def run_osint_scan(address: str, chain: str = "Ethereum") -> Dict[str, Any]:
    """
    Run a full OSINT sweep for a given blockchain address.
    Returns structured data from Reddit, GitHub, ENS, Twitter, and General Web.
    """
    start_time = time.monotonic()
    reddit, github, ens, web = await asyncio.gather(
        search_reddit(address),
        search_github(address),
        search_ens(address),
        search_web_mentions(address),
        return_exceptions=True,
    )

    if isinstance(reddit, Exception):
        reddit = []
    if isinstance(github, Exception):
        github = []
    if isinstance(ens, Exception):
        ens = {"name": None, "address": address, "displayName": None}
    if isinstance(web, Exception):
        web = {"twitter": [], "general_web": []}

    summary = {
        "ens_name": ens.get("name"),
        "reddit_mentions": len(reddit),
        "github_mentions": len(github),
        "twitter_mentions": len(web.get("twitter", [])),
        "web_mentions": len(web.get("general_web", [])),
    }

    logger.info("OSINT scan complete for %s in %.2fs", address, time.monotonic() - start_time)

    return {
        "summary": summary,
        "details": {
            "ens": ens,
            "reddit": reddit,
            "github": github,
            "twitter": web.get("twitter", []),
            "general_web": web.get("general_web", []),
        },
    }
