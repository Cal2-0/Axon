"""
Axon Backend — Analytical Engine Analyst Module (v2.1 — Pooled Multi-Key + Adversarial Debate)

ARCHITECTURE:
  QUICK SCAN (bulk / quick depth):
    -> Single fast model (llama-3.1-8b-instant) -> JSON verdict (1 API call)

  DEEP SCAN (deep depth):
    -> Phase 1: Prosecution + Defense analyze the same L1-L5 evidence in parallel
    -> Phase 2: Chief Judge synthesizes both perspectives into final consensus verdict
    -> 3 API calls total
"""
import asyncio
import json
import logging
import random
from typing import Any, Dict, Optional

from core.config import get_groq_keys, get_openrouter_key, get_xai_key
from core.http_client import http_manager

logger = logging.getLogger("axon.ai_analyst")

MODELS: Dict[str, Dict[str, str]] = {
    "fast":        {"groq": "qwen/qwen3.8-27b",    "xai": "grok-3-mini", "openrouter": "meta-llama/llama-3.1-8b-instruct"},
    "smart":       {"groq": "openai/gpt-oss-120b", "xai": "grok-3-mini", "openrouter": "meta-llama/llama-3.3-70b-instruct"},
    "prosecution": {"groq": "openai/gpt-oss-120b", "xai": "grok-3-mini", "openrouter": "meta-llama/llama-3.3-70b-instruct"},
    "defense":     {"groq": "qwen/qwen3.8-27b",    "xai": "grok-3-mini", "openrouter": "meta-llama/llama-3.1-8b-instruct"},
    "judge":       {"groq": "openai/gpt-oss-120b", "xai": "grok-3-mini", "openrouter": "meta-llama/llama-3.3-70b-instruct"},
}

GROQ_API_URL = "https://api.groq.com/openai/v1/chat/completions"
XAI_API_URL = "https://api.x.ai/v1/chat/completions"
OPENROUTER_API_URL = "https://openrouter.ai/api/v1/chat/completions"


def _parse_json_content(raw_content: str) -> Dict[str, Any]:
    content = (raw_content or "").strip()
    if content.startswith("```json"):
        content = content[7:]
    elif content.startswith("```"):
        content = content[3:]
    if content.endswith("```"):
        content = content[:-3]
    content = content.strip()
    try:
        return json.loads(content)
    except json.JSONDecodeError:
        start = content.find("{")
        end = content.rfind("}")
        if start != -1 and end > start:
            return json.loads(content[start : end + 1])
        raise


async def _call_api(
    role: str,
    system_prompt: str,
    user_prompt: str,
    temperature: float = 0.2,
    max_tokens: int = 600,
) -> Dict[str, Any]:
    """
    Resilient LLM wrapper: rotates across all available Groq keys on 401/429/5xx,
    then falls back to OpenRouter. Never raises; returns structured unavailable payload.
    """
    fallback = {
        "hypothesis": "AI analysis unavailable.",
        "mitre_tag": "N/A",
        "verdict": "Manual verification required.",
        "ai_unavailable": True,
    }

    model_config = MODELS.get(role, MODELS["fast"])
    groq_model = model_config["groq"]
    or_model = model_config["openrouter"]

    groq_keys = list(get_groq_keys())
    if groq_keys:
        random.shuffle(groq_keys)
        for idx, groq_key in enumerate(groq_keys):
            headers = {
                "Authorization": f"Bearer {groq_key}",
                "Content-Type": "application/json",
            }
            effective_max_tokens = max(max_tokens, 1600) if groq_model.startswith("openai/gpt-oss") else max_tokens
            payload = {
                "model": groq_model,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                "temperature": temperature,
                "max_tokens": effective_max_tokens,
            }
            if not groq_model.startswith("openai/gpt-oss"):
                payload["response_format"] = {"type": "json_object"}
            try:
                resp = await http_manager.post_json(
                    GROQ_API_URL,
                    provider="groq",
                    headers=headers,
                    json_body=payload,
                    timeout=20.0,
                    retries=1,
                )
                if resp is not None and resp.status_code == 200:
                    data = resp.json()
                    content = data["choices"][0]["message"]["content"]
                    return _parse_json_content(content)
                status = resp.status_code if resp is not None else "no-response"
                logger.warning("Groq key #%d returned %s for role=%s", idx + 1, status, role)
            except Exception as exc:
                logger.warning("Groq key #%d failed for role=%s: %s", idx + 1, role, exc)

    xai_key = get_xai_key()
    if xai_key:
        xai_model = model_config.get("xai", "grok-3-mini")
        headers = {
            "Authorization": f"Bearer {xai_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": xai_model,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        try:
            resp = await http_manager.post_json(
                XAI_API_URL,
                provider="default",
                headers=headers,
                json_body=payload,
                timeout=22.0,
                retries=1,
            )
            if resp is not None and resp.status_code == 200:
                data = resp.json()
                content = data["choices"][0]["message"]["content"]
                return _parse_json_content(content)
            status = resp.status_code if resp is not None else "no-response"
            logger.warning("xAI returned %s for role=%s", status, role)
        except Exception as exc:
            logger.warning("xAI fallback failed for role=%s: %s", role, exc)

    or_key = get_openrouter_key()
    if or_key:
        headers = {
            "Authorization": f"Bearer {or_key}",
            "Content-Type": "application/json",
            "HTTP-Referer": "https://github.com/axon-forensics",
            "X-Title": "Axon Forensic Engine",
        }
        payload = {
            "model": or_model,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        try:
            resp = await http_manager.post_json(
                OPENROUTER_API_URL,
                provider="openrouter",
                headers=headers,
                json_body=payload,
                timeout=25.0,
                retries=1,
            )
            if resp is not None and resp.status_code == 200:
                data = resp.json()
                content = data["choices"][0]["message"]["content"]
                return _parse_json_content(content)
            status = resp.status_code if resp is not None else "no-response"
            logger.warning("OpenRouter returned %s for role=%s", status, role)
        except Exception as exc:
            logger.warning("OpenRouter fallback failed for role=%s: %s", role, exc)

    return fallback


async def generate_summary(prompt: str) -> Dict[str, Any]:
    """Single fast model verdict for quick scans, bulk triage, and case synthesis."""
    return await _call_api(
        role="fast",
        system_prompt=(
            "You are Axon AI, an elite cybersecurity forensic engine. "
            "You MUST strictly respond in valid JSON format with exactly these three keys: "
            "'hypothesis', 'mitre_tag', and 'verdict'. "
            "Do NOT wrap your response in markdown code blocks."
        ),
        user_prompt=prompt,
        temperature=0.2,
    )


async def generate_dual_quick_ratings(evidence_context: str, entity_type: str = "wallet") -> Dict[str, Any]:
    """Run Agent Alpha and Agent Beta in parallel for independent risk ratings."""
    agent_system = (
        "You are a blockchain forensic analyst. Given evidence from an on-chain investigation, "
        "provide your independent risk assessment. "
        "Respond ONLY in valid JSON with exactly these keys: "
        '{"rating": "CRITICAL or HIGH or MEDIUM or LOW", '
        '"confidence": 0-100, '
        '"one_liner": "One sentence summary of your assessment"}'
    )
    agent_prompt = (
        f"Analyze this {entity_type} evidence and provide your independent risk rating.\n\n"
        f"{evidence_context[:3000]}\n\nRespond with ONLY valid JSON."
    )

    alpha_result, beta_result = await asyncio.gather(
        _call_api("fast", agent_system, agent_prompt, temperature=0.2, max_tokens=200),
        _call_api("defense", agent_system, agent_prompt, temperature=0.3, max_tokens=200),
        return_exceptions=True,
    )

    def safe_agent(result: Any, model_name: str) -> Dict[str, Any]:
        if isinstance(result, Exception) or not isinstance(result, dict) or result.get("ai_unavailable"):
            return {"rating": "UNKNOWN", "confidence": 0, "one_liner": "Agent unavailable.", "model": model_name}
        return {
            "rating": result.get("rating", "UNKNOWN"),
            "confidence": result.get("confidence", 0),
            "one_liner": result.get("one_liner", result.get("verdict", "No assessment.")),
            "model": model_name,
        }

    return {
        "agentA": safe_agent(alpha_result, MODELS["fast"]["groq"]),
        "agentB": safe_agent(beta_result, MODELS["defense"]["groq"]),
    }


async def generate_dual_analysis(evidence_context: str, entity_type: str = "wallet") -> Dict[str, Any]:
    """Run the 2+1 adversarial dual-model pipeline (Prosecution + Defense -> Judge)."""
    prosecution_system = (
        "You are a PROSECUTION forensic blockchain analyst. "
        "Identify EVERY red flag, suspicious pattern, and potential evidence of illicit activity. "
        "Respond ONLY in valid JSON."
    )
    prosecution_prompt = (
        f"Analyze this {entity_type} from a PROSECUTION perspective.\n\n"
        f"{evidence_context[:3500]}\n\n"
        'Respond with ONLY valid JSON with exactly these keys:\n'
        '{"findings": "3-4 key prosecution findings as a single paragraph", '
        '"risk_assessment": "CRITICAL or HIGH or MEDIUM or LOW", '
        '"confidence": 0-100, '
        '"key_evidence": "The single most damning piece of evidence", '
        '"mitre_tag": "Most relevant MITRE ATT&CK technique tag"}'
    )

    defense_system = (
        "You are a DEFENSE forensic blockchain analyst. "
        "Identify EVERY legitimate explanation, mitigating factor, and evidence of benign activity. "
        "Respond ONLY in valid JSON."
    )
    defense_prompt = (
        f"Analyze this {entity_type} from a DEFENSE perspective.\n\n"
        f"{evidence_context[:3500]}\n\n"
        'Respond with ONLY valid JSON with exactly these keys:\n'
        '{"findings": "3-4 key defense findings as a single paragraph", '
        '"risk_assessment": "CRITICAL or HIGH or MEDIUM or LOW", '
        '"confidence": 0-100, '
        '"key_defense": "The single strongest argument for legitimacy", '
        '"mitre_tag": "Most relevant MITRE ATT&CK tag, or N/A if benign"}'
    )

    prosecution_result, defense_result = await asyncio.gather(
        _call_api("prosecution", prosecution_system, prosecution_prompt, temperature=0.3, max_tokens=500),
        _call_api("defense", defense_system, defense_prompt, temperature=0.3, max_tokens=500),
        return_exceptions=True,
    )

    if isinstance(prosecution_result, Exception) or not isinstance(prosecution_result, dict) or prosecution_result.get("ai_unavailable"):
        prosecution_result = {
            "findings": "Prosecution analysis unavailable.",
            "risk_assessment": "MEDIUM",
            "confidence": 30,
            "key_evidence": "N/A",
            "mitre_tag": "N/A",
        }
    if isinstance(defense_result, Exception) or not isinstance(defense_result, dict) or defense_result.get("ai_unavailable"):
        defense_result = {
            "findings": "Defense analysis unavailable.",
            "risk_assessment": "MEDIUM",
            "confidence": 30,
            "key_defense": "N/A",
            "mitre_tag": "N/A",
        }

    judge_system = (
        "You are the CHIEF FORENSIC JUDGE reviewing two independent analyst reports — "
        "one from a prosecution analyst and one from a defense analyst. "
        "Weigh both perspectives fairly and deliver a definitive verdict. Respond ONLY in valid JSON."
    )
    judge_prompt = (
        f"You are reviewing two independent forensic analyses of a blockchain {entity_type}.\n\n"
        f"PROSECUTION REPORT:\n{json.dumps(prosecution_result, indent=2)}\n\n"
        f"DEFENSE REPORT:\n{json.dumps(defense_result, indent=2)}\n\n"
        f"ORIGINAL ALGORITHMIC EVIDENCE:\n{evidence_context[:2500]}\n\n"
        'Respond with ONLY valid JSON with exactly these keys:\n'
        '{"hypothesis": "2-3 sentence forensic hypothesis incorporating both prosecution and defense perspectives.", '
        '"mitre_tag": "Most relevant MITRE ATT&CK technique tag based on the stronger case", '
        '"verdict": "One sentence definitive executive verdict.", '
        '"confidence": 0-100, '
        '"consensus_level": "UNANIMOUS if both agree, MAJORITY if judge sides with one, SPLIT if genuinely unclear", '
        '"judge_reasoning": "1-2 sentences explaining why you sided with prosecution or defense"}'
    )

    judge_result = await _call_api("judge", judge_system, judge_prompt, temperature=0.15, max_tokens=600)

    if judge_result.get("ai_unavailable") or judge_result.get("hypothesis", "").startswith("AI analysis unavailable"):
        judge_result = {
            "hypothesis": prosecution_result.get("findings", "Analysis inconclusive."),
            "mitre_tag": prosecution_result.get("mitre_tag", "N/A"),
            "verdict": f"Prosecution assessment: {prosecution_result.get('risk_assessment', 'MEDIUM')} risk. Judge model unavailable.",
            "confidence": prosecution_result.get("confidence", 50),
            "consensus_level": "FALLBACK",
            "judge_reasoning": "Judge model unavailable — defaulting to prosecution assessment.",
        }

    return {
        "hypothesis": judge_result.get("hypothesis", "Analysis complete."),
        "mitre_tag": judge_result.get("mitre_tag", "N/A"),
        "verdict": judge_result.get("verdict", "See detailed analysis."),
        "confidence": judge_result.get("confidence", 50),
        "consensus_level": judge_result.get("consensus_level", "UNKNOWN"),
        "judge_reasoning": judge_result.get("judge_reasoning", ""),
        "prosecution_summary": prosecution_result.get("findings", "No prosecution narrative provided."),
        "prosecution_risk": prosecution_result.get("risk_assessment", "MEDIUM"),
        "prosecution_evidence": prosecution_result.get("key_evidence", ""),
        "defense_summary": defense_result.get("findings", "No defense narrative provided."),
        "defense_risk": defense_result.get("risk_assessment", "MEDIUM"),
        "defense_argument": defense_result.get("key_defense", ""),
        "models_used": [MODELS["prosecution"]["groq"], MODELS["defense"]["groq"], MODELS["judge"]["groq"]],
        "engine_type": "dual_adversarial",
    }


async def generate_address_pattern_fallback(address: str) -> Optional[dict]:
    """AI pattern fallback after deterministic checksum validation fails."""
    system_prompt = (
        "You are AXON's Address Intelligence Engine. Deterministic validation FAILED on this address. "
        "Suggest the most likely address family based on prefix, length, and encoding. "
        "Never invent on-chain activity or claim checksum passed. Return ONLY JSON with keys: "
        "valid, family, possible_networks, address_type, encoding, checksum, length, prefix, supported, forensic_notes, confidence."
    )
    result = await _call_api(
        role="fast",
        system_prompt=system_prompt,
        user_prompt=f"Address to analyze (deterministic validation failed):\n{address}",
        temperature=0.1,
        max_tokens=400,
    )
    if not isinstance(result, dict) or result.get("ai_unavailable") or "family" not in result:
        return None
    if str(result.get("family", "")).lower() in ("unrecognized", "unknown", ""):
        return None
    result["confidence"] = "AI Assisted"
    return result


async def generate_coin_tiebreak_summary(candidates: list) -> str:
    """Write a 1-sentence factual summary of multi-chain activity."""
    system_prompt = (
        "Write 1-2 factual forensic sentences summarizing the active chains in JSON: "
        '{"summary": "..."}. Do not invent any chain, balance, or activity.'
    )
    result = await _call_api(
        role="smart",
        system_prompt=system_prompt,
        user_prompt=f"Evidence:\n- candidates: {json.dumps(candidates)}",
        temperature=0.1,
        max_tokens=150,
    )
    if not isinstance(result, dict) or "summary" not in result:
        return "Multiple active chains detected, but Analytical Engine summary generation failed."
    return result["summary"]


async def analyze_entity(prompt: str, depth: str = "quick", entity_type: str = "wallet") -> dict:
    """Route quick scans to single fast model and deep scans to 2+1 adversarial debate."""
    if depth == "deep":
        return await generate_dual_analysis(prompt, entity_type)
    return await generate_summary(prompt)
