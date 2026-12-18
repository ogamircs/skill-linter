import re
from decimal import Decimal

from .document import Finding
from .workflow import LABEL

DIRECTIVE = re.compile(
    r"^(?:(?:you|the agent|agent) )?"
    r"(?P<mode>must never|must not|do not|don't|never|always|must always|must|"
    r"should not|should|avoid|required to) +(?P<action>.+)$"
)
GUARD = re.compile(r"^(if|when|unless) (.+?)(?:,|:| then)\s*(?:then )?(.+)$")
SUFFIX = re.compile(r"^(.+?) (if|when|unless) (.+)$")
BOUND = re.compile(r"\b([a-z_]\w*)\s*(>=|<=|==|!=|>|<|=)\s*(-?\d+(?:\.\d+)?)\b")
RETRY = re.compile(r"^(?:(?:always|must|keep) )?(?:retry(?:ing)?|repeat|try again)\b")
LIMIT = re.compile(
    r"\b(?:once|twice|up to|at most|limit|maximum|max|timeout|deadline|stop|give up|"
    r"(?:\d+|one|two|three|four|five) (?:more )?(?:times?|attempts?|retries|seconds?|minutes?))\b"
)


def statements(blocks):
    for block in blocks:
        for index, row in enumerate(block.text.splitlines()):
            row = LABEL.sub("", row.replace("`", "")).lower().replace("’", "'")
            for part in re.split(
                r"(?<=[.!?;])\s+|,? (?:but|and) (?=never |always |must |do not )", row
            ):
                text = " ".join(part.strip(" .;!").split())
                if text:
                    yield block, block.line + index, text


def split_guard(text):
    prefix = GUARD.match(text)
    if prefix:
        word, condition, action = prefix.groups()
    else:
        suffix = SUFFIX.match(text)
        if not suffix:
            return "", text
        action, word, condition = suffix.groups()
    return ("unless " if word == "unless" else "if ") + condition, action


def impossible(condition):
    if not condition.startswith("if ") or " or " in condition:
        return False
    # Intersect simple numeric comparisons joined by AND.
    ranges = {}
    for clause in condition[3:].split(" and "):
        match = BOUND.fullmatch(clause)
        if not match:
            continue
        name, op, raw = match.groups()
        value = Decimal(raw)
        low, high, excluded = ranges.get(
            name, ((Decimal("-Infinity"), False), (Decimal("Infinity"), False), set())
        )
        if op in (">", ">=", "=", "=="):
            low = max(low, (value, op == ">"))
        if op in ("<", "<=", "=", "=="):
            high = min(high, (value, op != "<"))
        if op == "!=":
            excluded.add(value)
        if low[0] > high[0] or (
            low[0] == high[0] and (low[1] or not high[1] or low[0] in excluded)
        ):
            return True
        ranges[name] = low, high, excluded
    return False


def check_logic(blocks, report):
    seen = {}
    formats = {}
    for block, line, text in statements(blocks):
        guard, command = split_guard(text)
        if impossible(guard):
            report(
                Finding(
                    line,
                    "error",
                    "LOG001",
                    f"Condition cannot be true ({guard}).",
                    "Choose overlapping bounds or use an alternative branch.",
                )
            )
        if RETRY.match(command) and not LIMIT.search(block.text.lower()):
            report(
                Finding(
                    line,
                    "warning",
                    "LOG002",
                    "Retries may continue indefinitely.",
                    "Specify an attempt limit or deadline and what happens on failure.",
                )
            )
        match = DIRECTIVE.match(command)
        action = match["action"] if match else command
        mode = match["mode"] if match else ""
        prohibited = mode in (
            "must never",
            "must not",
            "do not",
            "don't",
            "never",
            "should not",
            "avoid",
        )
        soft = mode.startswith("should") or mode == "avoid" or not mode
        if not prohibited:
            output = re.fullmatch(
                r"(?:return|output|respond (?:with|in)) (?:only (\w+)|(\w+) only)",
                action,
            )
            if output:
                fmt = output[1] or output[2]
                if fmt in {"json", "xml", "yaml", "csv", "markdown", "html"}:
                    key = (block.section, guard)
                    previous, origin, weak = formats.setdefault(key, (fmt, line, soft))
                    if previous != fmt:
                        report(
                            Finding(
                                line,
                                "warning" if weak or soft else "error",
                                "LOG003",
                                f"Exclusive output formats conflict ({previous} and {fmt}).",
                                "Choose one format or define separate conditions.",
                                origin,
                            )
                        )
        if not match and not re.match(
            r"^(send|return|run|use|ask|delete|write|read|call|skip|output|include|publish|execute|save|upload|create|modify|share|validate|deploy|install|require)\b",
            action,
        ):
            continue
        action = re.sub(r"\b(?:the|a|an) ", "", action)
        entries = seen.setdefault(action, {})
        for (scope, other_guard, negative), (origin, weak) in entries.items():
            if negative == prohibited or (
                guard and other_guard and guard != other_guard
            ):
                continue
            uncertain = weak or soft or scope != block.section or guard != other_guard
            report(
                Finding(
                    line,
                    "warning" if uncertain else "error",
                    "LOG004",
                    f"Opposing instructions for “{action}”.",
                    "Remove one instruction or state when each applies.",
                    origin,
                )
            )
            break
        entries[block.section, guard, prohibited] = line, soft
