# Genesis AI Network — Project Summary

Recovery exhaustion tests include the parallel dispatcher fallback regardless of import order.

Provider routing tests exercise both policy outcomes explicitly.

Recovery recognizes verified direct releases without waiting markers. Both workers prefetch selected model weights before inference. Review artifacts require matching task identity and freshness. Local verification covered 97 focused tests. Live repair and benchmark completion remain unverified.

## Standalone operations

The existing ten-minute Apps Script timer checks self-heal.yml and nexus-genesis-autonomy-watchdog.yml on Genesis main. Nexus supervises the development worker and Agentic Lab. Peer workflows and the alternating ledger are disabled. Local recovery uses the repository token. A successful watchdog run alone does not establish a repair.

## Mission and vision

Genesis AI Network is an open-source scientific AI project. Its permanent mission is to advance the science of voluntary physical human immortality while preserving consent, autonomy, safety, dignity, privacy, and scientific integrity. This is a research goal, not a claim that immortality has been achieved. The [Genesis Constitution](GENESIS_CONSTITUTION.md) defines the permanent mission and safeguards.

The [vision](VISION.md) is a network that can keep learning, repairing itself, and operating without depending on a single model, machine, operator, or infrastructure provider. Genesis uses GitHub today to coordinate and execute its hosted engineering work. Infrastructure independence is a goal, not a current property.

## Operating snapshot · 21 Dec 2026

| Area | Verified status |
| --- | --- |
| Bounded self-repair | [Issue #730](https://github.com/Maxhm007/Genesis-AI-Network/issues/730) demonstrated independently validated promotion and automatic closure. This is one historical milestone, not proof of steady throughput. |
| Independence from prompts | [PR #1246](https://github.com/Maxhm007/Genesis-AI-Network/pull/1246) merged and [issue #1130](https://github.com/Maxhm007/Genesis-AI-Network/issues/1130) closed. [Issue #1303](https://github.com/Maxhm007/Genesis-AI-Network/issues/1303), the ordinary repair proof case, remains open and unclaimed. |
| Eve coordination | The [Genesis](https://github.com/Maxhm007/Genesis-AI-Network/issues/1212) and [Eve](https://github.com/Maxhm007/Eve/issues/39) ledgers verify pilot handoffs. They do not prove production code repair. [Reciprocal code repair #1174](https://github.com/Maxhm007/Genesis-AI-Network/issues/1174) remains open. |
| Verified next milestone | Two consecutive ordinary issues make unattended progress, with linked claims, before-and-after tests, independent validation of the exact candidate, and an automatic next claim. Genesis landed [a validation-policy change for #1110](https://github.com/Maxhm007/Genesis-AI-Network/commit/98c9c93b243f5fcc8f57b6e4336e281177a79c67), which is not an ordinary repair. Neither a green no-op nor a Nexus-authored fix counts. |

## Core principle

> **Models are replaceable. Code is evolvable. Knowledge is expandable. The physical-human-immortality mission is permanent.**

Genesis is not one model. Its identity is anchored in the Genesis Constitution, canonical Genesis Block, cryptographic identity/history, accumulated validated memory and protocol.

## Current architecture

Genesis currently combines:

- replaceable intelligence providers with a deterministic bootstrap fallback;
- resource-aware Intelligence Router;
- task-aware specialist AI team orchestration;
- persistent task queue and runtime-state restoration;
- Research and immortality-relevance scanning;
- Self-Learning with candidate/validated lesson separation;
- Memory Module with semantic, episodic, procedural and policy/context memory;
- Coding Module for bounded software engineering candidates;
- Security Module for repository and candidate structural review;
- Application Module for desktop/mobile application development;
- Competitive AI Capability scoring, Efficiency scoring and Immortality Research Progress scoring;
- GDEN foundations for authenticated peer identity and future distributed resources;
- independent validator quorum before candidate promotion.

## Provider readiness

Models are replaceable, but discovery, smoke qualification, production routing, and successful issue repair are separate milestones.

- **Additional Qwen3 4B:** Both runners in [qualification #3](https://github.com/Maxhm007/Genesis-AI-Network/actions/runs/34715182834) passed bounded inference and coding checks. This does not establish production routing or real-issue repair. The optional advisory mode is isolated and cannot change issues, code, or worker routing.
- **DeepSeek:** An [earlier Genesis solver run](https://github.com/Maxhm007/Genesis-AI-Network/actions/runs/46060693741) timed out without a verified repair despite a green workflow conclusion. An isolated CPU smoke test is not proof that the end-to-end repair job meets its time budget.
- Keep historical qualification attempts and release details in the [changelog](CHANGELOG.md).

## Autonomous development

Agentic Recovery's capability-loop guard stops repeating the same dependency for the same issue and blocker class when the evidence has not changed. It can escalate for review without closing the issue or declaring it fixed. [Issue #867](https://github.com/Maxhm007/Genesis-AI-Network/issues/867) remains open.

The dashboard repair router and executor share an exact exception for
`scripts/self_evaluation_dashboard.py`. Its candidates still require normal
tests and promotion validation; other script repairs remain privileged-only.
Recovery PR `#830` is merged into `main` (`f513512`). Focused repair tests pass
(38 passed, two Windows symlink skips); safety/specialist tests also pass (31).
The broad local run passed 1,079 tests with two failures also reproduced on
unchanged `main`; two other baseline formatting failures and the expensive
live-history scan were excluded. Live worker `34711820249` created candidate
`9eeff5a`, integrated it into `main` as `5207049`, and passed the full Linux suite
before and after promotion (1,087 passed, 41 skipped each). The GitHub Actions
bot automatically closed Issue `#730` as completed at 12:41 AM Dhaka time on
13-Sep-2026. Other script targets remain outside this ordinary dashboard-only
exception; the remaining queue is not claimed solved.

The software-evolution path is:

`research / measured gap / app need / security finding → persistent task → memory/context → Coding Module → bounded candidate → tests → Security review → independent validators → signed quorum → promotion`

Genesis does not grant AI-generated code direct authority over stable `main`.

GitHub Issue autorepair uses one shared eligibility selector for both its
read-only heartbeat and mutation-authorized dispatcher. Specialist,
persistent, control, solved, blocked and duplicate Issues cannot occupy the
generic coding lane. A source Issue is closed only after its exact candidate
passes independent validation and is promoted to `main`.

For machine-generated self-repair tasks only, the authoritative dispatcher
also reconciles an already-satisfied Issue when its uniquely located grounding
test passes on the current `main`. This bounded path does not accept
user-authored, ambiguous or unsupported evidence and does not bypass candidate
validation when a code change is still required.

The already-satisfied path has run in production, but [issue #426](https://github.com/Maxhm007/Genesis-AI-Network/issues/426) was later reopened as unverified. Count the current verified outcome, not the historical closure event.

GitHub Issue discovery serializes scheduled and push-triggered invocations.
An active full-repository evidence scan is allowed to reach its bounded
publication decision; later invocations wait rather than cancelling it.

## Application status

### Windows desktop

A Windows desktop alpha has been built using a lightweight Tauri shell with a bundled local Genesis Core. GitHub Releases can publish an installable `.exe` plus SHA-256 digest.

Secure unattended automatic installation is intended to use signed update artifacts and must not rely on unsigned self-generated releases.

### Android mobile

The [Android alpha](https://github.com/Maxhm007/Genesis-AI-Network/releases/tag/v0.1.0-android-alpha.8) is available as a debug-signed test APK. It is a lightweight client for an explicitly configured authenticated Genesis API. Production signing and a stable release channel remain future work.

The Application Module may create candidates under `desktop/` and `mobile/`, but it has **no release authority**, cannot access signing secrets and cannot modify GitHub workflows.

## Memory and learning

Genesis separates memory/learning trust states. New findings and generated lessons are candidates until validation. Normal trusted retrieval favors validated memories and lessons with provenance.

The long-term objective is for small/replaceable models to gain system-level capability through validated memory, tool use, specialization, routing, research and peer resources rather than relying on extremely large models alone.

## Measurement

Genesis uses separate measurements rather than one overloaded score:

1. **AI Capability Score** — measured capability against configured competitive/frontier references.
2. **Efficiency Score** — useful measured capability relative to compute/resource/cost evidence.
3. **Immortality Research Progress Score** — research/evidence-pipeline maturity, not a claim about the percentage of physical immortality achieved.

Unmeasured capabilities should not receive optimistic evidence credit.

## Decentralization — GDEN

GDEN is intended to evolve Genesis installations into owner-controlled peers that can contribute approved compute, storage, inference, research and validation resources.

Current foundations include cryptographic node identity, authenticated peer handshakes, contribution policy and signed/tamper-evident state information. Full decentralized consensus, replicated shared state, peer task leasing, Sybil controls and persistent independent validator identities remain development targets.

Genesis does not currently claim to operate a complete cryptocurrency/blockchain consensus network.

## Documentation roles

- `README.md` — public introduction, installation and overview.
- `PROJECT_SUMMARY.md` — concise snapshot of the current architecture and state.
- `TODO.md` — human-readable near-term backlog only.
- `ROADMAP.md` — major product/network/scientific milestones.
- `CHANGELOG.md` — permanent record of notable shipped changes/releases.
- `GENESIS_CONSTITUTION.md` and `GENESIS_BLOCK.json` — protected identity/mission foundation.

The local runtime task queue is persisted in SQLite. For GitHub-managed repairs, the authoritative work record is the GitHub issue, with runtime state caching execution progress. The Genesis/Eve turns use separate GitHub ledgers. `TODO.md` is not an execution queue.

## Current direction

1. Prove repeatable, unattended issue progress starting with #1303 before adding a new provider or scheduler. Track verified fixes, time since the last verified fix, actionable issues without a worker, and duplicate claims separately from workflow uptime.
2. Prove recovery separately: resume from trusted state on another host, and confirm provider failover without duplicate claims or weakened review. Distinguish a host test from independence from GitHub.
3. Keep signed releases, evidence-backed benchmarking, validated memory, and distributed peer execution on the [roadmap](ROADMAP.md). None substitutes for evidence that the current engineering loop advances on its own.

**A node may sleep. The network must not.**
