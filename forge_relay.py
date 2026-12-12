"""Minimal client for a separately running Relay router."""
import json
import re
from urllib.parse import urlsplit


class RelayLink:
    def __init__(self, url, client, *, local_only=False):
        parsed = urlsplit(url)
        if (parsed.scheme != "http" or parsed.hostname not in {"127.0.0.1", "localhost", "::1"}
                or parsed.username or parsed.password or parsed.path not in {"", "/"}
                or parsed.query or parsed.fragment):
            raise ValueError("Relay URL must be an HTTP loopback origin, such as http://127.0.0.1:8123.")
        self.url = url.rstrip("/") + "/v1/chat/completions"
        self.client = client
        self.local_only = local_only

    async def complete(self, instructions, tier, context, max_tokens):
        response = await self.client.post(self.url, json={
            "model": "local" if self.local_only else tier,
            "messages": [
                {"role": "system", "content": instructions},
                {"role": "user", "content": json.dumps(context, ensure_ascii=False)},
            ],
            "max_tokens": max_tokens,
            "stream": False,
        })
        response.raise_for_status()
        choice = response.json()["choices"][0]
        if choice.get("finish_reason") != "stop":
            raise ValueError("Relay did not return a completed answer.")
        text = choice["message"]["content"]
        if not isinstance(text, str) or not text.strip():
            raise ValueError("Relay returned an empty answer.")
        model = response.headers.get("X-Routed-Model") or response.json().get("model") or "Relay"
        provider = response.headers.get("X-Routed-Provider") or "relay"
        return text, {"provider": provider, "model": model}


def json_source(text):
    fenced = re.fullmatch(r"\x60{3}(?:json)?[ \t]*\r?\n(.*?)\r?\n?\x60{3}", text.strip(), re.S | re.I)
    return fenced[1] if fenced else text.strip()
