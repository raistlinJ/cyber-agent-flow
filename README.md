# CyberAgentFlow

A privacy-preserving, fully localized agentic penetration testing platform designed for deep telemetry and methodology research. CyberAgentFlow bridges the gap between Large Language Models (LLMs) and native cybersecurity toolchains via the Model Context Protocol (MCP).

More than just a command-execution wrapper, CyberAgentFlow acts as a **cybersecurity workflow engine**. It meticulously collects data across live engagements—including LLM reasoning trajectories, raw tool outputs, network captures, and analyst keystrokes. This rich telemetry enables security teams to analyze operator workflows, identify bottlenecks, and continuously engineer improvements (such as custom MCP tools and tailored prompt strategies) both *during* live cyber analysis events and *after* in post-mortem reviews.

Unlike cloud-dependent conversational hacking tools, this platform ensures that your proprietary network layouts, vulnerability telemetry, and zero-day discoveries **never leave your perimeter** — everything is orchestrated through a local LLM instance (such as Ollama).

---

## Interfaces

| Interface | Description | Documentation |
|-----------|-------------|---------------|
| **WebUI** | Browser-based dashboard with live chat, session browser, and analysis tools | *This document* |
| **Terminal CLI** | Full-featured REPL with persistent split-screen UI, slash commands, and tab completion | [docs/cli.md](docs/cli.md) |
| **Case artifact study** | Run, analyze and repeat an offline two-flag ScenarioForge case with configurable artifacts | [Sealed case-file study](docs/evidence-study.md) |
| **Separate evaluation CLI** | Headless experimentation application sharing the agent engine; YAML trials, ScenarioForge import and datasets | [docs/experiments.md](docs/experiments.md) |
| **SSH Server** | Remote-access CLI server — connect from anywhere with `ssh -p 2222 user@host` | [docs/server.md](docs/server.md) |

---

## Core Capabilities

For the complete **generate → test/validate → freeze → evaluate** workflow, see
[Artifacts and evaluation](docs/artifact-evaluation-workflow.md). The main CAF
application creates and tests artifacts; the separate `cyber-agent-flow-eval`
project consumes them for controlled comparisons. Configure its `engine.path` to
this CAF checkout; both reuse the same engine.

- **Fully Localized Execution** — Runs entirely on your local machine or trusted VM. Optional API key auth is supported for authenticated Ollama-compatible endpoints, but credentials stay local and are never written into run logs.
- **Agentic Tool Execution** — The LLM autonomously triggers local Kali Linux utilities (`nmap`, `tshark`, `arpspoof`, etc.) via the MCP server and integrates raw output directly into its reasoning loop.
- **Synchronous Subprocess Blocking** — Prevents LLM hallucinations by forcing the agent to wait for long-running processes to complete in the foreground.
- **Comprehensive Audit Trails** — Structured JSON event logs and human-readable Markdown transcripts for every session, saved under `runs/<run_id>/`.
- **Human-in-the-Loop (HITL) Annotations** — Insert timestamped notes mid-execution to guide the agent or flag data for later review.
- **Live Span Analysis** — Analyze the last *N* minutes of a live engagement with a one-shot LLM inference to generate rapid pivoting strategies.
- **Post-Mortem Session Analysis** — Feed a completed session transcript back into the LLM to auto-generate narrative summaries, highlight critical vulnerabilities, and identify methodological optimizations.
- **Session Archiving** — Download entire session directories (artifacts, tool schemas, transcripts) as self-contained ZIP archives without interrupting an active session.
- **User Keylogger** — Optional browser and system-wide keystroke logging for interaction pattern analysis.

---

## Architecture

```
┌─────────────────────────────────────────────────────┐
│  WebUI  (HTML/JS/CSS)                               │
│  Browser dashboard — live chat, session browser     │
└──────────────────────────┬──────────────────────────┘
                           │ SSE / REST
┌──────────────────────────▼──────────────────────────┐
│  Flask Middleware  (app.py)                         │
│  RESTful routing + Server-Sent Events stream        │
└──────────────────────────┬──────────────────────────┘
                           │
┌──────────────────────────▼──────────────────────────┐
│  MCP Client Engine  (mcp_client.py)                 │
│  Context management, LLM calls, tool dispatch       │
└────────────┬──────────────────────────┬─────────────┘
             │                          │
┌────────────▼────────────┐  ┌──────────▼──────────────┐
│  LLM Backend (Ollama)   │  │  MCP Server (mcp_kali)  │
│  Local or proxied model │  │  Kali tool wrappers     │
└─────────────────────────┘  └─────────────────────────┘
```

---

The architecture above shows the main WebUI path. The separate evaluator enters
the shared engine through its own execution adapter, bypassing Flask and using its own
YAML configuration, workers, records and scoring. See the
[application-boundary diagram](../cyber-agent-flow-eval/docs/artifact-evaluation-workflow.md#main-application-versus-evaluator).
For the full host workflow, use
[`cyber-agent-flow-orchestrator`](../cyber-agent-flow-orchestrator/README.md):
ScenarioForge deployment/export → configured artifact generation/testing → frozen
condition artifacts → `cyber-agent-flow-eval` trials and datasets. The orchestrator
and evaluator coordinator run on the Proxmox host; CAF and the thin evaluation
worker run in participant-vm. CAF still owns the engine, tool execution and artifact
APIs. Standalone evaluator execution remains supported.
For the evaluator's Proxmox execution layer, see the updated
[ScenarioForge / CAF evaluation figure](scenarioforge_cyber-agent-flow.png) and
[three simple experiments](../cyber-agent-flow-eval/examples/README.md).
The [evaluation flow diagram](scenarioforge_cyber-agent-flow-eval.png) shows how
the orchestrator delegates trial scheduling, guest execution and private scoring
to the evaluator while keeping artifact preparation outside scored trials.

## Requirements

- **OS**: Kali Linux (recommended) or any Debian-based distribution with standard security tools installed
- **Python**: 3.10+
- **LLM Provider**: [Ollama](https://ollama.com/) or another Ollama-compatible endpoint
- **Model**: A capable tool-calling model (e.g. `ollama pull llama3` or `qwen3-coder`)

### Optional: local recurrent SSM Network Watcher

The `codex/ssm-llamacpp-stream-analyzer` branch adds a local stream engine for
the Network Watcher. It loads a llama.cpp-supported recurrent/SSM GGUF through
`llama-cpp-python`, keeps bounded state per network flow, and scores normalized
packet events immediately rather than posting packet batches to a chat API.

Install its optional runtime with the accelerator-specific build configuration
that matches the machine hosting the watcher:

```bash
pip install -r requirements-ssm.txt
```

In Watcher → Setup → Network, select **Local recurrent SSM
(llama-cpp-python)** and provide the GGUF path on the machine running the app.
Standard transformer GGUF files are rejected for this path because they do not
provide the intended bounded recurrent state per flow.

The same provider/model selector remains available for model discovery. It
labels models as likely recurrent SSM, hybrid/verify, not SSM, or unknown based
on provider metadata. This is advisory: a normal chat-completions endpoint does
not expose persistent per-flow state. For remote execution, expose a stream
service at `POST /v1/ssm/events` that accepts
`{"model", "flow_key", "event"}` and returns at least
`{"score": 0.0..1.0}` (optionally `flow_key` and `active_flows`).

The Network Watcher can also consume a running Suricata deployment through its
newline-delimited EVE JSON output. In Watcher → Setup → Network, choose
**Suricata EVE JSON**, provide the readable `eve.json` path, and select the EVE
event types to normalize. The watcher tails new events and does not start,
configure, or replace Suricata itself.

At application startup, the watcher checks whether the local `suricata`
executable is on `PATH`. EVE mode stays disabled until that prerequisite is
present and is checked again when the watcher starts. The app does not
automatically install or upgrade system packages.

---

## Installation & Setup

### 1. Clone the Repository

```bash
git clone https://github.com/raistlinJ/cyber-agentflow.git
cd cyber-agentflow
```

### 2. Install Prerequisites

Run the setup script (installs system packages and sets up the Python virtualenv):

```bash
sudo ./install_prerequisites.sh
```

On supported Linux distributions, this installs `xdotool`, `x11-utils`, curl, the native Claude Code CLI, and all Python dependencies from `requirements.txt` into a local `venv/`. Claude Code is installed for the invoking user, including when using sudo. On macOS, run the script without sudo; Python and curl must already be installed.

Artifact generation uses Claude Code with your selected model and an Anthropic-compatible inference endpoint. For an existing installation, run `./install_claude.sh`; `./start_ws.sh --build` also installs/verifies the CLI. See [Claude Code artifact generation](docs/claude-generation.md) for llama.cpp setup.

### 3. Start Ollama and Pull a Model

```bash
ollama serve &
ollama pull llama3
```

### 4. (Optional) Configure the Application

```bash
cp configs/cli.example.json configs/cli.json
# Edit configs/cli.json to set your provider, model, network policy, etc.
```

See [docs/configuration.md](docs/configuration.md) for all available options.

---

## Running the WebUI

```bash
./start_ws.sh
```

This bootstraps the virtualenv if needed and starts the Flask server. By default it listens on **`http://localhost:5055`**.

Alternatively, run directly:

```bash
source venv/bin/activate
python3 app.py
```

---

## Using the WebUI

### 1. Configure and Start the Engine

1. Open **`http://localhost:5055`** in your browser.
2. Navigate to the **Configuration** tab.
3. Set your **Provider** and **URL** (default: `ollama_direct` → `http://localhost:11434`).
4. Click **Fetch Models** and select your model.
5. Set the **Context Window** (default: 8K) and **Max Turns**.
6. Click **Start Service** — the status dot turns green when the MCP connection is established.

### 2. Issue Commands

- Set **Scope** and **Urgency** in the Prompt Controls bar.
- Type a natural language command and press **Send** (e.g. *"Run a fast nmap scan against scanme.nmap.org"*).
- The agent autonomously executes tools, streams bounded live output inline, and returns a structured analysis.

### 3. Scope Control

Controls how broadly the agent explores during a turn.

| Setting | Behavior |
|---------|----------|
| **Broad** | Maximum surface coverage — good for blue-team review or exposure discovery |
| **Medium-Broad** | Strong adjacent surfaces with primary leads prioritized |
| **Medium** *(default)* | Balanced coverage and targeted follow-through |
| **Medium-Narrow** | Focused on strongest paths, minimal side exploration |
| **Narrow** | Direct pursuit of the most promising route to a foothold |

Toggle **Scope off** to send a prompt with no scope directive appended.

### 4. Urgency Control

Controls how aggressively the agent operates (timing, batching, parallelism).

| Setting | Behavior |
|---------|----------|
| **Stealthy** | Quiet, low-noise, slower timing — favors depth over speed |
| **Methodical** | Cautious and thorough, modest concurrency |
| **Balanced** *(default)* | Pragmatic trade-off between stealth, depth, and speed |
| **Fast** | Quicker iteration, more assertive timing |
| **Speed** | Aggressive timing and concurrency, accepts more noise |

Toggle **Urgency off** to omit the urgency directive for that prompt.

---

## Interactive Sessions

When a tool launches a preserved interactive session (e.g. a Metasploit shell), the backend issues a session ID. The agent can continue interacting via dedicated `interactive_session_*` tools without hanging. You can also take over manually in your own terminal using the recreation guidance shown in the result.

The shipped catalog includes guarded `shell`, `shell_extended`, `shell_sequence`, and `msf_run` command-line tools plus `shell_dangerous`. The dangerous tool always enters CAF's explicit approval flow unless the caller deliberately enables unattended dangerous approval. To customize tools locally, copy `kali_tools.default.json` to Git-ignored `kali_tools.json`. Enable interactive session support for a tool by setting `"interactive_capable": true` in that local file. WebUI and CLI sessions use per-session snapshots and leave the shipped catalog unchanged.

---

## Live Span & Post-Mortem Analysis

### Live Span Analysis
1. Click the **Annotate** (pencil) button next to the chat prompt.
2. Set the action dropdown to **🪄 Analyze Logs**.
3. Select a timeframe (e.g. *Last 5 Minutes*).
4. Click **Run Analysis** to inject tactical suggestions into your active chat feed.

### Post-Mortem Analysis
1. Navigate to the **Past Sessions** tab.
2. Select a previous run.
3. Click **🪄 Analyze Session** — an AI-generated review renders in an **Analysis** tab, highlighting unused tools and efficiency optimizations.

---

## Keylogger Feature

The WebUI includes an optional keystroke logger for interaction pattern analysis.

### Enabling
1. Go to **Configuration → Logging**.
2. Check **Enable Keylogging**.
3. Start a session.

### What Is Captured
- **Browser keylogger** — keystrokes within the WebUI (URL, page context)
- **System keylogger** — system-wide keystrokes with active application/window title
- Sensitive fields (password inputs, API key fields) are automatically excluded

### Storage
Keystrokes are saved to `runs/<run_id>/keystrokes/`:
- `browser_log.jsonl` — browser keystrokes
- `system_log.jsonl` — system keystrokes

### Linux Prerequisites
System keylogger window detection requires `xdotool`:
```bash
sudo ./install_prerequisites.sh
```

---

## Additional Logging Options

Available under **Configuration → Logging**:

- **Network Capture** — Continuously captures packets on all active interfaces. Persisted to separate `.pcap` files under `runs/<run_id>/network_capture/`. High resource usage.
- **System Call Logger** — Captures syscall activity via `strace` under `runs/<run_id>/syscalls/`.

---

## Session Transcripts

Every session is saved to `runs/<run_id>/`:
- `transcript.md` — Human-readable Markdown transcript
- `events.jsonl` — Structured JSON event log

Completed sessions are browsable in the **Past Sessions** tab and downloadable as ZIP archives.

---

## Terminal CLI & SSH Server

For headless environments, automation, or remote access, CyberAgentFlow also ships a full terminal interface:

- **[Terminal CLI →](docs/cli.md)** — Interactive REPL with persistent split-screen UI, slash commands, tab completion, session resume (`--continue`), and single-shot `run` mode.
- **[SSH Server →](docs/server.md)** — Self-contained SSH daemon that serves the CLI interface to remote clients. Connect from anywhere with `ssh -p 2222 user@host`.

---

*Developed for advanced, privacy-first agentic infrastructure.*

### Testing generated MCP tools

This runner covers generated tools under `plugins/mcp_tools/`; built-in tools are
outside its scope. Other generated artifacts use format validation.

Generated tools include test plans and run automatically in a reusable container
before publication, with up to two implementation repairs when checks fail. In **Configuration → Artifacts**, use **Run Tests** to rerun
checks and **View Results** to inspect failures. The CLI uses the same runner:

```bash
python gen-tool_tests.py build
python gen-tool_tests.py run <tool_folder>
python gen-tool_tests.py show <tool_folder>
python gen-tool_tests.py cleanup --dry-run
python gen-tool_tests.py cleanup --images
```

See [Generated tool testing](docs/generated-tool-testing.md) for setup, file and HTTP fixture
templates, report locations, and execution limits.

Cleanup is also available under **Configuration → Artifacts → Generated tool test cleanup**.
It removes leftover test containers and optionally unused reusable images, while
protecting active tests and retaining artifacts and reports.

### Documents, skills, and other artifacts

In **Recommendations → Artifact Generation**, select the suggested assets you want to
review, or choose **Create custom artifact** to make one from a completed analysis.
New tooling recommendations show a
**Build Recommendation** and **Test Recommendation** before you create the asset.
Older analysis jobs need to be rerun with **Recommended Tooling Assets** selected to
include those plans. Generated MCP tool test results appear in **Configuration →
Artifacts → MCP Tools**. Supported outputs include Markdown
documents, agent skills, RAG document packages, reusable templates, and structured JSON,
alongside tools and playbooks. Open **Configuration → Artifacts** to preview, download,
validate, and continue editing them. See [Generated artifacts](docs/generated-artifacts.md)
for file formats, storage paths, and RAG ingestion details.


Tool actions support **No timeout** in the runtime controls, or
`--tool-timeout 0` in the CLI (`"tool_timeout": 0` in session configuration).
This disables MCP elapsed and idle timeout checkpoints, including catalog
checkpoint limits. **A hung command can then wait indefinitely.** Cancellation
still works, and explicit command-level options (for example a network client's
own timeout) still apply. Positive timeout defaults are unchanged.
