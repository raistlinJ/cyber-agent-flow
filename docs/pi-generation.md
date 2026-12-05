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
Pi returns a Python implementation, README, and fixture suite for the selected
recommendation. For briefs marked `local_files`, CAF supplies the launch manifest
for `python3 tool.py` using the requested tool name and the model's description.
The manifest declares whether the tool processes
local files, invokes host commands, or accesses the network, plus any required
binaries. CAF validates the bundle, then runs its fixtures in Docker. Docker
has no external network; HTTP tools use a loopback server and command tools
use bundled mocks. The reviewer compares the code, source brief, and passing
result before approving the exact file fingerprint for future CAF sessions.
Editing a file revokes approval. A passing fixture does not establish that a
tool fulfills its recommendation without that review.

Network tools must receive explicit targets in their invocation arguments so
CAF can apply the session network policy. Commands listed as runtime
requirements must be available on the CAF host before approval.

CAF validates the files, publishes them, and records the source and progress.
Open **Configuration → Artifacts** to preview or download documents and skills,
validate them, or use **Continue with Pi**. Generated MCP tools appear in the
MCP tool library with their output location, Docker fixture test result, and
review state. Tools with missing, failed, or outdated checks cannot be enabled.

For a new local-file recommendation, analysis writes synthetic fixture contents,
CLI arguments, expected JSON and error behavior in the saved **Test Recommendation**.
Generating the selected recommendation uses those cases directly in Docker and
adds a help check. Ripple or the selected generation model writes the Python implementation. CAF
uses the build brief for the README and launcher description.
If Docker reports an assertion failure, CAF can send the implementation and
failure details back to the configured model once and rerun the same cases.
Older briefs with prose test guidance still use the original generation path.
