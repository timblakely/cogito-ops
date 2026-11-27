#!/usr/bin/env python3
"""Bound the review comment while retaining the complete diff as a CI artifact."""

import argparse
import os
from pathlib import Path
import re
import uuid


def format_comment(text: str, title: str, limit: int) -> str:
    if not text.strip():
        return ""
    fence = "`" * max(3, 1 + max((len(m) for m in re.findall(r"`+", text)), default=0))
    prefix = f"### {title}\n\n{fence}diff\n"
    suffix = f"\n{fence}\n"
    notice = "\nDiff truncated. Download the complete diff and diagnostics from the workflow artifacts.\n"
    raw = text.encode("utf-8")
    if len((prefix + text + suffix).encode("utf-8")) <= limit:
        return prefix + text + suffix
    available = limit - len((prefix + suffix + notice).encode("utf-8"))
    if available < 0:
        raise ValueError("comment limit is too small for the Markdown envelope")
    return prefix + raw[:available].decode("utf-8", errors="ignore") + suffix + notice


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("diff", type=Path)
    parser.add_argument("--title", default="Flate diff")
    parser.add_argument("--limit-bytes", type=int, default=10000)
    args = parser.parse_args()
    comment = format_comment(args.diff.read_text(), args.title, args.limit_bytes)
    if output := os.environ.get("GITHUB_OUTPUT"):
        delimiter = f"FLATE_{uuid.uuid4().hex}"
        with open(output, "a") as stream:
            stream.write(f"has_diff={str(bool(comment)).lower()}\n")
            stream.write(f"comment<<{delimiter}\n{comment}\n{delimiter}\n")
    if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(summary, "a") as stream:
            stream.write(comment or f"### {args.title}\n\nNo rendered changes.\n")


if __name__ == "__main__":
    main()
