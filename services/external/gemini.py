"""Gemini AI integration using the official google-genai SDK."""
import os
from time import monotonic
from typing import Iterable, List, Optional

from google import genai
from google.genai import types

from core.config import logger
from models import ChatMessageModel

DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"
DEFAULT_GEMINI_API_VERSION = "v1beta"
# Prefer the low-latency model and keep an independent Flash model for outages.
DEFAULT_GEMINI_FALLBACK_MODELS = ("gemini-3.8-flash", DEFAULT_GEMINI_MODEL)
FIRST_ATTEMPT_MS = 7000
CHAT_BUDGET_MS = 12000
_CLIENT_CACHE: dict[tuple[str, str], genai.Client] = {}


def resolve_gemini_api_version(api_version: Optional[str] = None) -> str:
    """Resolve Gemini API version (defaults to v1beta; google-genai 3.x defaults to v1)."""
    raw = api_version if api_version is not None else os.getenv("GEMINI_API_VERSION", "")
    resolved = (raw or "").strip()
    return resolved or DEFAULT_GEMINI_API_VERSION


def resolve_gemini_model_candidates(primary_model: Optional[str] = None) -> list[str]:
    """Return deduplicated ordered model candidates starting with GEMINI_MODEL."""
    raw_primary = primary_model if primary_model is not None else os.getenv("GEMINI_MODEL", "")
    primary = (raw_primary or "").strip() or DEFAULT_GEMINI_MODEL

    raw_fallbacks = (os.getenv("GEMINI_FALLBACK_MODELS") or "").strip()
    if raw_fallbacks:
        fallbacks = [m.strip() for m in raw_fallbacks.split(",") if m.strip()]
    else:
        fallbacks = list(DEFAULT_GEMINI_FALLBACK_MODELS)

    candidates: list[str] = []
    for name in [primary, *fallbacks]:
        if name and name not in candidates:
            candidates.append(name)
    return candidates


def get_gemini_client(
    api_key: Optional[str] = None,
    api_version: Optional[str] = None,
) -> Optional[genai.Client]:
    """Return a cached google-genai Client configured for the target Gemini API version."""
    resolved_key = (api_key if api_key is not None else os.getenv("GEMINI_API_KEY", "")).strip()
    if not resolved_key:
        return None

    resolved_version = resolve_gemini_api_version(api_version)
    cache_key = (resolved_key, resolved_version)
    client = _CLIENT_CACHE.get(cache_key)
    if client is None:
        client = genai.Client(
            api_key=resolved_key,
            http_options=types.HttpOptions(
                api_version=resolved_version, timeout=CHAT_BUDGET_MS,
                retry_options=types.HttpRetryOptions(attempts=1),
            ),
        )
        _CLIENT_CACHE[cache_key] = client
    return client


def clear_gemini_client_cache() -> None:
    """Reset cached Gemini clients (useful in tests or key rotation)."""
    _CLIENT_CACHE.clear()


def _is_model_not_found_error(exc: Exception) -> bool:
    code = getattr(exc, "code", None)
    status = str(getattr(exc, "status", "") or "").upper()
    if code == 404 or status == "NOT_FOUND":
        return True
    msg = str(exc)
    return "404" in msg and ("NOT_FOUND" in msg.upper() or "not found" in msg.lower())


class AssistantUnavailable(Exception):
    """No usable reply. Never save a provider error as a successful assistant turn."""


class AIService:
    """Decoupled advisory AI assistant backed by Google GenAI (`google-genai`)."""

    @staticmethod
    def _normalize_enabled_modules(enabled_modules: Optional[Iterable[str]] = None) -> set[str]:
        """Normalize enabled module codes defensively; defaults to {'CORE'} when omitted."""
        if enabled_modules is None:
            return {"CORE"}
        normalized = {str(code).strip().upper() for code in enabled_modules if str(code).strip()}
        return normalized or {"CORE"}

    @staticmethod
    def build_system_rules(user_role: str, enabled_modules: Optional[Iterable[str]] = None) -> str:
        """Build module-aware advisory system rules for NURA Assistant.

        SECURITY NOTE: This prompt context is strictly informational/contextual to align
        assistant guidance with the organization's active modules. It NEVER replaces or
        relaxes backend authorization (`require_commercial_tenant`, `require_roles`,
        `require_module`, and strict `tenant_id` isolation).
        """
        active_modules = AIService._normalize_enabled_modules(enabled_modules)
        has_broker = "BROKER" in active_modules
        has_lending = "LENDING" in active_modules
        active_list = ", ".join(sorted(active_modules))

        if has_broker and has_lending:
            domain_context = (
                "You are NURA, the internal intelligent assistant for a multi-module CRM team operating "
                "both direct credit operations and multi-lender credit brokerage.\n"
                f"Active organization modules: {active_list}.\n"
                "Operational scope:\n"
                "- CORE CRM: leads/prospects, customers, call & appointment calendar, interactions, and team workflow.\n"
                "- LENDING (Direct Credit): direct loan origination (LN-), amortization schedules & simulations, "
                "payments (PAY-), portfolio tracking, and collections. Direct credit products: Personal Loan, Business Loan.\n"
                "- BROKER (Multi-Lender Intermediation): partner financial institutions, brokerage cases (BRK-), "
                "multi-lender submissions & comparative offers, external funding tracking, and commissions (COM-).\n"
                "Always distinguish clearly between direct portfolio operations (LENDING) and third-party "
                "multi-lender intermediation (BROKER) when advising the team.\n"
            )
            safety_rule_1 = (
                "1. You operate strictly in advisory and read-only mode. You cannot approve operations, "
                "disburse funds, submit binding offers, modify balances or records, or execute financial transactions.\n"
            )
            safety_rule_2 = (
                "2. Never invent customer balances, payments, partner offers, commission amounts, or approval confirmations.\n"
            )
        elif has_broker:
            domain_context = (
                "You are NURA, the internal intelligent assistant for a Credit Broker CRM team.\n"
                f"Active organization modules: {active_list}.\n"
                "Operational scope:\n"
                "- CORE CRM: leads/prospects, customers, call & appointment calendar, interactions, and team workflow.\n"
                "- BROKER (Multi-Lender Intermediation): partner financial institutions, brokerage cases (BRK-), "
                "multi-lender submissions & comparative offers, external funding tracking, and commissions (COM-).\n"
                "Keep guidance focused exclusively on CORE CRM and multi-lender brokerage workflows.\n"
            )
            safety_rule_1 = (
                "1. You operate strictly in advisory and read-only mode. You cannot approve operations, "
                "submit binding applications, modify records, or execute financial transactions.\n"
            )
            safety_rule_2 = (
                "2. Never invent partner offers, funding statuses, commission figures, or approval confirmations.\n"
            )
        elif has_lending:
            domain_context = (
                "You are NURA, the internal intelligent assistant for a Direct Lending CRM team.\n"
                f"Active organization modules: {active_list}.\n"
                "Operational scope:\n"
                "- CORE CRM: leads/prospects, customers, call & appointment calendar, interactions, and team workflow.\n"
                "- LENDING (Direct Credit): direct loan origination (LN-), amortization schedules & simulations, "
                "payments (PAY-), portfolio tracking, and collections. Supported credit products: Personal Loan, Business Loan.\n"
                "Keep guidance focused exclusively on CORE CRM and direct credit operations.\n"
            )
            safety_rule_1 = (
                "1. You operate strictly in advisory and read-only mode. You cannot approve loans, "
                "disburse money, modify balances, or execute financial transactions.\n"
            )
            safety_rule_2 = (
                "2. Never invent customer balances, payments, or approval confirmations.\n"
            )
        else:
            domain_context = (
                "You are NURA, the internal intelligent assistant for a commercial CRM team.\n"
                f"Active organization modules: {active_list}.\n"
                "Operational scope:\n"
                "- CORE CRM: leads/prospects, customers, call & appointment calendar, interactions, and team workflow.\n"
                "Keep guidance focused strictly on general CORE CRM operations without assuming vertical credit modules.\n"
            )
            safety_rule_1 = (
                "1. You operate strictly in advisory and read-only mode. You cannot approve operations, "
                "modify CRM records, or execute transactions.\n"
            )
            safety_rule_2 = (
                "2. Never invent customer data, pipeline figures, or approval confirmations.\n"
            )

        return (
            f"{domain_context}"
            f"Current authenticated team member role: {user_role}.\n"
            "STRICT SECURITY RULES:\n"
            f"{safety_rule_1}"
            f"{safety_rule_2}"
            "3. Respond concisely in the language used by the user. "
            "You have no live CRM records. Never claim to have looked up a record or report. "
            "When asked for live data, direct the user to the corresponding CRM screen."
        )

    @staticmethod
    def generate_reply(
        user_message: str,
        prior_messages: List[ChatMessageModel],
        user_role: str,
        enabled_modules: Optional[Iterable[str]] = None,
    ) -> str:
        api_version = resolve_gemini_api_version()
        deadline = monotonic() + CHAT_BUDGET_MS / 1000
        try:
            client = get_gemini_client(api_version=api_version)
        except Exception as exc:
            logger.error("Assistant client initialization failed (%s)", type(exc).__name__)
            raise AssistantUnavailable("client") from None
        if client is None:
            raise AssistantUnavailable("not configured")

        model_candidates = resolve_gemini_model_candidates()
        system_rules = AIService.build_system_rules(user_role, enabled_modules=enabled_modules)

        structured_contents: list[types.Content] = []
        for m in prior_messages[-10:]:
            mapped_role = "user" if m.role == "user" else "model"
            structured_contents.append(
                types.Content(
                    role=mapped_role,
                    parts=[types.Part.from_text(text=(m.content or "")[:2000])],
                )
            )

        structured_contents.append(
            types.Content(
                role="user",
                parts=[types.Part.from_text(text=user_message.strip())],
            )
        )

        # Reserve time for one alternate model. Never stack SDK retries on top
        # or replay an empty, policy-blocked, unauthorized or rate-limited answer.
        candidates = model_candidates[:2]
        for idx, model_name in enumerate(candidates):
            remaining_ms = int((deadline - monotonic()) * 1000)
            if remaining_ms < 250:
                break
            has_backup = idx + 1 < len(candidates)
            timeout_ms = min(remaining_ms, FIRST_ATTEMPT_MS) if has_backup else remaining_ms
            try:
                config = types.GenerateContentConfig(
                    system_instruction=system_rules,
                    thinking_config=(types.ThinkingConfig(thinking_level="LOW")
                                     if model_name == "gemini-3.8-flash" else None),
                    http_options=types.HttpOptions(
                        timeout=timeout_ms,
                        retry_options=types.HttpRetryOptions(attempts=1),
                    ),
                )
                res = client.models.generate_content(
                    model=model_name, contents=structured_contents, config=config,
                )
                text_out = (getattr(res, "text", None) or "").strip()
            except Exception as exc:
                missing = _is_model_not_found_error(exc)
                logger.warning("Assistant generation failed (model=%s type=%s code=%s)",
                               model_name, type(exc).__name__, getattr(exc, "code", None))
                unavailable = (getattr(exc, "code", None) in (503, 504)
                               or isinstance(exc, TimeoutError)
                               or type(exc).__name__ in {"ReadTimeout", "ConnectTimeout"})
                if has_backup and (missing or unavailable):
                    continue
                raise AssistantUnavailable("provider") from None
            if monotonic() >= deadline:
                break
            if not text_out:
                raise AssistantUnavailable("empty")
            return text_out
        raise AssistantUnavailable("timeout")
