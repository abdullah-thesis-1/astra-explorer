import json
import os
import re
import threading
import time

import requests
from openai import OpenAI

from astra_config import (
    get_local_model_base_url,
    get_price_table,
    require_openai_client_config,
)


SYSTEM_PROMPT = (
    "You are a professional data analyst who specializes in structured table reasoning."
)


class InsufficientBalanceError(RuntimeError):
    """Raised when the API reports that the account balance is exhausted (HTTP 402)."""


class UsageTracker:
    """Process-wide token / cost counter shared by every OpenaimodelClient."""

    def __init__(self):
        self._lock = threading.Lock()
        self.reset()

    def reset(self):
        with getattr(self, "_lock", threading.Lock()):
            self.calls = 0
            self.prompt_tokens = 0
            self.cached_prompt_tokens = 0
            self.completion_tokens = 0
            self.failed_calls = 0

    def add(self, usage, free: bool = False):
        if usage is None or free:  # local models (LM Studio) cost nothing
            with self._lock:
                self.calls += 1
            return
        prompt = getattr(usage, "prompt_tokens", 0) or 0
        completion = getattr(usage, "completion_tokens", 0) or 0
        # DeepSeek reports cache hits as prompt_cache_hit_tokens; OpenAI as prompt_tokens_details.cached_tokens
        cached = getattr(usage, "prompt_cache_hit_tokens", None)
        if cached is None:
            details = getattr(usage, "prompt_tokens_details", None)
            cached = getattr(details, "cached_tokens", 0) if details is not None else 0
        with self._lock:
            self.calls += 1
            self.prompt_tokens += prompt
            self.cached_prompt_tokens += cached or 0
            self.completion_tokens += completion

    def snapshot(self) -> dict:
        with self._lock:
            prices = get_price_table()
            uncached = max(0, self.prompt_tokens - self.cached_prompt_tokens)
            cost = (
                uncached * prices["input"]
                + self.cached_prompt_tokens * prices["cached_input"]
                + self.completion_tokens * prices["output"]
            ) / 1_000_000
            return {
                "calls": self.calls,
                "failed_calls": self.failed_calls,
                "prompt_tokens": self.prompt_tokens,
                "cached_prompt_tokens": self.cached_prompt_tokens,
                "completion_tokens": self.completion_tokens,
                "cost_usd": round(cost, 5),
            }


USAGE = UsageTracker()


class OpenaimodelClient:
    """OpenAI-compatible chat client (DeepSeek, OpenAI, LM Studio, ...) with retries and cost tracking."""

    MAX_RETRIES = 6

    def __init__(self, model: str, api_key: str = "", base_url: str = ""):
        resolved_api_key, resolved_base_url = require_openai_client_config(
            model=model,
            api_key=api_key,
            base_url=base_url,
        )
        self.model = model
        # "local/<id>" -> send "<id>" to the local server
        self.api_model = model.split("/", 1)[1] if model.startswith(("local/", "openrouter/")) else model
        self.client = OpenAI(api_key=resolved_api_key, base_url=resolved_base_url)

    def generate(
        self,
        prompt: str,
        max_length: int = 32768,   # large tables produce long JSON trees (16k truncated some RealHiTBench trees)
        temperature: float = 0.3,
        timeout: int = 600000,
    ) -> str:
        max_tokens = 8192 if "deepseek-chat" in self.model else max_length
        if self.model.startswith("local/"):
            max_tokens = min(max_tokens, 8192)  # keep within a typical LM Studio context window
            if "qwen3" in self.model.lower():
                prompt = prompt + " /no_think"  # Qwen3: skip the (slow) reasoning mode
        extra = {}
        if self.model.startswith("deepseek") and not self.model.startswith("deepseek-v3-"):
            # DeepSeek V4 models think by default; the paper used non-thinking DeepSeek-V3, and
            # temperature is ignored in thinking mode. ASTRA_THINKING=enabled turns it back on.
            mode = os.environ.get("ASTRA_THINKING", "disabled").strip().lower() or "disabled"
            extra["extra_body"] = {"thinking": {"type": "enabled" if mode == "enabled" else "disabled"}}
        reasoning_model = self.api_model.startswith(("gpt-5", "o1", "o3", "o4"))
        if reasoning_model:
            # OpenAI reasoning models: no custom temperature, output budget includes hidden reasoning tokens
            effort = os.environ.get("JUDGE_REASONING_EFFORT", "minimal").strip() or "minimal"
            params = {"max_completion_tokens": max(max_tokens, 2048), "reasoning_effort": effort}
        else:
            params = {"max_tokens": max_tokens, "temperature": temperature}
        last_error = None
        for attempt in range(self.MAX_RETRIES):
            try:
                try:
                    response = self.client.chat.completions.create(
                        model=self.api_model,
                        messages=[{"role": "user", "content": prompt}],
                        timeout=timeout / 1000,
                        **params,
                        **extra,
                    )
                except Exception as e:
                    # some models reject a reasoning_effort value (e.g. "minimal"): retry with "low", then without
                    if reasoning_model and "reasoning_effort" in str(e) and "reasoning_effort" in params:
                        params["reasoning_effort"] = "low" if params["reasoning_effort"] != "low" else None
                        if params["reasoning_effort"] is None:
                            params.pop("reasoning_effort")
                        continue
                    raise
                USAGE.add(getattr(response, "usage", None), free=self.model.startswith("local/"))
                content = response.choices[0].message.content or ""
                # Strip reasoning blocks some local models emit (e.g. Qwen3 "<think>...</think>")
                if "</think>" in content:
                    content = content.split("</think>", 1)[1].strip()
                return content
            except Exception as e:  # network errors, rate limits, 5xx ...
                message = str(e)
                status = getattr(e, "status_code", None)
                if status == 402 or "Insufficient Balance" in message or "Key limit exceeded" in message:
                    if self.model.startswith("openrouter/"):
                        where = ("openrouter.ai: add credits (Settings > Credits) or raise this key's "
                                 "credit limit (Settings > API Keys > edit key)")
                    elif self.model.startswith("deepseek"):
                        where = "platform.deepseek.com (Top up)"
                    else:
                        where = "your API provider's billing page"
                    raise InsufficientBalanceError(
                        f"API balance or key limit exhausted ({message[:80]}). Fix it at {where}, then rerun "
                        "the same script: finished questions are skipped and failed ones retried."
                    ) from e
                if status in (400, 401, 403, 404, 422):
                    raise  # request/auth errors will not fix themselves
                last_error = e
                with USAGE._lock:
                    USAGE.failed_calls += 1
                wait = min(60, 2 ** attempt * 2)
                print(f"⚠️  API call failed ({message[:120]}). Retry {attempt + 1}/{self.MAX_RETRIES} in {wait}s")
                time.sleep(wait)
        raise RuntimeError(f"API call failed after {self.MAX_RETRIES} retries: {last_error}")


class ModelClient:
    def __init__(self, base_url: str = ""):
        self.base_url = base_url or get_local_model_base_url()

    def _build_messages(self, prompt: str) -> list[dict]:
        return [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": prompt},
        ]

    def test_generate(
        self,
        prompt: str,
        max_length: int = 100,
        temperature: float = 0.7,
        timeout: int = 300,
    ):
        try:
            response = requests.post(
                f"{self.base_url}/generate",
                json={
                    "messages": self._build_messages(prompt),
                    "max_length": max_length,
                    "temperature": temperature,
                },
                timeout=timeout,
            )
            if response.status_code == 200:
                return response.json()
            return None
        except requests.exceptions.Timeout:
            return None
        except Exception:
            return None

    def test_generate_stream(
        self,
        prompt: str,
        max_length: int = 32768,
        temperature: float = 0.3,
        timeout: int = 600,
        stop_on_json_repeat: bool = True,
        json_repeat_count: int = 111,
    ) -> str | None:
        try:
            response = requests.post(
                f"{self.base_url}/generate_stream",
                json={
                    "messages": self._build_messages(prompt),
                    "max_length": max_length,
                    "temperature": temperature,
                },
                stream=True,
                timeout=timeout,
            )
            if response.status_code != 200:
                return None

            full_text = ""
            start_time = time.time()
            json_code_block_count = 0

            for line in response.iter_lines():
                if not line:
                    continue

                decoded = line.decode("utf-8")
                if not decoded.startswith("data: "):
                    continue

                data_str = decoded[6:]
                if data_str == "[DONE]":
                    break

                try:
                    data = json.loads(data_str)
                except json.JSONDecodeError:
                    continue

                if data["type"] == "chunk":
                    full_text = data["full_text"]
                    if stop_on_json_repeat:
                        json_code_block_count += data["text"].count("```json")
                        if json_code_block_count >= json_repeat_count:
                            return full_text
                elif data["type"] == "end":
                    return full_text
                elif data["type"] == "error":
                    return None

            _ = time.time() - start_time
            return full_text
        except requests.exceptions.Timeout:
            return None
        except Exception:
            return None

    def test_generate_stream_advanced(
        self,
        prompt: str,
        max_length: int = 2048,
        temperature: float = 0.3,
        timeout: int = 600,
        stop_on_json_repeat: bool = True,
        json_repeat_count: int = 3,
    ) -> str | None:
        try:
            response = requests.post(
                f"{self.base_url}/generate_stream",
                json={
                    "prompt": prompt,
                    "max_length": max_length,
                    "temperature": temperature,
                },
                stream=True,
                timeout=timeout,
            )
            if response.status_code != 200:
                return None

            full_text = ""
            for line in response.iter_lines():
                if not line:
                    continue

                decoded = line.decode("utf-8")
                if not decoded.startswith("data: "):
                    continue

                data_str = decoded[6:]
                if data_str == "[DONE]":
                    break

                try:
                    data = json.loads(data_str)
                except json.JSONDecodeError:
                    continue

                if data["type"] == "chunk":
                    full_text = data["full_text"]
                    if stop_on_json_repeat:
                        json_code_block_count = len(re.findall(r"```json", full_text))
                        if json_code_block_count >= json_repeat_count:
                            return self._clean_repeated_json_output(full_text, json_repeat_count)
                elif data["type"] == "end":
                    return full_text
                elif data["type"] == "error":
                    return None

            return full_text
        except requests.exceptions.Timeout:
            return None
        except Exception:
            return None

    def _clean_repeated_json_output(self, text: str, max_json_blocks: int = 2) -> str:
        json_block_starts = [match.start() for match in re.finditer(r"```json", text)]
        if len(json_block_starts) <= max_json_blocks:
            return text

        cutoff_position = json_block_starts[max_json_blocks - 1]
        remaining_text = text[cutoff_position:]
        end_match = re.search(r"```\s*$|```\s+", remaining_text)
        if end_match:
            return text[: cutoff_position + end_match.end()]

        next_json_start = (
            json_block_starts[max_json_blocks]
            if len(json_block_starts) > max_json_blocks
            else len(text)
        )
        return text[:next_json_start].rstrip()
