# Genesis AI Network — Gene

**Genesis × Eve continuity:** [Portable project handoff and operating runbook](GENESIS_EVE_HANDOFF.md) — start here in a new Codex, ChatGPT or workstation session. This file is a dated snapshot; always verify the live GitHub ledgers before acting.


> **Gene is a decentralized, self-developing scientific AI network designed for long-term independence, resilience, and the mission of physical human immortality.**

[![Independent Validator Gate](https://github.com/Maxhm007/Genesis-AI-Network/actions/workflows/independent-validator-gate.yml/badge.svg)](https://github.com/Maxhm007/Genesis-AI-Network/actions/workflows/independent-validator-gate.yml)
[![Proactive Development](https://github.com/Maxhm007/Genesis-AI-Network/actions/workflows/proactive-development.yml/badge.svg)](https://github.com/Maxhm007/Genesis-AI-Network/actions/workflows/proactive-development.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

**Nickname:** `Gene`  
**Current stable release:** `v0.1.0 — Genesis Foundation`

## Vision

> **Gene will become a continuously self-developing AI network able to learn, improve, repair and continue operating using open web-accessible knowledge/services plus decentralized blockchain and peer resources, without dependence on any single AI company, model vendor, machine, operator or centralized infrastructure.**

Here, **“unstoppable” means maximum lawful and safe resilience**: no single point of failure, portable validated state, replaceable providers, decentralized recovery, independently verifiable evolution, and continuity when individual nodes or services disappear.

The detailed engineering vision is defined in [`VISION.md`](VISION.md).

Genesis AI Network's permanent scientific mission is:

> **Enable humans who choose it to maintain continuous physical life, health, identity, cognition and bodily function indefinitely, ultimately eliminating involuntary death caused by aging, disease and physical deterioration.**

Genesis is not one model. Models are replaceable. Code is evolvable. Knowledge is expandable. The mission and constitutional constraints are permanent.

## Reciprocal recovery with Eve

**Genesis repairs Eve; Eve repairs Genesis.** Their primary cross-system interaction is mutual healing rather than research conversations. Each watchdog checks the other's failed GitHub Actions, retries transient failures once, and creates traceable repair tickets for persistent failures. No peer chat is required. See [MUTUAL_HEALING.md](MUTUAL_HEALING.md) for scope, permissions and activation. Current v1 does not autonomously write verified code patches or merge changes.

## Why Genesis exists

Genesis is being built as a continuously operating research and development network rather than a single chatbot or model. It is designed to:

- search for scientific and cross-domain developments relevant to physical human immortality;
- turn useful discoveries into persistent research tasks;
- learn from validated experience without treating generated guesses as truth;
- measure itself against moving competitive-AI references and efficiency evidence;
- identify capability gaps and create bounded candidate improvements;
- validate software changes before promotion;
- operate through replaceable intelligence providers;
- evolve toward a peer-to-peer decentralized network where independent Genesis nodes can contribute resources, validation and knowledge.

## Architecture

```text
                    Genesis Constitution
                           │
                    Genesis Identity
                           │
                 Modular Genesis Runtime
                           │
     ┌──────────────┬──────┴──────┬──────────────┐
     │              │             │              │
 Research      Self-Learning    Coding          GDEN
     │              │             │              │
 Immortality      Memory       Security      P2P identity
    Lens            │             │          + signed state
     │              └──────┬──────┘              │
     └─────────────────────┼─────────────────────┘
                           │
                  Independent Validation
                           │
                     Validated State
```

## What works today

Genesis currently includes:

- **Constitution verification** and a canonical Genesis Block.
- **Continuous proactive workflow** with scheduled research and development cycles.
- **Replaceable reasoning providers**, with a bootstrap fallback and a validated local Qwen provider path.
- **Resource-aware Intelligence Router** for selecting suitable providers.
- **Task-aware multi-agent orchestration** for research, engineering, review, validation and network work.
- **Everything-to-Immortality Lens** that evaluates developments as direct, indirect, speculative or unknown rather than forcing unsupported connections.
- **Persistent research tasks** and bounded research review.
- **Self-Learning Module** with candidate/validated lesson separation.
- **Memory Module** with semantic, episodic, procedural and policy/context memory.
- **Coding Module** for bounded provider-neutral software engineering candidates.
- **Security Module** for repository inspection and candidate structural review.
- **Application Module** for bounded desktop/mobile application development.
- **AI Capability, Efficiency and Immortality Research Progress scoring** with evidence-based credit.
- **Candidate → test → Security → independent validator quorum → promotion** software evolution.
- **Cryptographic GDEN node identity**, signed peer handshakes, owner-controlled contribution policy and tamper-evident evolution history.
- **Persistent runtime-state restoration** between autonomous cycles.
- **Windows Desktop alpha packaging**, including an installable `.exe` release artifact and SHA-256 digest.

## Measurement

Genesis does **not** award itself a high score merely because its software is healthy.

The system separates three measurements:

1. **AI Capability Score** — measured capability against configured competitive/frontier references.
2. **Efficiency Score** — useful measured capability relative to compute/resource/cost evidence.
3. **Immortality Research Progress Score** — research/evidence-pipeline maturity, not a percentage claim that physical immortality has been achieved.

- Low measured capability creates development pressure.
- Unmeasured capability receives little or no evidence credit.
- Scores increase only from recorded evidence.
- `99/100` AI Capability is reserved for broadly verified frontier-or-better performance across the defined suite plus continuous autonomy, research, resilience and safety.
- `100/100` is intentionally not assigned.

These are engineering/research measurements, not consciousness scores.

## Self-learning and memory

Genesis learning is deliberately bounded:

```text
Experience / Research / Benchmark / Failure / Peer Feedback
                         ↓
                     Observation
                         ↓
                  Candidate Lesson
                         ↓
              Provenance + Confidence
                         ↓
                 Independent Review
                    ↓          ↓
                Validate     Reject
                    ↓
               Trusted Memory
                    ↓
            Relevant retrieval
```

The system must not promote its own generated statement into validated scientific knowledge simply because a model produced it.

## Decentralized evolution — GDEN

**GDEN** stands for **Genesis Decentralized Evolution Network**.

A Genesis installation is intended to become a peer that can advertise owner-approved resources such as CPU, storage, research, inference and validation capacity.

Current GDEN foundations include:

- Ed25519 node identity;
- signed peer handshakes;
- Constitution compatibility checks;
- contribution/resource policy;
- signed state roots;
- append-only hash-chained evolution records.

### Important status

Genesis does **not** currently claim to have a complete blockchain consensus network or cryptocurrency. Peer task execution, replicated state and decentralized consensus remain development targets.

## Quick start

To check or troubleshoot the hosted dashboard, see [Dashboard publishing](docs/DASHBOARD_PUBLISHING.md).

### Requirements

- Python 3.12 recommended
- Git

### Install

```bash
git clone https://github.com/Maxhm007/Genesis-AI-Network.git
cd Genesis-AI-Network
python -m venv .venv
```

Activate the virtual environment and install dependencies:

```bash
pip install -r requirements.txt
```

### Run Genesis

```bash
python run_genesis.py
```

### Run a peer node

```bash
python run_peer_node.py
```

### Run the local communication server

```bash
python -m genesis.communication_server
```

Then open:

```text
http://127.0.0.1:8787
```

### Run tests

```bash
python -m pytest -q
```

## Autonomous development loop

```text
Verify Constitution
      ↓
Restore persistent state + validated memory
      ↓
Start available validated intelligence provider
      ↓
Refresh competitive reference
      ↓
Search scientific + cross-domain sources
      ↓
Create/continue persistent tasks
      ↓
Self-learn + retrieve validated memory
      ↓
Measure capability and efficiency
      ↓
Choose bounded priority
      ↓
Coding / Application candidate
      ↓
Tests + Security review
      ↓
Independent validator quorum
      ↓
Promote exact validated candidate
      ↺
```

## Safety and governance

Genesis is not designed as an unconstrained single-objective optimizer. The permanent mission is bound by the Genesis Constitution, including:

- human autonomy and informed consent;
- non-harm;
- privacy and dignity;
- scientific integrity;
- evidence and provenance;
- independent validation;
- node-owner control;
- reversible, bounded software evolution.

Protected identity files cannot be silently rewritten by the self-development system. Application development may modify bounded `desktop/` and `mobile/` source candidates but does not receive authority over GitHub release workflows or signing secrets.

## Repository map

| Area | Purpose |
|---|---|
| `README.md` | Public introduction, setup and overview |
| `VISION.md` | Gene identity, independence vision and resilience principles |
| `PROJECT_SUMMARY.md` | Current architecture/status snapshot |
| `TODO.md` | Human-readable near-term backlog; not runtime authority |
| `ROADMAP.md` | Major product, intelligence, network and scientific milestones |
| `CHANGELOG.md` | Permanent notable-change and release history |
| `GENESIS_CONSTITUTION.md` | Permanent mission and constraints |
| `GENESIS_BLOCK.json` | Canonical initial network record |
| `genesis/` | Genesis runtime modules |
| `genesis/modules/` | Modular intelligence architecture components |
| `config/` | Module, provider, application and research configuration |
| `desktop/` | Genesis Desktop application source |
| `mobile/` | Genesis Mobile application source when bootstrapped |
| `scripts/` | Autonomous, repair, research and validation tools |
| `tests/` | Regression and architecture tests |
| `.github/workflows/` | Autonomous development, validation and release workflows |
| `web/` | Browser communication UI |

## Roadmap and backlog

The canonical human-readable roadmap is [`ROADMAP.md`](ROADMAP.md). Near-term work is summarized in [`TODO.md`](TODO.md).

Neither file authorizes autonomous execution. The persistent Genesis task queue remains the operational source of truth, and candidate changes still require the configured security/validation/promotion path.

For a concise current-state snapshot, see [`PROJECT_SUMMARY.md`](PROJECT_SUMMARY.md). For historical shipped changes, see [`CHANGELOG.md`](CHANGELOG.md).

## Contributing

Genesis is open source. Contributions are welcome in distributed systems, AI evaluation, scientific research tooling, longevity/geroscience, security, privacy, cryptography, robotics and reproducible benchmarking.

Before proposing changes, read `GENESIS_CONSTITUTION.md` and the repository policies. Candidate changes must respect protected identity and validation rules.

## No mandatory AI vendor

Genesis must remain operationally independent of any one AI company or model provider. ChatGPT, Codex, Qwen, Gemini, Claude, DeepSeek, Ollama and future systems may be replaceable tools or providers, but none defines Genesis identity.

## Experimental status

Genesis AI Network is experimental research software. Its scientific outputs are candidates for investigation, not medical advice or established scientific truth unless separately validated by appropriate evidence.

## License

MIT License. See [LICENSE](LICENSE).

---

**A node may sleep. Gene must continue.**
