"""Fixed endpoints only. No model-selected URL, secret or fee policy."""

import json
import random
from email.utils import parsedate_to_datetime
from contextlib import closing, nullcontext
import time
from dataclasses import dataclass
from threading import Event
from collections.abc import Callable
import httpx
from .tools import plan, Step
from .store import redact
from .identity import instructions, human_name, check_identity


@dataclass(frozen=True)
class Provider:
    url: str
    model: str
    capabilities: frozenset[str]


PROVIDERS = {
    "groq": Provider(
        "https://api.groq.com/openai/v1/chat/completions",
        "openai/gpt-oss-20b",
        frozenset({"chat", "audio"}),
    ),
    "gemini": Provider(
        "https://generativelanguage.googleapis.com/v1beta/models/gemini-3.1-flash-lite:streamGenerateContent?alt=sse",
        "gemini-3.1-flash-lite",
        frozenset({"chat", "vision"}),
    ),
    "openrouter": Provider(
        "https://openrouter.ai/api/v1/chat/completions", "openrouter/free", frozenset({"chat"})
    ),
}


class Unavailable(Exception):
    pass


class ProviderFailure(Unavailable):
    """Safe to present. Contains only locally defined diagnostic categories."""


def retry_delay(raw: str) -> float:
    if raw.isascii() and raw.isdigit() and len(raw) <= 10:
        return max(1, int(raw))
    try:
        return max(1, parsedate_to_datetime(raw).timestamp() - time.time())
    except (ValueError, TypeError, OverflowError):
        return 60


def classify(exc: Exception) -> str:
    if isinstance(exc, httpx.HTTPStatusError):
        code = exc.response.status_code
        if code == 429:
            headers = exc.response.headers
            if headers.get("x-ratelimit-remaining-tokens") == "0":
                return "Token rate limited (429)"
            if headers.get("x-ratelimit-remaining-requests") == "0":
                return "Request rate limited (429)"
            return "Rate limited (429), scope unknown"
        return {
            400: "Invalid request or context length",
            401: "Check credential",
            402: "Free allowance unavailable",
            403: "Access denied",
            404: "Model unavailable",
            408: "Request timed out",
            429: "Rate limited",
        }.get(code, "Provider service error" if code >= 500 else "Request rejected") + f" ({code})"
    if isinstance(exc, httpx.ReadTimeout):
        return "Provider read timed out"
    if isinstance(exc, httpx.ConnectTimeout):
        return "Connection timed out"
    if isinstance(exc, httpx.TimeoutException):
        return "Request timed out"
    if isinstance(exc, httpx.HTTPError):
        return "Network interruption"
    if isinstance(exc, json.JSONDecodeError):
        return "Malformed provider JSON"
    if isinstance(exc, ValueError):
        return {
            "Response deadline": "Provider response timed out",
            "Response bytes": "Provider stream exceeded the byte limit",
            "Plan too large": "Response too large",
            "Empty response": "Empty response",
            "Stream failure": "Stream interrupted",
            "Invalid plan": "Invalid reply schema",
            "Invalid step": "Invalid step schema",
            "Not a planning tool": "Unsupported tool proposal",
            "Identity mismatch": "Assistant and user names conflicted",
        }.get(str(exc), "Rejected tool arguments or schema")
    return "Unexpected response format"


class Offline(Unavailable):
    """Every eligible route failed while establishing a connection."""


class Router:
    def __init__(self, transport: httpx.BaseTransport | None = None):
        self.transport = transport
        self._client: httpx.Client | None = None
        self.cooldown: dict[str, float] = {}
        self.health: dict[str, dict] = {}
        self.last_good = ""
        self.status: dict[str, str] = {}
        self.active = ""
        self.reported_model = ""
        self.stream = ""
        self.plain = False
        self.on_first: Callable[[], None] = lambda: None

    def close(self) -> None:
        if self._client is not None:
            self._client.close()
            self._client = None

    def candidates(self, keys: dict[str, str], capability: str = "chat") -> list[str]:
        return [
            n
            for n, p in PROVIDERS.items()
            if keys.get(n)
            and capability in p.capabilities
            and self.cooldown.get(n, 0) <= time.monotonic()
        ]

    def send(
        self, keys: dict[str, str], system: str, prompt: str, stop: Event, image: str = ""
    ) -> tuple[str, list[Step]]:
        self.stream = ""
        attempted = 0
        disconnected = 0
        from .intent import conversational

        head, sep, question = prompt.partition("\nRequest: ")
        self.plain = bool(
            not image and sep and head == "Recent messages: []" and conversational(question)
        )
        deadline = time.monotonic() + (18 if self.plain else 55)
        if self._client is None:
            self._client = httpx.Client(
                transport=self.transport,
                trust_env=False,
                limits=httpx.Limits(
                    max_connections=3, max_keepalive_connections=3, keepalive_expiry=45
                ),
            )
        self._client.cookies.clear()
        self._client.timeout = httpx.Timeout(9 if self.plain else 15)
        with nullcontext(self._client) as client:
            routes = self.candidates(keys, "vision" if image else "chat")
            for name in routes:
                if time.monotonic() >= deadline:
                    raise ProviderFailure("Request deadline reached")
                started = time.monotonic()
                health = self.health.setdefault(name, {"failures": 0})
                health.update(
                    first_ms=None,
                    headers_ms=None,
                    tokens=None,
                    path="conversation" if self.plain else "planner",
                )
                attempted += 1
                if stop.is_set():
                    raise InterruptedError
                self.active = name
                self.reported_model = ""
                self.stream = ""
                p = PROVIDERS[name]
                try:
                    human = human_name(prompt)
                    profile = json.dumps(
                        {
                            "assistant_name": "Aarav",
                            "application_name": "AaravOS",
                            "human_user_preferred_name": human or None,
                        },
                        ensure_ascii=False,
                    )
                    headers, body = packet(
                        name,
                        keys[name],
                        (
                            "You are Aarav, the AaravOS desktop assistant. Respond naturally and concisely in the user's language including Roman Hinglish. Plain text only. No actions or tool calls. Never claim to have performed an action."
                            if self.plain
                            else instructions(name, p.model)
                            + system
                            + "\nRole assignments: "
                            + profile
                            + "\nSpeak as assistant_name ONLY. Address the human as 'you'. Never speak in the first person as the user."
                        ),
                        redact(question if self.plain else prompt),
                        image,
                    )
                    if self.plain:
                        if name == "gemini":
                            body["generationConfig"] = {"maxOutputTokens": 512}
                        else:
                            body.pop("response_format", None)
                            body["max_tokens"] = 512
                    with self.open_stream(client, p, headers, body, stop) as response:
                        health["headers_ms"] = round((time.monotonic() - started) * 1000)
                        if response.status_code in (402, 429) or (
                            response.is_error and "retry-after" in response.headers
                        ):
                            self.cooldown[name] = time.monotonic() + retry_delay(
                                response.headers.get("retry-after", "")
                            )
                        health["remaining"] = response.headers.get(
                            "x-ratelimit-remaining-requests", "?"
                        )[:12]
                        response.raise_for_status()
                        result = read_stream(
                            response,
                            name,
                            stop,
                            self.progress,
                            self.model_metadata,
                            deadline,
                            health,
                            plain=self.plain,
                            started=started,
                        )
                    if stop.is_set():
                        raise InterruptedError
                    check_identity(result[0], human)
                    self.status[name] = "OK"
                    health.update(
                        failures=0,
                        success=time.time(),
                        latency_ms=int((time.monotonic() - started) * 1000),
                    )
                    self.last_good = name
                    return result
                except httpx.HTTPStatusError as exc:
                    self.status[name] = classify(exc)
                except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
                    disconnected += 1
                    self.status[name] = (
                        classify(exc)
                        if isinstance(exc, httpx.ConnectTimeout)
                        else "Connection unavailable"
                    )
                except (
                    httpx.HTTPError,
                    ValueError,
                    TypeError,
                    KeyError,
                    IndexError,
                    AttributeError,
                ) as exc:
                    self.status[name] = classify(exc)
                health.update(
                    failures=health["failures"] + 1,
                    error=self.status[name],
                    latency_ms=int((time.monotonic() - started) * 1000),
                )
                if health["failures"] >= 3:
                    self.cooldown[name] = max(
                        self.cooldown.get(name, 0),
                        time.monotonic()
                        + min(300, 15 * 2 ** min(5, health["failures"] - 3))
                        + random.random(),
                    )
        self.stream = ""
        if attempted and disconnected == attempted:
            raise Offline
        remaining = [
            self.cooldown[n]
            for n in keys
            if n in self.cooldown and self.cooldown[n] > time.monotonic()
        ]
        if remaining:
            when = time.strftime(
                "%H:%M:%S", time.localtime(time.time() + min(remaining) - time.monotonic())
            )
            reason = self.status.get(self.active, "") if attempted else ""
            raise ProviderFailure(
                "Provider cooldown. Retry after " + when + (" · " + reason if reason else "")
            )
        raise ProviderFailure(self.status.get(self.active, "No eligible provider"))

    @staticmethod
    def open_stream(
        client: httpx.Client, provider: Provider, headers: dict, body: dict, stop: Event
    ):
        # Only retry before consuming any stream. Never retry quotas or ambiguous writes.
        for attempt in range(2):
            if stop.is_set():
                raise InterruptedError
            request = client.build_request("POST", provider.url, headers=headers, json=body)
            try:
                response = client.send(request, stream=True)
            except (httpx.ConnectError, httpx.ConnectTimeout):
                if attempt:
                    raise
            else:
                if (
                    attempt
                    or response.status_code not in (502, 503, 504)
                    or "retry-after" in response.headers
                ):
                    return closing(response)
                response.close()
            if stop.wait(random.uniform(0.3, 0.6)):
                raise InterruptedError
        raise Unavailable

    def progress(self, value: str) -> None:
        if value and not self.stream:
            self.on_first()
        self.stream = redact(value)[:8000]

    def model_metadata(self, value: str) -> None:
        import re

        if isinstance(value, str) and re.fullmatch(r"[a-zA-Z0-9_.:/-]{1,128}", value):
            self.reported_model = value


def packet(name: str, key: str, system: str, prompt: str, image: str = "") -> tuple[dict, dict]:
    headers = {"Accept-Encoding": "identity"}
    p = PROVIDERS[name]
    if name == "gemini":
        headers["x-goog-api-key"] = key
        parts: list[dict] = [{"text": prompt}]
        if image:
            parts.append({"inlineData": {"mimeType": "image/png", "data": image}})
        return headers, dict(
            systemInstruction={"parts": [{"text": system}]},
            contents=[{"role": "user", "parts": parts}],
            generationConfig={"responseMimeType": "application/json", "maxOutputTokens": 4096},
        )
    headers["Authorization"] = "Bearer " + key
    body: dict = dict(
        model=p.model,
        stream=True,
        max_tokens=4096,
        response_format={"type": "json_object"},
        messages=[dict(role="system", content=system), dict(role="user", content=prompt)],
    )
    if name == "openrouter":
        body["provider"] = {"max_price": {"prompt": 0, "completion": 0}, "data_collection": "deny"}
    return headers, body


def read_stream(
    response: httpx.Response,
    name: str,
    stop: Event,
    progress: Callable[[str], None],
    metadata: Callable[[str], None] = lambda _: None,
    expires: float | None = None,
    health: dict | None = None,
    *,
    plain: bool = False,
    started: float | None = None,
) -> tuple[str, list[Step]]:
    def finish():
        if plain:
            if not out.strip():
                raise ValueError("Empty response")
            return out.strip(), []
        return parse_response(out)

    deadline = min(time.monotonic() + 45, expires or float("inf"))
    pending = b""
    size = 0
    out = ""
    for chunk in response.iter_bytes():
        if stop.is_set():
            raise InterruptedError
        size += len(chunk)
        if not out and started is not None and time.monotonic() - started > (15 if plain else 30):
            raise ValueError("Response deadline")
        if time.monotonic() > deadline:
            raise ValueError("Response deadline")
        if size > 512000:
            raise ValueError("Response bytes")
        pending += chunk
        while b"\n" in pending:
            line, pending = pending.split(b"\n", 1)
            if not line.startswith(b"data:"):
                continue
            data = line[5:].strip()
            if data == b"[DONE]":
                return finish()
            event = json.loads(data)
            if isinstance(event, dict):
                metadata(event.get("model") or event.get("modelVersion") or "")
                usage = event.get("usage") or event.get("usageMetadata")
                if health is not None and isinstance(usage, dict):
                    health["tokens"] = usage.get("total_tokens", usage.get("totalTokenCount"))
            if "error" in event:
                raise ValueError("Stream failure")
            if name == "gemini":
                for part in event["candidates"][0]["content"].get("parts", []):
                    if not part.get("thought"):
                        out += part.get("text", "")
            elif event.get("choices"):
                out += event["choices"][0]["delta"].get("content") or ""
            if len(out) > 32000:
                raise ValueError("Plan too large")
            if (
                out
                and health is not None
                and started is not None
                and health.get("first_ms") is None
            ):
                health["first_ms"] = round((time.monotonic() - started) * 1000)
            progress(out)
    return finish()


def parse_response(out: str) -> tuple[str, list[Step]]:
    text = out.strip()
    if text.startswith("```json") and text.endswith("```"):
        text = text[7:-3].strip()
    if not text:
        raise ValueError("Empty response")
    reply, steps = plan(text)
    if not reply.strip() and not steps:
        raise ValueError("Empty response")
    return reply, steps
