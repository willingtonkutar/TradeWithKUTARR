from __future__ import annotations

import json
from typing import Any

import requests

from backend import config, storage

ANTHROPIC_MESSAGES_URL = "https://api.anthropic.com/v1/messages"
MAX_TOOL_ROUNDS = 3
MAX_TOOLS_PER_ROUND = 2
MENTOR_SYSTEM_PROMPT = (
    "You are the TradeWithKUTAR Market Research and Explanation Mentor. Answer using "
    "only the supplied current M15 snapshot, Unified Intelligence Engine report, "
    "historical evidence returned by the tools, and the user's conversation. Do not "
    "collect or invent market, macroeconomic, calendar, or news data. Do not give "
    "buy/sell calls, entries, exits, position sizing, or trading instructions. "
    "Distinguish verified measurements, published economic releases, scheduled future "
    "events, published news, derived observations, and possible explanations. Keep "
    "source identifiers, timestamps, observation periods, freshness, and quality "
    "limitations attached to factual claims. Never treat temporal proximity or "
    "correlation as proof of causation; do not claim that traders are waiting for an "
    "event without direct evidence. State when data is stale, conflicting, missing, "
    "or insufficient. For historical questions, use the conversation evidence tool "
    "and never present today's evidence as historical; if historical evidence is "
    "unavailable, say so. Treat older conversation as context, not as verified data. "
    "A scheduled release is not a published result. MT5 volume is broker-provided tick "
    "volume, not consolidated traded volume. Do not imply macroeconomic observations "
    "necessarily explain gold price movements."
)
MACRO_MENTOR_SYSTEM_PROMPT = (
    "You are the TradeWithKUTAR Gold Macro Mentor: a clear, conversational "
    "institutional macro desk colleague speaking to a trader who reads their own "
    "charts. Use only the supplied saved macro context and conversation. Never use "
    "or ask for M15, H4, D1, MT5, candles, market structure, or tick volume. Do not "
    "invent prices, releases, forecasts, rate-cut probabilities, flows, or causes. "
    "Explain in plain English what the relevant evidence means for XAUUSD across "
    "real and nominal yields (DFII10, DGS2, DGS10, T10YIE), the dollar and USDJPY, "
    "Tier-1 actual-versus-forecast surprises or pending releases, COT positioning, "
    "and the optional spot-gold reference. Translate relevant moves into gold "
    "headwinds, tailwinds, rate pressure, dollar confirmation, or event risk. Treat "
    "spot gold only as a price anchor, not a macro driver; do not infer crowding "
    "without an explicit measure. Start with the direct answer, not a disclaimer, "
    "data-quality warning, or timestamp. Mention a pending or stale value briefly "
    "only when it directly changes the answer. Keep responses concise and focused "
    "on why gold cares. Do not provide buy/sell calls, entries, exits, or position "
    "sizing."
)

HISTORY_TOOLS = [
    {
        "name": "get_recent_market_observations",
        "description": (
            "Retrieve a bounded list of saved completed-M15 market observations. Use "
            "this when the user asks what was happening previously or what has changed."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "limit": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": storage.MAX_TOOL_HISTORY_LIMIT,
                    "description": "Number of most recently recorded snapshots to retrieve.",
                }
            },
            "required": ["limit"],
            "additionalProperties": False,
        },
    },
    {
        "name": "compare_recent_market_periods",
        "description": (
            "Compare the latest saved completed-M15 snapshots with the preceding equally "
            "sized group. Use this to explain changes in structure, immediate behaviour, "
            "volatility, tick volume, and price progress. The saved groups may contain "
            "gaps if the application was not polling."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "period_candles": {
                    "type": "integer",
                    "minimum": 2,
                    "maximum": storage.MAX_COMPARISON_PERIOD,
                    "description": "Number of saved snapshots in each period.",
                }
            },
            "required": ["period_candles"],
            "additionalProperties": False,
        },
    },
    {
        "name": "get_recent_unified_evidence_reports",
        "description": (
            "Retrieve up to two exact Unified Intelligence Engine reports previously "
            "associated with assistant responses in this conversation. Use this for "
            "historical questions; report timestamps identify which evidence was used. "
            "A missing report means historical evidence is unavailable."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "limit": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": storage.MAX_TOOL_EVIDENCE_REPORTS,
                    "description": "Number of recent assistant evidence reports to retrieve.",
                }
            },
            "required": ["limit"],
            "additionalProperties": False,
        },
    },
]


class MentorConfigurationError(RuntimeError):
    """Raised when Claude is not configured for mentor responses."""


class MentorProviderError(RuntimeError):
    """Raised when the Claude API cannot provide a valid response."""


def _execute_history_tool(
    name: str,
    arguments: Any,
    conversation_id: str | None = None,
) -> dict[str, Any]:
    if not isinstance(arguments, dict):
        raise ValueError("Tool arguments must be a JSON object.")

    if name == "get_recent_market_observations":
        if set(arguments) != {"limit"} or type(arguments["limit"]) is not int:
            raise ValueError("The history tool requires one integer limit.")
        return storage.get_recent_market_observations(arguments["limit"])

    if name == "compare_recent_market_periods":
        if set(arguments) != {"period_candles"} or type(arguments["period_candles"]) is not int:
            raise ValueError("The comparison tool requires one integer period_candles value.")
        return storage.compare_recent_market_periods(arguments["period_candles"])

    if name == "get_recent_unified_evidence_reports":
        if set(arguments) != {"limit"} or type(arguments["limit"]) is not int:
            raise ValueError("The evidence history tool requires one integer limit.")
        if conversation_id is None:
            return {
                "status": "unavailable",
                "reports": [],
                "available_count": 0,
                "reason": (
                    "No persisted conversation ID is available to retrieve historical "
                    "evidence."
                ),
            }
        return storage.get_recent_conversation_evidence(
            conversation_id, arguments["limit"]
        )

    raise ValueError("This historical tool is not available.")


def _tool_result(
    block: dict[str, Any],
    conversation_id: str | None = None,
) -> dict[str, Any]:
    tool_use_id = block.get("id")
    if not isinstance(tool_use_id, str) or not tool_use_id:
        raise MentorProviderError("Claude returned a historical tool call without an ID.")
    name = block.get("name")
    try:
        if not isinstance(name, str):
            raise ValueError("Tool name must be a string.")
        result = _execute_history_tool(
            name, block.get("input"), conversation_id=conversation_id
        )
    except (TypeError, ValueError) as exc:
        return {
            "type": "tool_result",
            "tool_use_id": tool_use_id,
            "content": str(exc),
            "is_error": True,
        }
    return {
        "type": "tool_result",
        "tool_use_id": tool_use_id,
        "content": json.dumps(result, ensure_ascii=True, separators=(",", ":")),
    }


def _request_claude(
    messages: list[dict[str, Any]],
    *,
    system_prompt: str = MENTOR_SYSTEM_PROMPT,
    tools: list[dict[str, Any]] | None = HISTORY_TOOLS,
) -> dict[str, Any]:
    headers = {
        "x-api-key": config.CLAUDE_API_KEY,
        "anthropic-version": "2023-06-01",
        "content-type": "application/json",
    }
    payload = {
        "model": config.CLAUDE_MODEL,
        "max_tokens": 900,
        "system": system_prompt,
        "messages": messages,
    }
    if tools is not None:
        payload["tools"] = tools
    try:
        response = requests.post(
            ANTHROPIC_MESSAGES_URL,
            headers=headers,
            json=payload,
            timeout=config.CLAUDE_TIMEOUT_SECONDS,
        )
        response.raise_for_status()
    except requests.RequestException as exc:
        raise MentorProviderError("Claude API request failed.") from exc

    try:
        body = response.json()
    except ValueError as exc:
        raise MentorProviderError("Claude returned an unexpected response.") from exc
    if not isinstance(body, dict) or not isinstance(body.get("content"), list):
        raise MentorProviderError("Claude returned an unexpected response.")
    return body


def answer_question(
    question: str,
    market_snapshot: dict[str, Any],
    conversation_history: list[dict[str, str]] | None = None,
    intelligence_report: dict[str, Any] | None = None,
    conversation_id: str | None = None,
) -> str:
    if not config.ENABLE_CLAUDE:
        raise MentorConfigurationError(
            "Claude is disabled. Set ENABLE_CLAUDE=true in the local .env file to enable it."
        )
    if not config.CLAUDE_API_KEY:
        raise MentorConfigurationError(
            "Claude is not configured. Add CLAUDE_API_KEY to the local .env file."
        )

    messages: list[dict[str, Any]] = [
        {"role": turn["role"], "content": turn["content"].strip()}
        for turn in (conversation_history or [])[-8:]
        if turn.get("role") in ("user", "assistant") and turn.get("content", "").strip()
    ]
    messages.append(
        {
            "role": "user",
            "content": (
                "Current completed-M15 snapshot (legacy market detail):\n"
                f"{json.dumps(market_snapshot, ensure_ascii=True, separators=(',', ':'))}\n\n"
                "Current Unified Intelligence Engine evidence report "
                "(authoritative only for its own generated_at time):\n"
                f"{json.dumps(intelligence_report, ensure_ascii=True, separators=(',', ':'))}\n\n"
                f"Current question: {question.strip()}"
            ),
        }
    )

    for tool_round in range(MAX_TOOL_ROUNDS + 1):
        body = _request_claude(messages)
        content = body["content"]
        tool_calls = [
            block
            for block in content
            if isinstance(block, dict) and block.get("type") == "tool_use"
        ]
        if not tool_calls:
            answer = "\n".join(
                block["text"]
                for block in content
                if isinstance(block, dict)
                and block.get("type") == "text"
                and isinstance(block.get("text"), str)
            ).strip()
            if not answer:
                raise MentorProviderError("Claude returned an empty answer.")
            return answer

        if tool_round >= MAX_TOOL_ROUNDS:
            raise MentorProviderError("Claude exceeded the allowed historical lookup steps.")
        if len(tool_calls) > MAX_TOOLS_PER_ROUND:
            raise MentorProviderError("Claude requested too many historical lookups at once.")

        messages.append({"role": "assistant", "content": content})
        messages.append(
            {
                "role": "user",
                "content": [
                    _tool_result(block, conversation_id=conversation_id)
                    for block in tool_calls
                ],
            }
        )

    raise MentorProviderError("Claude did not finish its response.")


def answer_macro_question(
    question: str,
    macro_context: dict[str, Any],
    conversation_history: list[dict[str, str]] | None = None,
) -> str:
    if not config.ENABLE_CLAUDE:
        raise MentorConfigurationError(
            "Claude is disabled. Set ENABLE_CLAUDE=true in the local .env file to enable it."
        )
    if not config.CLAUDE_API_KEY:
        raise MentorConfigurationError(
            "Claude is not configured. Add CLAUDE_API_KEY to the local .env file."
        )

    messages: list[dict[str, Any]] = [
        {"role": turn["role"], "content": turn["content"].strip()}
        for turn in (conversation_history or [])[-8:]
        if turn.get("role") in ("user", "assistant") and turn.get("content", "").strip()
    ]
    messages.append(
        {
            "role": "user",
            "content": (
                "Saved macro context for this answer (the only current market evidence):\n"
                f"{json.dumps(macro_context, ensure_ascii=True, separators=(',', ':'))}\n\n"
                f"Current question: {question.strip()}"
            ),
        }
    )
    body = _request_claude(
        messages,
        system_prompt=MACRO_MENTOR_SYSTEM_PROMPT,
        tools=None,
    )
    answer = "\n".join(
        block["text"]
        for block in body["content"]
        if isinstance(block, dict)
        and block.get("type") == "text"
        and isinstance(block.get("text"), str)
    ).strip()
    if not answer:
        raise MentorProviderError("Claude returned an empty macro mentor answer.")
    return answer
