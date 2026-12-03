"""Print the models each provider says are available to your key right now.

Prints model IDs only. Keys are never printed.
Run: python scripts/list_models.py
"""

import groq
from google import genai

from redteam_lab.config import get_api_key


def list_groq() -> None:
    print("== Groq ==")
    try:
        client = groq.Groq(api_key=get_api_key("groq"), max_retries=0)
        models = sorted(client.models.list().data, key=lambda m: m.id)
        for m in models:
            ctx = getattr(m, "context_window", None)
            print(f"  {m.id}" + (f"  (context {ctx})" if ctx else ""))
    except Exception as err:  # show only the error type, not details that could echo input
        print(f"  FAILED: {type(err).__name__}")


def list_gemini() -> None:
    print("== Gemini ==")
    try:
        client = genai.Client(api_key=get_api_key("gemini"))
        for m in client.models.list():
            if "generateContent" in (m.supported_actions or []):
                print(f"  {m.name.removeprefix('models/')}")
    except Exception as err:
        print(f"  FAILED: {type(err).__name__}")


if __name__ == "__main__":
    list_groq()
    list_gemini()
