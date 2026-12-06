"""List CSS classes used by templates but defined nowhere in static/build CSS.

Usage: python scripts/css_coverage.py [template-subdir ...]
Exit status 1 when any class is missing, so it can gate a migration.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "static" / "build"
TEMPLATES = ROOT / "templates"
CLASS_ATTR = re.compile(r'\bclass\s*=\s*"([^"]*)"')
TEMPLATE_TOKEN = re.compile(r"(\{%.*?%\}|\{\{.*?\}\})", re.DOTALL)
SELECTOR_CLASS = re.compile(r"\.(-?[_a-zA-Z][\w-]*|\\[^\s{,.:>+~)\[]+)")
# Hooks used only by JavaScript, tests or Alpine, never styled.
IGNORED_PREFIXES = ("js-", "lucide", "x-", "hx-")
IGNORED_DYNAMIC_SUFFIXES = (
    "--n",
    "--rn",
    "--*",
    "--sponsored",
)
IGNORED = {"icon", "visually-hidden", "button", "c-select--*"}


def defined_classes(build_dir: Path = BUILD) -> set[str]:
    """Every class in a public or nested console stylesheet."""
    found: set[str] = set()
    for sheet in build_dir.rglob("*.css"):
        text = sheet.read_text(encoding="utf-8", errors="ignore")
        for match in SELECTOR_CLASS.finditer(text):
            found.add(match.group(1).replace("\\", ""))
    return found


VAR_MARK = "\x01"
MAX_CLASS_VARIANTS = 256


def _append_fragment(variants: list[str], fragment: str) -> list[str]:
    result = [variant + fragment for variant in variants]
    if len(result) > MAX_CLASS_VARIANTS:
        raise ValueError(
            "A template class attribute has too many conditional variants."
        )
    return result


def _class_variants(
    tokens: list[str], index: int = 0, stops: tuple[str, ...] = ()
) -> tuple[list[str], int]:
    variants = [""]
    while index < len(tokens):
        token = tokens[index]
        if token.startswith("{%"):
            command = token[2:-2].strip().split(maxsplit=1)[0]
            if command in stops:
                return variants, index
            if command == "if":
                branches, index = _conditional_variants(tokens, index + 1)
                variants = [
                    prefix + branch for prefix in variants for branch in branches
                ]
                if len(variants) > MAX_CLASS_VARIANTS:
                    raise ValueError(
                        "A template class attribute has too many conditional variants."
                    )
                continue
            variants = _append_fragment(variants, VAR_MARK)
        elif token.startswith("{{"):
            variants = _append_fragment(variants, VAR_MARK)
        else:
            variants = _append_fragment(variants, token)
        index += 1
    return variants, index


def _conditional_variants(tokens: list[str], index: int) -> tuple[list[str], int]:
    branches: list[str] = []
    options, index = _class_variants(tokens, index, ("elif", "else", "endif"))
    branches.extend(options)
    has_else = False
    while index < len(tokens):
        token = tokens[index]
        command = token[2:-2].strip().split(maxsplit=1)[0]
        index += 1
        if command == "endif":
            if not has_else:
                branches.append("")
            return branches, index
        has_else = has_else or command == "else"
        options, index = _class_variants(tokens, index, ("elif", "else", "endif"))
        branches.extend(options)
    return branches, index


def used_classes(path: Path) -> tuple[set[str], set[str]]:
    """Return (static tokens, dynamic tokens) of a template.

    Conditional branches are expanded independently; ``{{ variable }}`` expressions
    remain dynamic tokens.
    """
    text = path.read_text(encoding="utf-8", errors="ignore")
    static: set[str] = set()
    dynamic: set[str] = set()
    for attr in CLASS_ATTR.findall(text):
        cleaned = re.sub(r"\{#.*?#\}", " ", attr, flags=re.DOTALL)
        variants, _ = _class_variants(TEMPLATE_TOKEN.split(cleaned))
        for variant in variants:
            for chunk in variant.split():
                if VAR_MARK in chunk:
                    dynamic.add(chunk)
                elif re.fullmatch(r"-?[_a-zA-Z][\w-]*", chunk):
                    static.add(chunk)
    return static, dynamic


def missing_dynamic(token: str, defined: set[str]) -> list[str]:
    """Describe the parts of a dynamic token that no stylesheet can match."""
    parts = token.split(VAR_MARK)
    base = parts[0]
    problems: list[str] = []
    if len(parts) > 1:
        suffix = parts[-1]
        if not any(name.startswith(base) and name.endswith(suffix) for name in defined):
            problems.append(f"{base}*{suffix}")
        return problems
    if base and base not in defined:
        problems.append(base)
    return problems


def missing_static(token: str, defined: set[str]) -> bool:
    """Return whether a literal template class has no matching selector."""
    if token in defined:
        return False
    return not (token.endswith("-") and any(name.startswith(token) for name in defined))


def main() -> int:
    """List template classes that no built stylesheet defines."""
    wanted = sys.argv[1:] or ["."]
    defined = defined_classes()
    total_missing = 0
    for sub in wanted:
        for path in sorted((TEMPLATES / sub).rglob("*.html")):
            static, dynamic = used_classes(path)
            missing = sorted(
                token
                for token in static
                if token not in defined
                and token not in IGNORED
                and not token.startswith(IGNORED_PREFIXES)
                and not token.endswith(IGNORED_DYNAMIC_SUFFIXES)
                and missing_static(token, defined)
            )
            for token in sorted(dynamic):
                if (
                    "*" not in token
                    and "--*" not in token
                    and not token.startswith("c-select--")
                    and not token.startswith(IGNORED_PREFIXES)
                ):
                    missing.extend(
                        problem
                        for problem in missing_dynamic(token, defined)
                        if not any(
                            name.startswith(problem.removesuffix("*"))
                            for name in defined
                        )
                    )
            if missing:
                total_missing += len(missing)
                relative = path.relative_to(TEMPLATES).as_posix()
                print(f"{relative}: {' '.join(missing)}")
    print(f"missing class references: {total_missing}")
    return 1 if total_missing else 0


if __name__ == "__main__":
    sys.exit(main())
