#!/usr/bin/env python3
from __future__ import annotations

import argparse
from dataclasses import dataclass
from pathlib import Path
import re
import sys

IF_CHANGE_RE = re.compile(r"^\s*(?:#|//|<!--|--)\s*LINT\.IfChange(?:\(([^)]*)\))?\s*(?:-->)?\s*$")
THEN_CHANGE_RE = re.compile(r"^\s*(?:#|//|<!--|--)\s*LINT\.ThenChange\(([^)]+)\)\s*(?:-->)?\s*$")
DIFF_FILE_RE = re.compile(r"^\+\+\+ b/(.+)$")
HUNK_RE = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")


@dataclass(frozen=True)
class Block:
    source: str
    start_line: int
    end_line: int
    targets: tuple[str, ...]


def parse_blocks(rel_path: str, text: str) -> tuple[list[Block], list[str]]:
    blocks: list[Block] = []
    errors: list[str] = []
    open_start: int | None = None
    for lineno, line in enumerate(text.splitlines(), 1):
        if IF_CHANGE_RE.search(line):
            if open_start is not None:
                errors.append(f"{rel_path}:{lineno}: nested LINT.IfChange (previous opened at line {open_start})")
            open_start = lineno
            continue
        then_match = THEN_CHANGE_RE.search(line)
        if then_match:
            if open_start is None:
                errors.append(f"{rel_path}:{lineno}: LINT.ThenChange without matching LINT.IfChange")
                continue
            raw_targets = [t.strip().strip("\"'") for t in then_match.group(1).split(",")]
            targets = tuple(t.split("#", 1)[0].lstrip("./") for t in raw_targets if t)
            if not targets:
                errors.append(f"{rel_path}:{lineno}: LINT.ThenChange has no target paths")
            else:
                blocks.append(Block(rel_path, open_start, lineno, targets))
            open_start = None
    if open_start is not None:
        errors.append(f"{rel_path}:{open_start}: unclosed LINT.IfChange")
    return blocks, errors


def parse_unified_diff(diff_text: str) -> dict[str, set[int]]:
    changed: dict[str, set[int]] = {}
    current_file: str | None = None
    for line in diff_text.splitlines():
        file_match = DIFF_FILE_RE.match(line)
        if file_match:
            current_file = file_match.group(1)
            changed.setdefault(current_file, set())
            continue
        if line.startswith("+++ /dev/null"):
            current_file = None
            continue
        hunk_match = HUNK_RE.match(line)
        if hunk_match and current_file is not None:
            start = int(hunk_match.group(1))
            count = int(hunk_match.group(2)) if hunk_match.group(2) is not None else 1
            if count == 0:
                changed[current_file].add(start)
            else:
                changed[current_file].update(range(start, start + count))
    return changed


def verify_targets(root: Path, paths: list[str]) -> list[str]:
    errors: list[str] = []
    for rel in paths:
        full = root / rel
        if not full.is_file():
            continue
        try:
            text = full.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        if "LINT.IfChange" not in text and "LINT.ThenChange" not in text:
            continue
        blocks, parse_errors = parse_blocks(rel, text)
        errors.extend(parse_errors)
        for block in blocks:
            for target in block.targets:
                if not (root / target).exists():
                    errors.append(
                        f"{block.source}:{block.end_line}: LINT.ThenChange target does not exist: {target}"
                    )
    return errors


def check_diff(root: Path, changed_lines: dict[str, set[int]]) -> list[str]:
    errors: list[str] = []
    changed_files = set(changed_lines.keys())
    for rel, lines in sorted(changed_lines.items()):
        full = root / rel
        if not full.is_file():
            continue
        try:
            text = full.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        if "LINT.IfChange" not in text and "LINT.ThenChange" not in text:
            continue
        blocks, parse_errors = parse_blocks(rel, text)
        errors.extend(parse_errors)
        for block in blocks:
            touched = any(block.start_line <= ln <= block.end_line for ln in lines)
            if not touched:
                continue
            for target in block.targets:
                if target not in changed_files:
                    errors.append(
                        f"{block.source}:{block.start_line}-{block.end_line}: "
                        f"modified LINT.IfChange block requires updating {target}"
                    )
    return errors


def iter_repo_files(root: Path) -> list[str]:
    skip_dirs = {".git", ".jj", ".venv", ".pytest_cache", "__pycache__", "node_modules"}
    result: list[str] = []
    for path in root.rglob("*"):
        if any(part in skip_dirs for part in path.parts):
            continue
        if path.is_file() and not path.is_symlink():
            result.append(path.relative_to(root).as_posix())
    return sorted(result)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate LINT.IfChange / LINT.ThenChange blocks.")
    parser.add_argument("--root", default=".", help="Repository root directory")
    parser.add_argument("--verify-targets", action="store_true", help="Verify all directive targets exist")
    parser.add_argument("--diff-stdin", action="store_true", help="Read unified diff from stdin")
    args = parser.parse_args(argv)

    root = Path(args.root).resolve()
    errors: list[str] = []
    if args.verify_targets:
        errors.extend(verify_targets(root, iter_repo_files(root)))
    if args.diff_stdin:
        diff_text = sys.stdin.read()
        errors.extend(check_diff(root, parse_unified_diff(diff_text)))
    if not args.verify_targets and not args.diff_stdin:
        errors.extend(verify_targets(root, iter_repo_files(root)))

    for err in errors:
        print(err, file=sys.stderr)
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
