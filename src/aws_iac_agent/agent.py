"""Provider-agnostic AWS IaC Terraform Agent powered by LiteLLM."""

from __future__ import annotations

import json
import os
from collections.abc import Callable
from typing import Any

import litellm

litellm.drop_params = True

from aws_iac_agent.prompts import SYSTEM_PROMPT
from aws_iac_agent.tools import OPENAI_TOOLS, TOOL_REGISTRY

DEFAULT_MODEL = "gemini/gemini-3.5-flash-lite"
LOCAL_PREFIXES = ("ollama/", "ollama_chat/", "lm_studio/", "vllm/")


def normalize_model_name(model: str | None) -> str:
    """Resolve and normalize model identifiers across providers for LiteLLM."""
    raw = (
        model
        or os.getenv("LLM_MODEL", "").strip()
        or os.getenv("GEMINI_MODEL", "").strip()
        or DEFAULT_MODEL
    ).strip()
    if "/" not in raw and raw.startswith("gemini-"):
        return f"gemini/{raw}"
    return raw


def _has_provider_credentials(model: str, api_key: str | None, api_base: str | None) -> bool:
    if api_key or api_base or model.startswith(LOCAL_PREFIXES):
        return True
    env_keys = (
        "LLM_API_KEY",
        "GEMINI_API_KEY",
        "OPENAI_API_KEY",
        "ANTHROPIC_API_KEY",
        "AZURE_API_KEY",
        "OPENROUTER_API_KEY",
        "GROQ_API_KEY",
        "MISTRAL_API_KEY",
        "AWS_ACCESS_KEY_ID",
    )
    return any(os.getenv(k, "").strip() for k in env_keys)


class AwsIacAgent:
    """Conversational AWS Cloud & IaC Engineer agent compatible with any LiteLLM-supported model."""

    def __init__(
        self,
        api_key: str | None = None,
        model: str | None = None,
        api_base: str | None = None,
        temperature: float = 0.2,
        max_tool_turns: int = 25,
        completion_fn: Callable[..., Any] | None = None,
    ) -> None:
        self.model = normalize_model_name(model)
        self.api_key = (api_key or os.getenv("LLM_API_KEY", "")).strip() or None
        self.api_base = (api_base or os.getenv("LLM_API_BASE", "")).strip() or None
        self.temperature = temperature
        self.max_tool_turns = max_tool_turns
        self.completion_fn = completion_fn or litellm.completion

        if completion_fn is None and not _has_provider_credentials(self.model, self.api_key, self.api_base):
            raise ValueError(
                "No LLM API key found. Set GEMINI_API_KEY, OPENAI_API_KEY, ANTHROPIC_API_KEY, "
                "or LLM_API_KEY in .env (or use a local ollama/ model)."
            )

        self.messages: list[dict[str, Any]] = []
        self.reset()

    def reset(self) -> None:
        """Start a fresh conversation while keeping the same model and tools."""
        self.messages = [{"role": "system", "content": SYSTEM_PROMPT}]

    def _call_model(self) -> Any:
        kwargs: dict[str, Any] = {
            "model": self.model,
            "messages": self.messages,
            "tools": OPENAI_TOOLS,
            "tool_choice": "auto",
            "temperature": self.temperature,
        }
        if self.api_key:
            kwargs["api_key"] = self.api_key
        if self.api_base:
            kwargs["api_base"] = self.api_base
        return self.completion_fn(**kwargs)

    def _execute_tool_call(self, tool_call: Any) -> dict[str, Any]:
        fn_obj = getattr(tool_call, "function", None) or tool_call["function"]
        name = getattr(fn_obj, "name", None) or fn_obj["name"]
        raw_args = getattr(fn_obj, "arguments", None) if hasattr(fn_obj, "arguments") else fn_obj.get("arguments", "{}")

        fn = TOOL_REGISTRY.get(name)
        if fn is None:
            return {"error": f"Unknown tool '{name}'."}

        try:
            args = json.loads(raw_args) if isinstance(raw_args, str) else (raw_args or {})
            if not isinstance(args, dict):
                return {"error": f"Tool '{name}' arguments must be a JSON object."}
            return fn(**args)
        except Exception as exc:
            return {"error": f"Tool '{name}' failed: {exc}"}

    def ask(self, prompt: str, output_dir: str | None = None) -> str:
        """Send a user requirement or follow-up message to the agent and return its response."""
        full_prompt = prompt.strip()
        if output_dir:
            full_prompt = (
                f"{full_prompt}\n\n"
                f"Write each generated Terraform file to `{output_dir}` using `write_terraform_file`."
            )

        self.messages.append({"role": "user", "content": full_prompt})

        for _ in range(self.max_tool_turns):
            response = self._call_model()
            message = response.choices[0].message
            tool_calls = getattr(message, "tool_calls", None) or []

            assistant_msg: dict[str, Any] = {
                "role": "assistant",
                "content": getattr(message, "content", None) or "",
            }
            if tool_calls:
                assistant_msg["tool_calls"] = [
                    {
                        "id": tc.id,
                        "type": "function",
                        "function": {
                            "name": tc.function.name,
                            "arguments": tc.function.arguments,
                        },
                    }
                    for tc in tool_calls
                ]
            self.messages.append(assistant_msg)

            if not tool_calls:
                return assistant_msg["content"]

            for tc in tool_calls:
                result = self._execute_tool_call(tc)
                self.messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": tc.id,
                        "content": json.dumps(result),
                    }
                )

        return "Stopped after reaching the maximum number of tool-calling turns."
