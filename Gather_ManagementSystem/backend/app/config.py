"""Loads backend/.env once, from a fixed location, before anything reads the environment."""
import os
from pathlib import Path

from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parents[1]


def load_env() -> None:
    """backend/.env wins over variables already set in the operating system.

    A stale OPENAI_API_KEY left in Windows "Environment Variables" would otherwise silently
    replace the key you pasted into the file. Set GATHER_ENV_FILE to load a different file
    (the tests set it to an empty string to load nothing).
    """
    path = os.getenv("GATHER_ENV_FILE", str(BACKEND_DIR / ".env"))
    if path:
        # utf-8-sig: Notepad may save the file with a byte-order mark.
        load_dotenv(path, override=True, encoding="utf-8-sig")


load_env()
