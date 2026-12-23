"""Run a read-only GraphQL query against STRATZ using local credentials."""
import argparse
import json
import os
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
ENDPOINT = "https://api.stratz.com/graphql"


def token():
    value = os.environ.get("STRATZ_API", "").strip()
    if value:
        return value
    for name in ("env", ".env"):
        path = ROOT / name
        if not path.is_file():
            continue
        for line in path.read_text().splitlines():
            key, _, value = line.strip().removeprefix("export ").partition("=")
            if key.strip() == "STRATZ_API":
                value = value.strip().strip("\"'").strip()
                if value:
                    return value
    raise SystemExit("Set STRATZ_API in the environment or local env file.")


def query(document):
    try:
        response = httpx.post(
            ENDPOINT, json={"query": document}, timeout=30,
            headers={"Authorization": f"Bearer {token()}", "User-Agent": "STRATZ_API"},
        )
    except httpx.RequestError as exc:
        raise SystemExit(f"STRATZ connection failed ({type(exc).__name__}).") from None
    if not response.is_success:
        challenge = "challenge" if "Just a moment" in response.text else "request rejected"
        raise SystemExit(f"STRATZ HTTP {response.status_code} ({challenge}).")
    result = response.json()
    if result.get("errors"):
        raise SystemExit("STRATZ returned GraphQL errors: " + "; ".join(
            error["message"] for error in result["errors"]))
    return result["data"]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("document", nargs="?", type=Path, help="GraphQL query file")
    args = parser.parse_args()
    document = args.document.read_text() if args.document else "{ constants { heroes { id } } }"
    result = query(document)
    if args.document:
        print(json.dumps(result, ensure_ascii=False))
    else:
        print(f"STRATZ OK: {len(result['constants']['heroes'])} heroes.")
