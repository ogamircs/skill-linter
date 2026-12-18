import re
from graphlib import CycleError, TopologicalSorter

from .document import Block, Finding

LABEL = re.compile(r"^step\s+(\d+)\b[.:)\s–—-]*", re.IGNORECASE)
REFERENCE = re.compile(r"\bstep\s+(\d+)\b", re.IGNORECASE)
DEPENDENCY = re.compile(
    r"\b(?:depends? on|requires?|after|only after)\s+$", re.IGNORECASE
)
JUMP = re.compile(
    r"^(?:go (?:back )?to|jump to|return to|repeat|resume at)\s+$", re.IGNORECASE
)


def check_workflow(blocks, report):
    blocks = [
        Block(b.line + i, line.strip(), b.section, b.number if i == 0 else None)
        for b in blocks
        for i, line in enumerate(b.text.splitlines())
    ]
    explicit = any(LABEL.match(b.text) for b in blocks)
    if not explicit and not any(REFERENCE.search(b.text) for b in blocks):
        return
    labels = {}
    refs = []
    current = None
    ambiguous = set()
    for block in blocks:
        label = LABEL.match(block.text)
        number = int(label[1]) if label else (None if explicit else block.number)
        body = block.text[label.end() :] if label else block.text
        if number is not None:
            current = number
            if number in labels:
                ambiguous.add(number)
                report(
                    Finding(
                        block.line,
                        "error" if explicit else "warning",
                        "FLOW001",
                        f"Step {number} has multiple definitions.",
                        "Give each referenced step a unique label.",
                        labels[number],
                    )
                )
            labels[number] = block.line
        for match in REFERENCE.finditer(body):
            before = body[: match.start()].strip().lower()
            after = body[match.end() :].strip().lower()
            line = block.line
            refs.append((current, int(match[1]), line, before, after))

    graphs = {"dependency": {}, "jump": {}}
    locations = {}
    for src, dst, line, before, after in refs:
        if dst not in labels:
            report(
                Finding(
                    line,
                    "error",
                    "FLOW002",
                    f"Step {dst} is undefined.",
                    "Correct the reference or add the missing step.",
                )
            )
            continue
        if src is None or src in ambiguous or dst in ambiguous:
            continue
        if re.search(
            r"\b(if|when|unless|may|optional|never|not|until|otherwise)\b",
            before + " " + after,
        ):
            continue
        if DEPENDENCY.search(before + " "):
            kind = "dependency"
        elif JUMP.fullmatch(before + " ") and after in ("", "."):
            kind = "jump"
        else:
            continue
        graphs[kind].setdefault(src, set()).add(dst)
        locations[kind, src, dst] = line

    for kind, graph in graphs.items():
        while graph:
            try:
                TopologicalSorter(graph).prepare()
                break
            except CycleError as exc:
                cycle = exc.args[1][::-1]
                a, b = cycle[:2]
                route = " → ".join(map(str, cycle))
                report(
                    Finding(
                        locations[kind, a, b],
                        "error",
                        "FLOW003",
                        f"Circular {kind} between steps {route}.",
                        "Break the dependency or specify an exit condition.",
                        labels[b],
                    )
                )
                graph[a].remove(b)
