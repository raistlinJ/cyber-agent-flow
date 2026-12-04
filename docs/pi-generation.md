# Document generation with Pi

Install Node.js 22.19 or newer and npm, then run `./install_pi.sh`.
`./install_pi.sh --check` verifies the local adapter without making a model
request. The ScenarioForge participant provisioner installs the dependencies
before removing the temporary Internet connection.

Open **Recommendations → Artifact Generation** to choose a document format.
The provider, endpoint, and model in the dialog control each request.
Pi uses OpenAI Chat Completions for OpenAI-compatible, LiteLLM, and Ollama
endpoints. It uses Anthropic Messages when you select Anthropic API.
For Ollama, Pi uses its OpenAI-compatible API for generation.

Pi returns document files as data. CAF validates the file format, publishes the
files, and records the source and progress. Open **Configuration → Artifacts**
to preview or download the files, validate them, or use **Continue with Pi**.
MCP tools already in the library can still be tested with the Docker harness.
