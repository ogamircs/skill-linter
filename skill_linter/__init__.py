"""Offline analysis of agent skill instructions."""

import re
from pathlib import Path

from .document import Finding, blocks
from .logic import check_logic
from .workflow import check_workflow


def lint(source: str, root=None) -> list[Finding]:
    findings = []
    body = list(blocks(source, findings.append))
    if not body:
        findings.append(
            Finding(
                1,
                "error",
                "META004",
                "No instructions found.",
                "Add a workflow outside code blocks and examples.",
            )
        )
    check_workflow(body, findings.append)
    check_logic(body, findings.append)
    if root is not None:
        for block in body:
            for match in re.finditer(
                r"(?:\]\(|`)(?:\./)?((?:scripts|references|assets)/[\w./-]+)(?=[)#`])",
                block.text,
            ):
                prefix = block.text[: match.start()]
                if match[0].startswith("`") and not re.search(
                    r"^(?:(?:always|must|you must) )?(?:read|open|run|load|use|consult|execute) (?:python3? |bash )?$",
                    prefix.split("\n")[-1],
                    re.IGNORECASE,
                ):
                    continue
                path = match[1]
                if ".." not in Path(path).parts and not (Path(root) / path).exists():
                    findings.append(
                        Finding(
                            block.line + block.text.count("\n", 0, match.start()),
                            "warning",
                            "REF001",
                            f"Missing local resource {path}.",
                            "Bundle the resource or update its path.",
                        )
                    )
    return sorted(findings, key=lambda f: (f.line, f.code))
