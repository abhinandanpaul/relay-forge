# Relay Forge

Forge helps competitive programming problem setters find incorrect solutions that their test suites would accept. It compares outputs, shrinks disagreements, and exports inputs with the reference answers.

[Live recorded run](https://abhinandanpaul.github.io/relay-forge/) · [Windows preview](https://github.com/abhinandanpaul/relay-forge/releases/tag/v0.1.0) · HOLOCRON 2026 Problem Statement 4

![Recorded Forge run with original and improved scores and stage checklist](docs/screenshot.png)

## Run locally

Download the Windows preview, extract it, and double-click **Open Forge.cmd**. Open the bundled maximum-subarray project and choose **Run verification**. The example needs no account, Docker, or API credentials.

For a source checkout, use Python 3.14.

```sh
python -m pip install -r forge-requirements.txt
python -m forge_site --open-browser
```

Forge opens at http://127.0.0.1:8765. For custom Python programs, start a local Linux Docker engine, cache the image with `docker pull python:3.12-slim`, and paste a reference plus up to three candidates. Each reads one length-prefixed integer array and writes whitespace-separated output. The runner uses a local container without network access or host directory mounts.

## Architecture

The browser workspace calls a loopback Forge API. The engine validates inputs, executes the reference and candidates, compares results, and reduces mismatches while preserving the failure. Bundled trusted fixtures run directly. Submitted Python runs through the Docker runner. Recorded results and stage events are exported as JSON, and the static site is generated from those files.

Optional AI test design uses an **external Relay router**. This repository ships only the Forge client. Start Forge with `python -m forge_site --relay-url http://127.0.0.1:8123` and select **External Relay router**. The loopback service must accept `POST /v1/chat/completions` with OpenAI-style messages, `model` set to `mid` or `heavy`, `max_tokens`, and `stream: false`. Forge accepts `choices[0].message.content` when `finish_reason` is `stop`. Add `--relay-local` to request Relay's local-only route. Relay handles provider selection and credentials. Forge sends the problem, constraints, and reference code only when that user-selected mode runs. The bundled demo and the public replay remain offline.

## Recorded results

The bundled benchmark uses four authored wrong solutions for maximum non-empty subarray sum. The table and seed-level data come from [the benchmark export](docs/benchmark.json). The [replay report](docs/report.json) also records all per-input verdicts and counterexamples.

The random comparison uses 100 seeds at the same test budget as the targeted suite.

| Suite | Mean tests | Mean candidates caught |
|---|---:|---:|
| Setter samples | 6 | 1 / 4 |
| Seeded random | 6 | 3.35 / 4 |
| Authored targeted | 6 | 4 / 4 |

In the recorded run, expanding the setter suite from 6 to 12 tests raised detection from 1/4 to 4/4.

Use `python -m record_replay` to execute and export a new run. Use `python -m record_replay --render-only` to regenerate the page from the exported files. The site runs no solution code and makes no model requests. This benchmark covers one problem and four known wrong candidates. It does not establish accuracy across other problems or compare single-model and multi-model inference.

## Existed before the hackathon vs built during it

**Pre-existing Relay.** The separate Relay project already provided provider connectivity, a local and hosted model pool, and model routing. Its desktop UI, account system, and routing implementation stay in that project.

**Built for HOLOCRON.** The Forge work comprises the standalone browser workspace, competitive programming judge, input reduction, AI discovery and offline evidence cache, benchmark recorder, and public replay. The static replay uses a fresh run of Forge's authored offline fixtures. The Windows app also includes offline evidence from earlier model-assisted discovery as a separate view.

Forge is released under the [MIT License](LICENSE).
