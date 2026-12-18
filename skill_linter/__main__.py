import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path

from . import lint
from .llm import DEFAULT_MODEL, AnalysisError, analyze


def main():
    parser = argparse.ArgumentParser(
        description="Check an agent skill for logical flaws."
    )
    parser.add_argument("path", help="Skill folder, Markdown file, or - for stdin")
    parser.add_argument(
        "--json", action="store_true", help="Print machine-readable results"
    )
    parser.add_argument("--strict", action="store_true", help="Fail on warnings too")
    parser.add_argument(
        "--llm",
        action="store_true",
        help="Send skill text to the configured model for additional semantic checks",
    )
    parser.add_argument(
        "--provider",
        choices=["api", "codex", "claude"],
        help="LLM backend (default api)",
    )
    parser.add_argument(
        "--model",
        help=f"Model for --llm (default {DEFAULT_MODEL} for API or CLI default)",
    )
    args = parser.parse_args()
    if (args.model or args.provider) and not args.llm:
        parser.error("--model and --provider require --llm")
    path = Path(args.path)
    try:
        if args.path == "-":
            source = sys.stdin.read()
        else:
            if path.is_dir():
                path /= "SKILL.md"
            source = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        parser.error(str(exc))

    findings = lint(source, None if args.path == "-" else path.parent)
    failure = None
    if args.llm:
        try:
            findings.extend(
                analyze(
                    source, findings, model=args.model, provider=args.provider or "api"
                )
            )
            findings.sort(key=lambda f: (f.line, f.code))
        except AnalysisError as exc:
            failure = str(exc)
            print(f"LLM review failed. {failure}", file=sys.stderr)
    errors = sum(f.severity == "error" for f in findings)
    warnings = len(findings) - errors
    if args.json:
        print(
            json.dumps(
                {
                    "path": str(path),
                    **({"analysis_error": failure} if failure else {}),
                    "errors": errors,
                    "warnings": warnings,
                    "findings": [asdict(f) for f in findings],
                },
                indent=2,
            )
        )
    else:
        for f in findings:
            related = f" (see line {f.related_line})" if f.related_line else ""
            print(
                f"{path}:{f.line}  {f.severity.upper()} {f.code}  {f.message}{related}"
            )
            print(f"  {f.fix}")
        print(f"{errors} error(s), {warnings} warning(s)")
    if failure:
        return 2
    return int(bool(errors or (args.strict and warnings)))


if __name__ == "__main__":
    sys.exit(main())
