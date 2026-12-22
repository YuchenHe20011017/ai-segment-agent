"""大模型调用。用 OpenAI 兼容接口，默认 DeepSeek，换通义千问只需改环境变量。

环境变量：
  LLM_API_KEY   （或 DEEPSEEK_API_KEY）
  LLM_BASE_URL  默认 https://api.deepseek.com
  LLM_MODEL     默认 deepseek-chat
"""
from __future__ import annotations

import os
import time
from pathlib import Path

from openai import OpenAI

_client = None


def _load_env_file():
    for p in (Path(__file__).resolve().parent.parent / ".env",):
        if p.exists():
            for line in p.read_text().splitlines():
                if "=" in line and not line.startswith("#"):
                    k, v = line.split("=", 1)
                    os.environ.setdefault(k.strip(), v.strip().strip('"'))


def client() -> OpenAI:
    global _client
    if _client is None:
        _load_env_file()
        key = os.environ.get("LLM_API_KEY") or os.environ.get("DEEPSEEK_API_KEY")
        if not key:
            raise RuntimeError("没有找到大模型 Key，请设置 LLM_API_KEY 或 DEEPSEEK_API_KEY")
        _client = OpenAI(api_key=key, base_url=os.environ.get("LLM_BASE_URL", "https://api.deepseek.com"))
    return _client


def model_name() -> str:
    return os.environ.get("LLM_MODEL", "deepseek-chat")


def chat(messages: list, tools: list | None = None, temperature: float = 0.0):
    """返回 (message, usage)。网络错误重试两次。"""
    last = None
    for i in range(3):
        try:
            kw = {"model": model_name(), "messages": messages, "temperature": temperature}
            if tools:
                kw["tools"] = tools
            r = client().chat.completions.create(**kw)
            return r.choices[0].message, r.usage
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(2 * (i + 1))
    raise last
