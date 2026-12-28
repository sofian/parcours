# `parco build --format markdown`: a CV file for AI agents

## Intent

A CV that an AI model can read easily: attached whole to a Claude or
ChatGPT conversation, or dropped into a local RAG tool (Open WebUI,
AnythingLLM, LM Studio) that splits it into chunks and retrieves the
relevant ones for a local model. Both uses need the same thing: one plain
text file, split by headings, where each entry makes sense by itself.

## Goals

- `parco build --profile <name> --format markdown` writes one `.md` file
  to the build directory.
- The profile decides the content exactly as it does for a PDF: sections,
  order, filters, limits, language, identity variant, citation style,
  date options. No format-specific exception to a profile's settings.
- One line per entry, reading the way `parco list --format markdown`
  already prints it.
- No external dependency: this path never calls RenderCV or Pandoc.

## Non-goals

- No JSON export, no MCP server, no embeddings or index built by `parco`
  (a RAG tool does its own chunking from the Markdown file).
- No bundled "agent" profile. A profile that lists every section without
  limits is a data-repo choice.
- No change to `parco list` or to the RenderCV formats.

## Anti-goals

- Page-layout structure in the file (one paragraph per sub-field, as
  RenderCV's own Markdown has).

## Approaches considered

- **A. Markdown composed by `parco` from the profile** (chosen): serves
  both uses with one file and reuses the line formatting `list` has.
- B. JSON, one record per entry with every field: better for exact
  counting and filtering, about twice the tokens, harder for a model to
  read; `parco query --format json` already covers part of it.
- C. The MCP-DuckDB server planned in SPECS.md: live data, but works
  mainly with Claude and is a larger, post-v1 piece. Can be added later
  without undoing A.
- RenderCV's own Markdown output: mirrors the PDF layout, so it chunks
  badly, and it needs RenderCV installed.

## Design

- **File layout:**

  ```
  # <full name>

  <headline>

  - jane@example.edu
  - https://example.edu

  `cv-academic-fr` · 2026-12-28

  ## <section title>

  ### <subsection title>

  - <entry line>
  - <entry line>
  ```

  The header shows what the profile's identity variant resolves to (name,
  headline, email, phone, website), each line only when set. Contact lines
  and the last line (output name, build date) carry no words, so nothing in
  the header needs translating. Section and
  subsection titles come from `translations.csv`, as for the PDF. A section
  with no rows is left out.
- **Entry lines:** each entry of a section goes through
  `text_format.format_entry_line`, Markdown emphasis kept. A section with
  a `citation_style` prints the formatted citation as the line, as
  `list --format markdown` does, with the same inline note for a citekey
  that does not resolve.
- **Dates:** the profile's `date_style` and `hide_repeated_dates` apply as
  they do for the PDF. With neither set, an entry shows its full readable
  range (`20–22 nov. 2024`), which is what an agent profile wants.
- **Pipeline:** `run_build` keeps its lint gate and `--force`, then
  branches on the format: `markdown` composes the text in the core and
  writes `<output>.md`; the other formats go to RenderCV as today. Section
  selection, ordering, subsections and `subsection_of` nesting reuse what
  `build_rendercv_data` does, so both outputs list the same entries in
  the same order.
- **Core/CLI split:** a core function returns the Markdown string; the CLI
  only passes the format through and prints `Built <path>`. `--format`
  help and `meta.format` accept `markdown`.
- **Error message:** an unsupported format names the supported ones;
  `docx` keeps its Pandoc explanation.
- **Docs:** SPECS.md ("Output formats", "Build", architecture diagram) and
  README's diagram gain the Markdown path.

## Left to the builder

- Where the composing function lives (`core/build.py` or a small new
  module) and how it shares the section loop with `build_rendercv_data`.
- Tests: unit tests on the composed string (header, section and
  subsection headings, citation section, full dates by default,
  `date_style`/`hide_repeated_dates` respected, empty section skipped), one CLI test that
  `--format markdown` writes the file without calling RenderCV.

## After the build (outside this repo)

Add an agent profile to the private data repo (`profiles/agent-fr.yaml`,
`agent-en.yaml`), with the settings that suit an AI reader: `format:
markdown`, every section, no limits, no `date_style`, and
`hide_repeated_dates: false`, so an entry a RAG tool isolates still carries
its own full dates. Then build both files.
