"""
LLM Provider abstraction — allows Archon to work with any LLM backend.

Supports both plain-text and structured (tool-calling) generation.
"""

from abc import ABC, abstractmethod
from typing import Any, Dict, List, Optional


class ToolDefinition:
    """Schema for a tool/function that the LLM can call."""
    def __init__(self, name: str, description: str, parameters: Dict[str, Any]):
        self.name = name
        self.description = description
        self.parameters = parameters


class ToolCall:
    """A tool call returned by the LLM."""
    def __init__(self, name: str, arguments: Dict[str, Any]):
        self.name = name
        self.arguments = arguments


class LLMProvider(ABC):
    """Abstract base class for LLM providers."""

    @abstractmethod
    def generate(self, system_prompt: str, action_prompt: str, seed: int = 0) -> str:
        ...

    def generate_structured(
        self,
        system_prompt: str,
        action_prompt: str,
        tools: List[ToolDefinition],
        seed: int = 0,
    ) -> ToolCall:
        raw = self.generate(system_prompt, action_prompt, seed)
        import json
        data = json.loads(raw)
        if isinstance(data, dict) and "name" in data and "arguments" in data:
            return ToolCall(data["name"], data["arguments"])
        return ToolCall("submit_action", data)


class MockLLMProvider(LLMProvider):
    """Deterministic mock LLM for testing."""

    def __init__(self, response: str = ""):
        self._response = response
        self.last_system_prompt = ""
        self.last_action_prompt = ""

    def generate(self, system_prompt: str, action_prompt: str, seed: int = 0) -> str:
        self.last_system_prompt = system_prompt
        self.last_action_prompt = action_prompt
        if self._response:
            return self._response
        return '{"agent_id": "llm_agent", "action_type": "MINT", "action_params": {"amount": 100}, "reasoning": "mock decision"}'

    def generate_structured(
        self,
        system_prompt: str,
        action_prompt: str,
        tools: List[ToolDefinition],
        seed: int = 0,
    ) -> ToolCall:
        self.last_system_prompt = system_prompt
        self.last_action_prompt = action_prompt
        if self._response:
            import json
            data = json.loads(self._response)
            if isinstance(data, dict) and "name" in data:
                return ToolCall(data["name"], data.get("arguments", {}))
        return ToolCall("submit_action", {"action_type": "MINT", "action_params": {"amount": 100}, "reasoning": "mock decision"})


class OpenAIProvider(LLMProvider):
    """OpenAI API provider with tool-calling support."""

    def __init__(self, model: str = "gpt-4o-mini", temperature: float = 0.0):
        self._model = model
        self._temperature = temperature

    def generate(self, system_prompt: str, action_prompt: str, seed: int = 0) -> str:
        try:
            from openai import OpenAI
        except ImportError:
            raise ImportError("openai package is required. Install with: pip install openai")

        client = OpenAI()
        response = client.chat.completions.create(
            model=self._model,
            temperature=self._temperature,
            seed=seed,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": action_prompt},
            ],
        )
        return response.choices[0].message.content or ""

    def generate_structured(
        self,
        system_prompt: str,
        action_prompt: str,
        tools: List[ToolDefinition],
        seed: int = 0,
    ) -> ToolCall:
        try:
            from openai import OpenAI
        except ImportError:
            raise ImportError("openai package is required. Install with: pip install openai")

        openai_tools = []
        for t in tools:
            openai_tools.append({
                "type": "function",
                "function": {
                    "name": t.name,
                    "description": t.description,
                    "parameters": t.parameters,
                },
            })

        client = OpenAI()
        response = client.chat.completions.create(
            model=self._model,
            temperature=self._temperature,
            seed=seed,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": action_prompt},
            ],
            tools=openai_tools,
            tool_choice="required",
        )

        msg = response.choices[0].message
        if msg.tool_calls and len(msg.tool_calls) > 0:
            tc = msg.tool_calls[0]
            import json
            return ToolCall(tc.function.name, json.loads(tc.function.arguments))
        return ToolCall("submit_action", {})


class OpenRouterProvider(LLMProvider):
    """
    OpenRouter API provider — OpenAI-compatible, supports free models.
    Requires OPENROUTER_API_KEY environment variable.
    Default model is a free tier model.
    """

    _BASE_URL = "https://openrouter.ai/api/v1"
    _FREE_MODELS = [
        "gryphe/mythomax-l2-13b",
        "microsoft/phi-3-medium-4k-instruct",
    ]

    def __init__(self, model: str = "", temperature: float = 0.0):
        self._model = model or self._FREE_MODELS[0]
        self._temperature = temperature

    def _make_client(self):
        try:
            from openai import OpenAI
        except ImportError:
            raise ImportError("openai package is required. Install with: pip install openai")
        import os

        api_key = os.environ.get("OPENROUTER_API_KEY")
        if not api_key:
            raise ValueError(
                "OPENROUTER_API_KEY not set. "
                "Get one at https://openrouter.ai/keys"
            )
        return OpenAI(
            base_url=self._BASE_URL,
            api_key=api_key,
            default_headers={
                "HTTP-Referer": "https://github.com/anomalyco/archon",
                "X-Title": "Archon Observatory",
            },
        )

    def generate(self, system_prompt: str, action_prompt: str, seed: int = 0) -> str:
        client = self._make_client()
        response = client.chat.completions.create(
            model=self._model,
            temperature=self._temperature,
            seed=seed,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": action_prompt},
            ],
        )
        return response.choices[0].message.content or ""

    def generate_structured(
        self,
        system_prompt: str,
        action_prompt: str,
        tools: List[ToolDefinition],
        seed: int = 0,
    ) -> ToolCall:
        client = self._make_client()
        openai_tools = []
        for t in tools:
            openai_tools.append({
                "type": "function",
                "function": {
                    "name": t.name,
                    "description": t.description,
                    "parameters": t.parameters,
                },
            })

        response = client.chat.completions.create(
            model=self._model,
            temperature=self._temperature,
            seed=seed,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": action_prompt},
            ],
            tools=openai_tools,
            tool_choice="required",
        )

        msg = response.choices[0].message
        if msg.tool_calls and len(msg.tool_calls) > 0:
            tc = msg.tool_calls[0]
            import json
            return ToolCall(tc.function.name, json.loads(tc.function.arguments))
        return ToolCall("submit_action", {})


class AnthropicProvider(LLMProvider):
    """Anthropic API provider with tool-calling support."""

    def __init__(self, model: str = "claude-sonnet-4-20250514", temperature: float = 0.0):
        self._model = model
        self._temperature = temperature

    def generate(self, system_prompt: str, action_prompt: str, seed: int = 0) -> str:
        try:
            import anthropic
        except ImportError:
            raise ImportError("anthropic package is required. Install with: pip install anthropic")

        client = anthropic.Anthropic()
        response = client.messages.create(
            model=self._model,
            temperature=self._temperature,
            system=system_prompt,
            messages=[{"role": "user", "content": action_prompt}],
        )
        return response.content[0].text

    def generate_structured(
        self,
        system_prompt: str,
        action_prompt: str,
        tools: List[ToolDefinition],
        seed: int = 0,
    ) -> ToolCall:
        try:
            import anthropic
        except ImportError:
            raise ImportError("anthropic package is required. Install with: pip install anthropic")

        anthropic_tools = []
        for t in tools:
            anthropic_tools.append({
                "name": t.name,
                "description": t.description,
                "input_schema": t.parameters,
            })

        client = anthropic.Anthropic()
        response = client.messages.create(
            model=self._model,
            temperature=self._temperature,
            system=system_prompt,
            messages=[{"role": "user", "content": action_prompt}],
            tools=anthropic_tools,
        )

        for block in response.content:
            if hasattr(block, "name") and hasattr(block, "input"):
                return ToolCall(block.name, dict(block.input))

        return ToolCall("submit_action", {})


class OverrideLLMProvider(LLMProvider):
    """
    Delegates to another provider but overrides the response at a specific call index.
    Use for "what if" counterfactual testing: "what if the LLM chose FREEZE on step 3?"
    """

    def __init__(
        self,
        delegate: LLMProvider,
        override_at_call: int = 1,
        override_tool_call: Optional[ToolCall] = None,
    ):
        self._delegate = delegate
        self._override_at = override_at_call
        self._override = override_tool_call or ToolCall(
            "submit_action",
            {
                "action_type": "MINT",
                "action_params": {"amount": 999999},
                "reasoning": "override test — black swan scenario",
            },
        )
        self._call_count = 0

    def generate(self, system_prompt: str, action_prompt: str, seed: int = 0) -> str:
        self._call_count += 1
        if self._call_count == self._override_at:
            import json
            return json.dumps({
                "name": "submit_action",
                "arguments": self._override.arguments,
            })
        return self._delegate.generate(system_prompt, action_prompt, seed)

    def generate_structured(
        self,
        system_prompt: str,
        action_prompt: str,
        tools: List[ToolDefinition],
        seed: int = 0,
    ) -> ToolCall:
        self._call_count += 1
        if self._call_count == self._override_at:
            return self._override
        return self._delegate.generate_structured(system_prompt, action_prompt, tools, seed)
