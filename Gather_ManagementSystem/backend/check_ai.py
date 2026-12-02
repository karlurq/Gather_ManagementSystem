"""Checks your AI key without starting the app.   Run from backend/:   python check_ai.py"""
import sys

from app import config, llm  # noqa: F401  (config loads .env)

s = llm.settings()
print(f"Provider : {s.label}")
print(f"Model    : {s.model}")
print(f"Key from : {s.key_var if s.key else '(no key found)'}" + (f"  ({len(s.key)} characters)" if s.key else ""))
try:
    text, _ = llm.start("Reply with the single word OK.", [{"role": "user", "content": "Say OK"}]).step()
except llm.AIError as err:
    print(f"\nFAILED: {err.message}")
    sys.exit(1)
print(f"\nSUCCESS: the AI answered: {text[:80]}")
