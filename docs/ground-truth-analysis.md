# Ground truth in artifact development

In **Analyze Session** or **Analyze Live Logs**, attach optional UTF-8 text files under **Ground truth for artifact development**. The analysis API also accepts `ground_truth_artifacts: [{"name":"guide.md","content":"..."}]`. Supported extensions are `.txt`, `.md`, `.json`, `.jsonl`, `.yaml`, `.yml`, `.csv`, and `.xml`; the limit is eight files, 64 KiB per file and 128 KiB total. Provider, URL, model, and TLS settings remain configurable in the analysis modal.

CAF labels these files as private development references. It asks the model to compare expected behavior with observed tool output, identify missing evidence, and write recommendation-specific build and test cases using synthetic fixture values. A reference is not proof of participant completion. Ground truth is never added to the CAF session or to a generated trial helper. Jobs with private references cannot request a trial helper.

The job record stores file names, sizes and SHA-256 digests, not the uploaded contents or the private prompt. The analysis response and generated briefs may still discuss the supplied solution, so review them before generating or approving an artifact. Existing Docker tests and artifact review remain required before a tool is available to CAF. An artifact with a different capability does not complete the selected recommendation.
