import re
from dataclasses import dataclass

import yaml
from markdown_it import MarkdownIt


@dataclass(frozen=True)
class Finding:
    line: int
    severity: str
    code: str
    message: str
    fix: str
    related_line: int = None


@dataclass(frozen=True)
class Block:
    line: int
    text: str
    section: tuple
    number: int = None


class MetadataLoader(yaml.SafeLoader):
    def construct_mapping(self, node, deep=False):
        seen = set()
        for key, _ in node.value:
            if key.value in seen:
                raise yaml.YAMLError(f"Duplicate field {key.value!r}")
            seen.add(key.value)
        return super().construct_mapping(node, deep)


def frontmatter(lines, report):
    if not lines or lines[0].rstrip() != "---":
        report(
            Finding(
                1,
                "error",
                "META001",
                "Missing YAML front matter.",
                "Add name and description between two --- lines.",
            )
        )
        return 0
    end = next((i for i in range(1, len(lines)) if lines[i].rstrip() == "---"), None)
    if end is None:
        report(
            Finding(
                1,
                "error",
                "META001",
                "Unclosed front matter.",
                "Add --- before the instructions.",
            )
        )
        return 1
    try:
        data = yaml.load("\n".join(lines[1:end]), Loader=MetadataLoader)
    except (yaml.YAMLError, TypeError, ValueError, RecursionError) as exc:
        mark = getattr(exc, "problem_mark", None)
        report(
            Finding(
                2 + (mark.line if mark else 0),
                "error",
                "META002",
                f"Invalid YAML. {getattr(exc, 'problem', str(exc))}",
                "Use a YAML mapping with unique keys.",
            )
        )
    else:
        for key in ("name", "description"):
            value = data.get(key) if isinstance(data, dict) else None
            if not isinstance(value, str) or not value.strip():
                report(
                    Finding(
                        1,
                        "error",
                        "META003",
                        f"Missing or invalid {key}.",
                        f"Provide a nonempty string for {key}.",
                    )
                )
    return end + 1


def blocks(source, report):
    lines = source.lstrip("\ufeff").splitlines()
    offset = frontmatter(lines, report)
    tokens = MarkdownIt().parse("\n".join(lines[offset:]))
    headings = {}
    lists = []
    quoted = 0
    pending = None
    for i, token in enumerate(tokens):
        kind = token.type
        if kind.startswith("blockquote_"):
            quoted += token.nesting
        elif quoted:
            continue
        elif kind == "ordered_list_open":
            lists.append(int(token.attrGet("start") or 1))
        elif kind == "bullet_list_open":
            lists.append(None)
        elif kind == "list_item_open":
            if len(lists) == 1 and lists[0] is not None:
                pending = lists[0]
                lists[0] += 1
        elif kind in ("ordered_list_close", "bullet_list_close"):
            lists.pop()
        elif kind == "list_item_close":
            pending = None
        elif kind == "inline":
            text = re.sub(r"\*\*|__", "", token.content).strip()
            line = token.map[0] + offset + 1
            if tokens[i - 1].type == "heading_open":
                level = int(tokens[i - 1].tag[1])
                headings = {k: v for k, v in headings.items() if k < level}
                headings[level] = text.lower()
                if not re.match(r"step\s+\d+\b", text, re.IGNORECASE):
                    continue
            if any(
                re.match(r"(?:examples?|counterexamples?|sample output)\b", h)
                for h in headings.values()
            ):
                continue
            if text and not re.match(r"examples?\s*:", text, re.IGNORECASE):
                yield Block(line, text, tuple(headings.values()), pending)
            pending = None
