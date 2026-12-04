# Document generation with Pi

Install Node.js 22.19 or newer and npm, then run `./install_pi.sh`.
`./install_pi.sh --check` verifies the local adapter without making a model
request. The ScenarioForge participant provisioner installs the dependencies
before removing the temporary Internet connection.

Open **Recommendations → Artifact Generation** to choose an artifact format.
The provider, endpoint, and model in the dialog control each request.
Pi uses OpenAI Chat Completions for OpenAI-compatible, LiteLLM, and Ollama
endpoints. It uses Anthropic Messages when you select Anthropic API.
For Ollama, Pi uses its OpenAI-compatible API for generation.

Pi returns document and instruction-only skill files as data. For MCP tools,
Pi returns only a configuration selecting either text counts or top-level JSON
keys. CAF packages its own fixed local evidence reader and fixture tests. The
reader takes a path supplied at invocation, reads at most 1 MB, and does not
run commands or connect to a network. These tools do not implement scan or
exploit recommendations. The artifact dialog states this limit before creation.

CAF validates the files, publishes them, and records the source and progress.
Open **Configuration → Artifacts** to preview or download documents and skills,
validate them, or use **Continue with Pi**. Generated MCP tools appear in the
MCP tool library with their Docker fixture test result.
