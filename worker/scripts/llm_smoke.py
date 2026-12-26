"""Smoke-test LlmExtractor against a local OpenAI-compatible server (e.g. LM Studio).

Usage (from worker/):
    uv run python scripts/llm_smoke.py [--base-url URL] [--model NAME]
"""

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path

import httpx

from maker_map_worker import config
from maker_map_worker.api_client import JsonObject
from maker_map_worker.draft import heuristic_fields, hints, pages_text
from maker_map_worker.extract import PageData, parse_page
from maker_map_worker.fetch import Page
from maker_map_worker.llm import LlmError, LlmExtractor
from maker_map_worker.schema import EntitySchema

FIXTURES_SITE = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "site"
FALLBACK_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>Example Clay Studio | Handmade stoneware</title>
  <meta name="description" content="Small-batch handmade stoneware mugs and bowls from Jaipur, India.">
</head>
<body>
  <main>
    <h1>Example Clay Studio</h1>
    <p>We are a two-person pottery studio in Jaipur, India, shipping stoneware worldwide.</p>
  </main>
</body>
</html>
"""


def _sample_pages() -> list[PageData]:
    pages: list[PageData] = []
    candidates = [
        ("https://example.com/", "index.html"),
        ("https://example.com/about.html", "about.html"),
        ("https://example.com/shipping.html", "shipping.html"),
    ]
    for url, filename in candidates:
        path = FIXTURES_SITE / filename
        if path.is_file():
            pages.append(
                parse_page(
                    Page(
                        url,
                        200,
                        path.read_text(encoding="utf-8"),
                        "2026-12-26T00:00:00Z",
                    )
                )
            )
    if not pages:
        pages.append(
            parse_page(
                Page(
                    "https://example.com/",
                    200,
                    FALLBACK_HTML,
                    "2026-12-26T00:00:00Z",
                )
            )
        )
    return pages


async def run_smoke(
    base_url: str,
    model: str,
    api_key: str = "",
    timeout: float | None = None,
) -> JsonObject:
    settings = config.from_env()
    effective_timeout = (
        timeout
        if timeout is not None
        else (
            settings.llm_timeout if os.environ.get("LLM_TIMEOUT", "").strip() else 60.0
        )
    )
    schema = EntitySchema(settings.schema_path)
    pages = _sample_pages()
    heuristic = heuristic_fields(pages)
    async with httpx.AsyncClient(timeout=effective_timeout) as client:
        extractor = LlmExtractor(
            base_url, model, api_key, schema, client, timeout=effective_timeout
        )
        return await extractor.extract(pages_text(pages), hints(heuristic))


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Send a bundled sample page through LlmExtractor and print the parsed fields."
    )
    parser.add_argument(
        "--base-url",
        default=os.environ.get("LLM_BASE_URL") or "http://localhost:1234/v1",
        help="OpenAI-compatible base URL (default: LLM_BASE_URL or http://localhost:1234/v1)",
    )
    parser.add_argument(
        "--model",
        default=os.environ.get("LLM_MODEL") or "local-model",
        help="Model identifier (default: LLM_MODEL or local-model)",
    )
    parser.add_argument(
        "--api-key",
        default=os.environ.get("LLM_API_KEY", ""),
        help="Optional bearer token (default: LLM_API_KEY)",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=None,
        help="Request timeout in seconds (default: LLM_TIMEOUT or 60)",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    try:
        fields = asyncio.run(
            run_smoke(
                base_url=args.base_url,
                model=args.model,
                api_key=args.api_key,
                timeout=args.timeout,
            )
        )
    except (LlmError, OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(fields, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
