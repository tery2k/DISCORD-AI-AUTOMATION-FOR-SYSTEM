"""OpenAI-compatible client for the configured FreeLLMAPI endpoint."""
from __future__ import annotations

import json
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


class LLMError(RuntimeError):
    pass


def chat_completion(base_url: str, api_key: str, model: str, system: str, user: str, timeout: int = 90) -> str:
    if not base_url or not model:
        raise LLMError("LLM_BASE_URL and LLM_MODEL must be configured")
    url = base_url.rstrip("/") + "/chat/completions"
    payload = json.dumps({"model": model, "messages": [
        {"role": "system", "content": system}, {"role": "user", "content": user}
    ]}).encode("utf-8")
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    request = Request(url, data=payload, headers=headers, method="POST")
    try:
        with urlopen(request, timeout=timeout) as response:
            result = json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:1000]
        raise LLMError(f"LLM endpoint returned HTTP {exc.code}: {detail}") from exc
    except (URLError, TimeoutError, OSError) as exc:
        raise LLMError(f"Could not reach LLM endpoint: {exc}") from exc
    try:
        content = result["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as exc:
        raise LLMError("LLM response did not contain choices[0].message.content") from exc
    if not isinstance(content, str) or not content.strip():
        raise LLMError("LLM returned an empty response")
    return content.strip()
