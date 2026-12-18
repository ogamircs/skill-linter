# Skill Linter

Check an agent's `SKILL.md` for conflicting instructions, impossible conditions and broken workflows. Python 3.9+ runs the default checks offline. Add `--llm` for a model-assisted review. The linter reads the skill and checks local paths without executing its commands.

## Quick start

On macOS or Linux, clone the repository and try both examples.

```sh
git clone https://github.com/ogamircs/skill-linter.git
cd skill-linter
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e .
skill-lint examples/clean
skill-lint examples/broken
```

The second example intentionally exits with status 1 and reports four errors and one warning. One finding looks like this

```text
examples/broken/SKILL.md:6  ERROR LOG004  Opposing instructions for “send report”. (see line 5)
  Remove one instruction or state when each applies.
```

Pass a directory containing `SKILL.md`, an individual UTF-8 Markdown file, or `-` for standard input.

```sh
skill-lint /path/to/skill
skill-lint --json --strict /path/to/skill/SKILL.md
cat examples/clean/SKILL.md | python -m skill_linter -
```

Exit status 0 means no errors. Status 1 means errors were found or warnings were found with `--strict`. Status 2 means invalid arguments, unreadable input or an incomplete model review. JSON results include the path, error and warning counts, and a findings array. Lines are one-based.

## Optional semantic review

### Use a signed-in CLI without an API key

Install either Codex CLI or Claude Code and sign in through that CLI. Run the corresponding command from the activated environment.

```sh
skill-lint --llm --provider codex /path/to/skill
skill-lint --llm --provider claude /path/to/skill
```

Both providers use their CLI's default model unless you specify `--model`. Both support `--json` and `--strict`. The linter pipes the skill to the CLI in a temporary directory, removes API key variables for OpenAI, Codex, Anthropic and the linter from the child environment, and validates the structured response. Codex runs in read-only ephemeral mode with user config ignored and its shell disabled. Claude Code runs in print mode with built-in tools and session persistence disabled and strict MCP configuration. The review uses your provider account and may consume subscription usage. CLI failure or a 180-second timeout returns status 2 without switching providers.

### Use the API

With `--llm`, the default provider is `api`. Set `OPENAI_API_KEY` in the environment, then try the example with and without the model.

```sh
skill-lint examples/semantic
skill-lint examples/semantic --llm
skill-lint --llm --model gpt-4.1-mini --json --strict /path/to/skill
```

The example requires anonymity in one section and full names and personal email addresses in another. The offline rules pass it. A successful semantic review should identify an LLM001 conflict between lines 6 and 9.

| Code | What the model checks |
| --- | --- |
| LLM001 | Contradictory obligations across sections, including paraphrases and implied effects |
| LLM002 | Prerequisites that cannot be satisfied or steps that destroy information needed later |
| LLM003 | Missing branches, ambiguous conditions or loops without a viable exit |

The model is asked to identify a concrete failure for each error and classify plausible ambiguities as warnings. Check its cited lines before acting. Results can vary, miss issues or repeat offline findings. The linter validates the response format and line numbers. If review fails, it preserves offline results, exits with status 2 and includes `analysis_error` in JSON.

**Data and cost.** Each `--llm` run sends the entire input, including front matter, code blocks, comments and examples, plus offline finding messages and line numbers. Supporting file contents stay local. The API default is OpenAI's `gpt-4.1-mini` and API charges may apply. Remove secrets before submitting a skill.

For another provider, set `SKILL_LINT_BASE_URL` to an HTTPS API root or a loopback HTTP root such as `http://127.0.0.1:8000/v1`. The server must accept `/chat/completions` with [strict JSON Schema output](https://developers.openai.com/api/docs/guides/structured-outputs). Select a supported model with `--model`. Set `SKILL_LINT_API_KEY` if authentication is needed. This key takes precedence. The linter uses `OPENAI_API_KEY` only for the default OpenAI endpoint.

## Offline checks

| Code | What triggers it | Severity |
| --- | --- | --- |
| LOG001 | Impossible numeric bounds such as `If x > 5 and x <= 5, stop.` | Error |
| LOG002 | A retry or repeat directive without a recognized limit in the paragraph | Warning |
| LOG003 | Conflicting exclusive formats such as `Always return only JSON` and `Must output XML only` | Error for firm requirements, otherwise warning |
| LOG004 | Opposite directives with matching actions, such as `Always ask` and `Never ask` | Error for firm requirements in the same scope, warning for possible exceptions or weaker language |
| FLOW001 | Duplicate step numbers | Error for explicit labels, warning for ambiguous lists |
| FLOW002 | Reference to a missing step | Error |
| FLOW003 | Circular prerequisites or unconditional jumps | Error |
| REF001 | Missing Markdown link target or directly instructed inline path under scripts, references or assets | Warning |
| META001–004 | Missing delimiters, malformed YAML, invalid name or description, or no instruction text | Error |

## How to interpret a report

These are deterministic English-language checks. A clean report cannot establish that every instruction is consistent. Review warnings in context, especially when two sections describe different modes.

- Put each directive on its own line. The analyzer compares normalized wording and recognizes simple conditions introduced by if, when or unless. Different nonempty conditions are treated as separate cases. Paraphrases, wrapped sentences and overlapping conditions can escape detection.
- Use explicit labels such as `Step 1:` or a single top-level ordered list. Explicit labels take precedence. Prerequisites such as `Requires step 2` and jumps such as `Go to step 2` are checked in separate graphs. Conditional jumps are excluded from cycle detection.
- Fenced code, block quotes and sections headed Examples are skipped. Instructions inside supporting files are outside the analysis. Local path checks require a skill directory or file path.

## Python API and tests

```python
from pathlib import Path
from skill_linter import lint

path = Path("examples/broken/SKILL.md")
for finding in lint(path.read_text(encoding="utf-8"), root=path.parent):
    print(finding.line, finding.severity, finding.message, finding.fix)
```

Run `python -m unittest discover -s tests` in the activated environment.
