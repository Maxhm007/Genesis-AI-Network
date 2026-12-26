# Genesis standalone product direction

**Owner direction, 27 December 2026.** Genesis is a single, integrated AI orchestration platform, not a collection of separately operated assistants. Models are replaceable providers of intelligence; Genesis owns the platform identity and routine coordination. This document records the proposed product direction, not a claim that it has already been deployed.

## Product experience

- A single Genesis identity, dashboard, conversation interface, and project/task history.
- A unified view of the configured model adapters and their measured capabilities, eligibility, availability, and limitations.
- Routine selection among already authorized models and tools, with a clear record of which model was used and why. If a provider is unavailable, fail safely; never imply that a task succeeded when it did not.
- Persistent local task history and status; explicitly distinguish queued, running, completed, and blocked work.
- No dependency on a separate Eve, Lighthouse, or named specialist-team identity in the ordinary Genesis product experience. These are legacy pilot arrangements rather than the target architecture.

## Existing components to preserve

The existing provider interface, model registry, Intelligence Router, local state and dashboard are the starting point. The Constitution, Genesis Block, independent validator quorum, audit history, owner-set resource limits, and approval boundaries remain intact. This direction does not authorize new credentials, paid usage, host or network access, automatic deployment, bypassing checks, or self-approval.

## Migration acceptance criteria

1. Inventory the peer, team and core dependencies on a reviewable branch; distinguish ordinary UI labels and opt-in integrations from independent validation and owner controls.
2. Present a single identity and a read-only provider overview, reusing the current registry. Test with synthetic metadata, empty model lists, unavailable providers, and untrusted records; never present an unavailable or unqualified model as active.
3. Verify that ordinary product UI and safe read-only status operations work without Eve or Lighthouse. Preserve existing data and history and explicit rollback paths. Do not disable or remove active integrations until their dependencies and replacement of any essential verification function have been reviewed.
4. Evaluate legacy team-specific presentation separately from behavior and security. Independent review and control boundaries must continue to function; removing a name or interface must not remove a safeguard.
5. Keep a genuine pre/post regression record on the exact reviewed change. No provider capability, continuous operation, or independent repair should be marked verified unless supported by actual evidence.

This proposal does not itself change runtime behavior, workflows, permissions, infrastructure, or the repositories of Eve and Lighthouse. It is a scope-and-acceptance baseline for the next bounded implementation.
