![MCP Contract Inspector — Oncilla Digital Archive, illustrative cover](docs/brand/cover.jpg)

**[Interactive sample report](https://oncillaa.github.io/mcp-inspector/index.html)** · **[Download release v0.2.0](https://github.com/Oncillaa/mcp-inspector/releases/tag/v0.2.0)** · [CI tests](https://github.com/Oncillaa/mcp-inspector/actions/workflows/test.yml)

# MCP Contract Inspector

**Know what changed in a tool catalog before connecting a client.**

A small, dependency-free Python CLI that inspects saved MCP tool definitions and compares two exports for compatibility changes. It never connects to a server, loads a resource, follows a schema reference, invokes a tool, or sends anything to an LLM.

[Русский README →](README.ru.md)

[Portable startup instructions (Windows/Linux)](START-HERE.md)

## Visual report

![Real desktop screenshot of the bundled synthetic example](docs/screenshot.png)

Generate a standalone HTML file and open it in your browser:

```sh
python -m mcp_inspector diff examples/v1.json examples/v2.json --format html --fail-on never > report.html
```

Filter findings by severity, search rules/names/paths, and review the exact counts even offline. The HTML report uses the same analysis and exit thresholds as the terminal and JSON output; it contains no external assets, analytics or remote requests. [Download the included sample HTML](examples/report.html) and open it locally, or view the [mobile screenshot](docs/screenshot-mobile.png). All screenshots are from the actual generated report using bundled fictional inputs. Review real input-derived report content before sharing.

## 30-second example

Python 3.10+; run from this repository, no installation needed:

```sh
python -m mcp_inspector inspect examples/v1.json
python -m mcp_inspector diff examples/v1.json examples/v2.json
```

The example diff intentionally exits with code 1:

```text
MCP Contract Inspector | 0 error · 3 breaking · 2 review · 2 info

[BREAKING] current_revision (diff)
  tool.removed: Previously declared tool is missing.
  /name

[BREAKING] lookup_catalog (diff)
  schema.required: Field presence guarantee changed.
  /inputSchema/required/category

[BREAKING] lookup_catalog (diff)
  schema.values: Enum/const domain changed.
  /outputSchema/properties/state
```

[Complete output](examples/report.txt) also shows changed annotations and newly declared properties. All examples are fictional; no server or account involved.

## Inputs and automation

Supply a local JSON file (maximum 4 MiB) containing one of:

- An array of tool definitions.
- An object containing a `tools` array.
- A successful JSON-RPC 2.0 envelope containing `result.tools` (when `resultType` is present, it must be `complete`).

Export all pages before comparing. A nonempty `nextCursor` is an error because comparing a partial export could falsely report missing tools. The inspector does not fetch another page. Compare exports belonging to the same server and permission scope.

```sh
# Machine-readable report
python -m mcp_inspector diff before.json after.json --format json

# Also fail on issues requiring human review
python -m mcp_inspector inspect exported-tools.json --fail-on review

# Report-only policy (structural errors still fail)
python -m mcp_inspector diff before.json after.json --fail-on never

# Optional console entry point; runtime has no third-party dependencies
python -m pip install .
mcp-inspector --help
```

Exit codes: **0** = selected threshold not reached; **1** = breaking finding (default), or review finding when using `--fail-on review`; **2** = input/structure error or unsupported parsing limit. Findings are sorted and carry rule ID, tool name, source, pointer-like path, level and explanation. The JSON report has a version, counts and findings. Review report contents before sharing; names and field paths reflect the input files, although description and annotation values are not copied.

## Coverage

| Rule | Meaning |
|---|---|
| Name | Recommended ASCII characters and length; case-sensitive identity; duplicate name blocks ambiguous diff |
| Input/output schema | Supported JSON Schema 2020-12 shape checks; root input object guidance; non-object structured outputs accepted |
| Required | New mandatory input or lost output presence guarantee = breaking |
| Types, enums, const, bounds | Contract narrowing on input or widening on output = breaking |
| Properties, arrays, extra properties | Recursive comparison; added/removed declarations and complex changes may require review |
| Metadata | Description, annotations, execution metadata and other field changes = review |
| Annotations | Check basic shape and report that claims are unverified; never use hints as permission |

A required property without a local declaration is reviewed, not called invalid: other schema constructs can legitimately define it. Naming recommendations are not enforced as syntax errors. Duplicate tool identities are a comparison-blocking ambiguity. A schema shape error suppresses the diff.

### Not a security scanner or proof of compatibility

- No network, server execution, permission grants, live API calls, reference resolution, LLM or automatic fixes.
- This is a deliberately bounded static **subset**, not full JSON Schema validation or a logic solver. Unmodeled keywords such as `$ref`, compositions, `pattern`, `format`, custom vocabularies and other dialects get review findings, even when unchanged. Known nested changes below unmodeled ancestor constraints are downgraded to review. Interactions across all constraints are not proven. Pure boolean-schema flips are directional; boolean/object transitions require review. A tighter constraint might be redundant, and a tolerant client might ignore newly allowed results.
- Annotation flags and tool descriptions may misrepresent behavior. No malware or prompt-injection detection, no verification that runtime code matches an export. Metadata changes can affect prompting even if the request shape is unchanged.
- Limitations include the 4 MiB file limit, 64 levels of traversed schema nesting, numeric literals up to 512 characters with exponent and adjusted exponent bounded to ±1024 (parsed exactly rather than via binary floats), no remote schemas, no multi-server identity reconciliation, no inference about renamed tools. A clean report only means the implemented checks did not flag something.

## Tests

```sh
python -m unittest discover -s tests -v
```

Unit and CLI coverage includes incomplete exports, duplicate identities, malformed schema, local review of opaque references, numeric equality, input/output direction, annotation differences, terminal control escaping and exit codes.

## References

The design uses the official [MCP tools specification (2026-07-28)](https://modelcontextprotocol.io/specification/2026-07-28/server/tools), including broader output schemas described in its [changelog](https://modelcontextprotocol.io/specification/2026-07-28/changelog). Older exports without a result type are also accepted, as in the [2025-11-25 version](https://modelcontextprotocol.io/specification/2025-11-25/server/tools). The [MCP project's explanation of tool annotation limits](https://blog.modelcontextprotocol.io/posts/2026-03-16-tool-annotations/) motivates treating annotations as claims. GitHub's [MCP server announcement](https://github.blog/changelog/2025-04-04-github-mcp-server-public-preview/) illustrates why stable tool contracts matter in developer workflows. These describe the ecosystem, not a claim of market demand for this independent project.

[MIT license](LICENSE).
