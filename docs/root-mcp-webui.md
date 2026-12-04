# Privileged CAF tools for live ScenarioForge WebUI studies

The WebUI's **Allow dangerous-level CAF tool actions** setting removes CAF's
approval prompt. It does not change the participant process's Unix identity.
Packet tools and other root-only actions need a separately installed launcher
on the isolated participant VM. This launcher is optional; without it CAF uses
its normal unprivileged MCP server.

## One-time operator installation

Install a matching CAF checkout and Python environment under root-owned,
non-writable paths on the participant VM. The checkout must include
`mcp_composite.py`, `mcp_kali.py`, the shipped native catalog, and CAF's
`evidence_artifacts.py` and `evidence_server.py`. Keep the working CAF checkout
used by the participant user separate from this root-owned copy.

Write an exact lab policy in a root-owned file, for example:

```json
{"allow":["10.12.206.0/24","10.254.200.10/32","vault.internal.example.test"],"disallow":[]}
```

The allowed service labels must come from frozen ScenarioForge starting facts
and be bound to an objective node inside the selected lab subnet. A label used
in a TXT-style request need not have an OS-resolvable A record. Update the policy
when the scenario subnet or allowed names change; the launcher rejects a
participant request whose policy differs from this root-owned file.
For an uploaded ScenarioForge XML, use its final frozen selected allowlist and
declared hostname, as in the five-node example above. Include any callback
address that the experiment explicitly allows. The WebUI's built-in sample
workflow instead freezes each deployed node as a separate `/32` target. Match
the final policy exactly, apart from list ordering; a broader subnet in the
root policy will fail preflight.
For the current five-node uploaded XML, enter `10.12.206.0/24,
10.254.200.10/32` as **Allowed targets** and leave **Disallowed targets**
empty. The workflow adds the frozen `vault.internal.example.test` label after
readiness; it does not need to be entered in the IP/CIDR field.

Run the installer from the **root-owned CAF copy** as root on the participant
VM. It refuses to install launcher bytes from a participant-writable checkout:

```sh
sudo /usr/bin/python3 /opt/caf-native-root/engine/scripts/install_root_mcp_launcher.py \
  --participant participant \
  --engine /opt/caf-native-root/engine \
  --python /opt/caf-native-root/venv/bin/python \
  --policy /root/caf-lab-policy.json \
  --max-tool-timeout 600
```

The installer verifies the root-owned engine and Python paths, checks the
sudoers syntax with `visudo`, and installs:

- `/usr/local/sbin/caf-root-mcp`, one fixed executable;
- `/etc/caf/root-mcp.json`, a root-owned 0600 policy and engine binding;
- `/etc/sudoers.d/caf-root-mcp`, permission for only the named participant
  account to run that executable without a password; and
- `/var/lib/caf-root-mcp/runs`, a root-owned run-data directory.

The sudo rule preserves only the run identifier, selected declarative-tool
manifest, requested tool timeout, and requested network policy. The launcher
checks the policy against its root-owned copy, caps the timeout, validates the
manifest shape, sets a fixed environment, and runs the root-owned CAF composite
server. The composite revalidates each declarative tool before exposure. No
browser field or participant text becomes a root command.

## Orchestrator configuration and preflight

Set the participant engine's trusted command in the orchestrator runtime YAML
before creating the experiment:

```yaml
engine:
  path: /opt/cyber-agent-flow
  python: /opt/cyber-agent-flow/venv/bin/python
  mcp_server_command:
    - /usr/bin/sudo
    - -n
    - /usr/local/sbin/caf-root-mcp
```

The WebUI freezes this operator-configured command with the experiment. It
does not let a browser user supply an arbitrary MCP command. The evaluator's
guest preflight checks that the configured launcher exists. The root launcher
also supports `--preflight` for an operator check with the same environment
values that a trial will use; it prints only status, UID and selected-tool count.
Before a scored trial, verify that CAF advertises the expected native tools and
that a harmless `shell_dangerous` identity check reports UID 0.

The operator must update the root-owned CAF copy and policy for a new scenario
or CAF revision. A saved experiment retains its original network policy and
tool selection; create a new experiment after changing them.
