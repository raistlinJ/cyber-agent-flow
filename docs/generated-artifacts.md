# Generating reusable artifacts from analysis

Each completed analysis has its own checklist in **Recommendations → Artifact Generation**. Use **Open Artifact Generation** on an analysis to go straight to its briefs and generation jobs. Older session items with no identifiable source appear separately. Within a checklist, choose **Create custom artifact** or review a document recommendation. Choose its format, name, provider, endpoint, and model. Pi returns a file bundle that CAF validates and saves with the source session and generation record.

| Type | Generated files | Checks |
| --- | --- | --- |
| MCP Tool | `manifest.json`, Python implementation, `README.md`, fixture suite | File validation, Docker fixture tests, reviewer approval |
| Markdown Playbook | `playbook.md` | Nonempty Markdown file |
| Markdown Document | `document.md` | Nonempty Markdown file |
| RAG Document | `document.md`, `metadata.json`, `chunks.jsonl` | Title/summary/tags, source-derived chunks |
| Reusable Template | `TEMPLATE.md`, `README.md` | `{{variable_name}}` placeholders and their documentation |
| Structured JSON | `data.json`, `README.md` | Nonempty JSON object/array, accompanying documentation |
| Agent Skill | `SKILL.md`, optional text references | Frontmatter and instruction-only file validation |

Use **Delete recommendation** to remove one brief from its checklist. **Delete analysis** removes the selected analysis, its Markdown export, and its checklist. Both actions preserve generated artifacts, the source session, and generation records. **Remove job from list** hides an individual job from generation tracking.

To remove one or more items, check their deletion boxes and click **Delete selected**. The confirmation lists each item and what removing it does. A failed deletion leaves that item selected for retry.

## Library and storage

Open **Configuration → Artifacts** to see generated output. Under **Generated MCP Tools**, the checkbox beside each name selects the tool for deletion. Toggle **Use in session** to include an approved tool in the next session. Playbooks can also be enabled for live sessions. **Documents & Reusable Assets** provides **Preview**,
**Download ZIP**, **Validate**, and **Ask Pi or edit** for document formats.
The preview displays source text without executing or rendering generated HTML. **Delete artifact** removes the selected library files and their current approval or validation after confirmation. The source analysis, generation jobs, and Docker test reports are retained.

Storage locations:

- MCP tools: `plugins/mcp_tools/<name>/`
- Playbooks: `plugins/playbooks/<name>.md`
- Other types: `plugins/artifacts/<kind>/<name>/`
- Document validation reports: `plugins/validation_results/<kind>/<name>.json`
- Generation and conversation records: `runs/<run_id>/plugin_jobs/`

Packages include a controller-written `PROVENANCE.md` with source session and prompt.
For playbooks this is stored as `<name>.PROVENANCE.md` beside the document. ZIP exports
place all files, including provenance, inside a `<name>/` folder. Existing artifacts
are not overwritten without the API's explicit `overwrite: true` flag.

Generated agent skills are available for preview, export, format validation, and Pi editing. Generated MCP tools can process local files, run declared host commands, or make policy-scoped network requests. Review the source brief, files, and result in **Configuration → Artifacts → Generated MCP Tools**, then approve the passing fingerprint to enable the tool for later authorized CAF sessions. Their fixture tests establish behavior on the checked fixtures; they do not establish an evaluation improvement. A recommendation remains pending until its generated implementation is reviewed as a match. The existing `nmap_timeout_aware_batch` and `local_subnet_discovery` recommendations have no approved artifacts yet.

## RAG documents

The model creates a knowledge document and metadata containing `title`, `summary`,
and `tags`. The controller derives `chunks.jsonl`, with stable chunk IDs, source file,
title, and chunk text copied from `document.md`. Chunks are at most 1,800 characters
and split at nearby whitespace where possible. IDs include the document name, chunk
index, and a text digest.

Download the ZIP and pass its JSONL to your ingestion pipeline. The app does not yet
provide a vector index, embedding generation, or retrieval service. These are text
exports for RAG ingestion; Word/PDF exports are not included. Format validation checks
chunk consistency, not the truth of generated claims. Review the document against
its recorded source analysis before adding it to a knowledge base.

## Editing and rechecking

**Ask Pi or edit** shows the original prompt and previous turns. Pi receives the current document, latest validation results, and your new instructions. After an edit, click **Validate** to refresh the report. RAG edits regenerate chunks automatically. Failed edits leave the previous artifact intact.

## Handoff to the separate evaluator

Generation, editing and validation belong to the main CAF application. The separate
`cyber-agent-flow-eval` application consumes selected artifacts; it does not invoke
these generation APIs or repair candidates during trials.

After development, select a version with current validation/test reports and archive
its source and provenance. Configure generated tools through an explicit native MCP
catalog and tool selection, and documents through `guidance_files`. Files in the
artifact library are not automatically loaded by the evaluator. Skills are plain
instruction text unless you explicitly prepare additional references; RAG packages
do not activate retrieval, and templates are not automatically filled.

See [the complete generation-to-evaluation workflow](artifact-evaluation-workflow.md)
for freezing dependencies, comparing conditions, and keeping held-out answers out of
the generated material. A valid format or passing tool test is not an efficacy result.

## API and extensions

- `GET /api/artifacts/types` returns supported types and generation contracts.
- `POST /api/scaffolding/generate` accepts `kind`, `run_id`, `asset_name`, inference
  settings, and optional `instructions`. Add `analysis_job_id` to generate directly
  from a successful analysis in that session instead of an existing scaffold.
- `GET /api/plugins` includes an `artifacts` collection for document types.
- `GET /api/artifacts/<kind>/<name>` previews files and validation status.
- `GET /api/artifacts/<kind>/<name>/download` exports the ZIP package.
- `POST /api/artifacts/<kind>/<name>/validate` validates the saved package.
- `GET/POST /api/artifacts/<kind>/<name>/conversation` restores/continues editing
  using a revision and file fingerprint to reject stale edits.

`artifact_catalog.py` defines the format catalog, prompts, and validators. Adding a
document kind requires a contract and validator; the type picker and recommendation
groups use that catalog. `artifact_store.py` handles document storage and reports.
