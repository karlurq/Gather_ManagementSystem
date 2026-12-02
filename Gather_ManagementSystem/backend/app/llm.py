"""Talks to the AI provider. Supports Google Gemini and OpenAI (or any OpenAI-compatible server).

The provider is picked from the key itself, so pasting a Gemini key just works:
  * keys starting with "AIza" or "AQ."  -> Google Gemini (native API)
  * anything else                       -> OpenAI / OPENAI_BASE_URL
Set AI_PROVIDER=gemini or AI_PROVIDER=openai to override.
"""
import json
import os
import re
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from urllib.parse import quote, urlparse

GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta"
GEMINI_MODEL = "gemini-3.8-flash"
OPENAI_MODEL = "gpt-4.1-mini"
KEY_VARS = ("AI_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY")
PLACEHOLDERS = {"your-key-here", "your_api_key", "sk-...", "changeme"}


class AIError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


@dataclass(frozen=True)
class Settings:
    provider: str          # "gemini" | "openai"
    key: str
    key_var: str
    model: str
    base_url: str | None

    @property
    def label(self) -> str:
        if self.provider == "gemini":
            return "Google Gemini"
        host = urlparse(self.base_url or "").hostname
        return "OpenAI" if host in (None, "api.openai.com") else host


def _clean(value: str | None) -> str:
    """Forgive the usual copy-and-paste mistakes: spaces, quotes, a leading 'Bearer '."""
    v = (value or "").strip().strip("\"'“”‘’").strip()
    return re.sub(r"^bearer\s+", "", v, flags=re.I)


def _read_key() -> tuple[str, str]:
    for var in KEY_VARS:
        key = _clean(os.getenv(var))
        if key and key.lower() not in PLACEHOLDERS:
            return key, var
    return "", "OPENAI_API_KEY"


def settings() -> Settings:
    key, var = _read_key()
    base = _clean(os.getenv("OPENAI_BASE_URL"))
    host = (urlparse(base).hostname or "").lower()
    forced = _clean(os.getenv("AI_PROVIDER")).lower()

    if forced in ("gemini", "openai"):
        provider = forced
    elif key.startswith(("AIza", "AQ.")):
        provider = "gemini"
    elif host == "generativelanguage.googleapis.com" and not key.startswith("sk-"):
        provider = "gemini"
    else:
        provider = "openai"

    model = _clean(os.getenv("OPENAI_MODEL"))
    if provider == "gemini":
        chosen = _clean(os.getenv("GEMINI_MODEL")) or model.removeprefix("models/")
        if not chosen.startswith(("gemini", "gemma")):  # e.g. the old default "gpt-4.1-mini"
            chosen = GEMINI_MODEL
        url = (_clean(os.getenv("GEMINI_BASE_URL")) or GEMINI_URL).rstrip("/")
        return Settings("gemini", key, var, chosen, url)

    if host == "generativelanguage.googleapis.com":
        base = ""  # an OpenAI key can't be used against Google's address
    if model.startswith("gemini"):
        model = ""
    return Settings("openai", key, var, model or OPENAI_MODEL, base or None)


def enabled() -> bool:
    return bool(_read_key()[0])


def _require() -> Settings:
    s = settings()
    if not s.key:
        raise AIError(503, "The AI assistant isn't set up yet. Add OPENAI_API_KEY (an OpenAI or Google Gemini key) "
                           "to backend/.env and restart the backend.")
    if not s.key.isascii() or any(c.isspace() for c in s.key):
        raise AIError(502, f"{s.key_var} in backend/.env contains spaces or unusual characters. Paste the key again on one line.")
    return s


def _redact(text: str, s: Settings) -> str:
    text = text.replace(s.key, "[key]") if s.key else text
    text = re.sub(r"(sk-|AIza|AQ\.)[A-Za-z0-9_\-*.]{6,}", "[key]", text)
    return " ".join(text.split())[:300]


def _explain(s: Settings, status: int, detail: str) -> AIError:
    """Turn a provider response into a message a person can act on."""
    said = _redact(detail, s)
    said = f" The provider said: “{said}”" if said else ""
    low = detail.lower()
    if status == 401 or (status in (400, 403) and ("api key" in low or "api_key" in low or "credential" in low)):
        return AIError(502, f"{s.label} rejected the API key. Check {s.key_var} in backend/.env, then restart the backend.{said}")
    if status == 403:
        return AIError(502, f"{s.label} refused access for this key. Check that the key is allowed to use this API and model.{said}")
    if status == 404:
        var = "GEMINI_MODEL" if s.provider == "gemini" else "OPENAI_MODEL"
        return AIError(502, f"The model “{s.model}” wasn't found on {s.label}. Set {var} in backend/.env to a current model.{said}")
    if status == 429:
        return AIError(429, f"{s.label} says the rate limit or quota was reached. Wait a moment, or check your plan and billing.{said}")
    return AIError(502, f"{s.label} returned an error ({status}). Try again in a moment.{said}")


# ---------------------------------------------------------------- Gemini

def _gemini_post(s: Settings, body: dict) -> dict:
    url = f"{s.base_url}/models/{quote(s.model, safe='')}:generateContent"
    data = json.dumps(body).encode()
    for attempt in (1, 2):
        # The key goes in a header (never in the URL, where it could end up in logs).
        req = urllib.request.Request(url, data=data, method="POST",
                                     headers={"Content-Type": "application/json", "x-goog-api-key": s.key})
        try:
            with urllib.request.urlopen(req, timeout=60) as res:
                return json.loads(res.read())
        except urllib.error.HTTPError as err:
            if err.code in (500, 502, 503) and attempt == 1:
                time.sleep(1.5)
                continue
            raw = err.read().decode("utf-8", "replace")
            try:
                parsed = json.loads(raw)
                parsed = parsed[0] if isinstance(parsed, list) else parsed
                info = parsed["error"]
                detail = str(info.get("message", ""))
                reasons = " ".join(str(d.get("reason", "")) for d in info.get("details", []) if isinstance(d, dict))
                if "API_KEY" in reasons and "api key" not in detail.lower():
                    detail = f"{detail} (API key problem: {reasons.strip()})"
            except Exception:
                detail = raw
            raise _explain(s, err.code, detail)
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError):
            raise AIError(502, "Couldn't reach the AI provider. Check your internet connection and try again.")
        except ValueError:
            raise AIError(502, "The AI provider sent a reply that couldn't be read. Try again.")
    raise AIError(502, "The AI provider is unavailable. Try again in a moment.")


class _GeminiChat:
    def __init__(self, s: Settings, system: str, history: list[dict], tools: list[dict]):
        self.s = s
        self.system = system
        self.contents: list[dict] = []
        for m in history:
            role = "model" if m["role"] == "assistant" else "user"
            if self.contents and self.contents[-1]["role"] == role:
                self.contents[-1]["parts"].append({"text": m["content"]})
            else:
                self.contents.append({"role": role, "parts": [{"text": m["content"]}]})
        decls = []
        for t in tools:
            fn = t["function"]
            d = {"name": fn["name"], "description": fn["description"]}
            if fn["parameters"].get("properties"):  # Gemini rejects an object schema with no properties
                d["parameters"] = fn["parameters"]
            decls.append(d)
        self.tools = [{"functionDeclarations": decls}] if decls else []

    def step(self) -> tuple[str, list[tuple[object, str, dict]]]:
        body = {"systemInstruction": {"parts": [{"text": self.system}]}, "contents": self.contents}
        if self.tools:
            body["tools"] = self.tools
        res = _gemini_post(self.s, body)
        cand = (res.get("candidates") or [{}])[0]
        content = cand.get("content") or {}
        parts = content.get("parts") or []
        if not parts:
            reason = cand.get("finishReason") or (res.get("promptFeedback") or {}).get("blockReason") or "no content"
            raise AIError(502, f"Gemini returned no answer ({reason}). Try rephrasing your message.")
        calls = [(p["functionCall"].get("id"), p["functionCall"]["name"], p["functionCall"].get("args") or {})
                 for p in parts if "functionCall" in p]
        if calls:
            # Keep the parts exactly as received: Gemini requires its thoughtSignature to be sent back.
            self.contents.append({"role": "model", "parts": parts})
        text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
        return text.strip(), calls

    def add_results(self, results: list[tuple[object, str, dict]]) -> None:
        parts = []
        for call_id, name, result in results:
            fr = {"name": name, "response": json.loads(json.dumps(result, default=str))}
            if call_id:
                fr["id"] = call_id
            parts.append({"functionResponse": fr})
        self.contents.append({"role": "user", "parts": parts})


# ---------------------------------------------------------------- OpenAI and compatible

class _OpenAIChat:
    def __init__(self, s: Settings, system: str, history: list[dict], tools: list[dict]):
        from openai import OpenAI
        self.s = s
        self.client = OpenAI(api_key=s.key, base_url=s.base_url, timeout=60, max_retries=1)
        self.messages = [{"role": "system", "content": system}, *history]
        self.tools = tools

    def step(self) -> tuple[str, list[tuple[object, str, dict]]]:
        import openai
        kwargs = {"tools": self.tools} if self.tools else {}
        try:
            resp = self.client.chat.completions.create(model=self.s.model, messages=self.messages, **kwargs)
            msg = resp.choices[0].message
        except openai.APIConnectionError:
            raise AIError(502, "Couldn't reach the AI provider. Check your internet connection and try again.")
        except openai.APIStatusError as exc:
            body = exc.body if isinstance(exc.body, dict) else {}
            raise _explain(self.s, exc.status_code, str(body.get("message") or ""))
        except Exception:
            raise AIError(502, "The AI provider sent a reply that couldn't be read. Check OPENAI_BASE_URL and try again.")
        calls = [c for c in (msg.tool_calls or []) if getattr(c, "function", None)]
        if calls:
            self.messages.append({"role": "assistant", "content": msg.content or "",
                                  "tool_calls": [c.model_dump(exclude_none=True) for c in calls]})
        out = []
        for c in calls:
            try:
                args = json.loads(c.function.arguments or "{}")
            except json.JSONDecodeError:
                args = {}
            out.append((c.id, c.function.name, args if isinstance(args, dict) else {}))
        return (msg.content or "").strip(), out

    def add_results(self, results: list[tuple[object, str, dict]]) -> None:
        for call_id, _, result in results:
            self.messages.append({"role": "tool", "tool_call_id": call_id, "content": json.dumps(result, default=str)})


def start(system: str, history: list[dict], tools: list[dict] | None = None):
    """Open a conversation. Call .step() for the next reply and .add_results() after running tools."""
    s = _require()
    cls = _GeminiChat if s.provider == "gemini" else _OpenAIChat
    return cls(s, system, history, tools or [])
