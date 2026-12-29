# bijux-std

`bijux-std` is the canonical source for repository engineering standards shared
across Bijux projects. It publishes versioned documentation infrastructure,
Make libraries, GitHub governance, and validation tooling so repositories can
adopt the same contracts without maintaining independent copies.

Development, pull requests and required CI run on
[GitHub](https://github.com/bijux/bijux-std). Submit changes as GitHub pull
requests against protected `main`. The former
[canonical GitLab project](https://gitlab.com/bijux-oss/bijux-std) and
[personal GitLab project](https://gitlab.com/bijux/bijux-std) retain historical
commits and pipeline evidence; they do not publish new commits to GitHub. The
[GitLab publication runbook](shared/bijux-gitlab/publication/README.md)
describes the historical publisher.

This repository is infrastructure for repositories, not a product runtime. Its
purpose is to make a shared engineering decision once, verify it here, and let
each consumer adopt an immutable, reviewable snapshot.

## Why This Repository Exists

Repeated repository infrastructure drifts when every project owns a private
copy. Commands acquire different meanings, CI policies diverge, documentation
shells behave differently, and a fix in one repository never reaches the
others. That drift raises review cost and makes local success a poor predictor
of CI behavior.

`bijux-std` replaces copy-and-forget reuse with an explicit contract:

- shared behavior has one canonical implementation;
- every managed directory has a content digest;
- consumers select capabilities rather than individual files;
- downstream updates resolve to an exact accepted Git commit;
- generated content is validated rather than edited by hand;
- product-specific behavior remains owned by the product repository.

The result is consistency without centralizing domain code. A repository keeps
control of its architecture, release decisions, tests, and product
documentation while reusing stable engineering foundations.

## Ownership Boundaries

| Surface | Owner | Responsibility |
| --- | --- | --- |
| Shared repository standards | `bijux-std` | Canonical files, capability contracts, checksums, generators, and validation |
| Product behavior | Consumer repository | Domain code, repository-specific automation, release policy, tests, and content |
| Live GitHub administration | `bijux-iac` | Applied organization and repository settings managed through provider APIs |

The distinction between declared and applied governance is intentional.
`bijux-std` owns versioned files such as workflows, ruleset declarations,
templates, and policy checks. `bijux-iac` owns the live GitHub settings that
cannot be established merely by committing those files.

Do not place product code, domain logic, repository-specific release behavior,
or one-off automation here. Conversely, do not repair a shared standard
independently in every consumer. Correct the canonical source, validate it, and
then refresh consumers from the accepted commit.

## Publication Control

`bijux-iac` dispatches the applicable canonical publishers from protected `main`.
Each consumer configures `BIJUX_PUBLICATION_ACTOR_ID` with the controller App's
numeric bot identity. The publisher validates the original and triggering actors,
the exact `accepted_commit`, and successful required-check producer evidence
before admitting a job with publication credentials. Release publishers also
require an existing `release_tag` that resolves to that accepted commit.

The documentation publisher fetches the consumer's exact
`.github/standards/bijux-std.sha` from the official GitHub repository into its
`artifacts/` cache before resolving configuration or running build commands.
It exports `BIJUX_STD_ROOT` and `BIJUX_STD_REF` so documentation tooling verifies
the same immutable source that the consumer accepted.

Human product CI continues to build and verify applicable documentation.
Documentation deployment requires manual dispatch; successful verification
does not deploy a site.
Publication requires a separate authenticated manual dispatch. See the
[publication contracts](shared/bijux-gh/README.md#manual-publication-controlled-by-iac)
for the controller permissions and admission requirements.

Pollenomics automatic source admission runs formatting checks, strict lint and
security auditing for its runtime, compatibility, development and LRA packages.
Its `verification-ready` aggregate certifies those retained source checks;
it does not certify scientific results, product tests or publication readiness.
Scientific verification remains owned by the product repository and available
through explicit manual workflows.

## Dependency Proposal Admission

All governed repositories declare `dependency_pull_requests: notification-only`
and `dependency_merge: owner-consolidation`. Dependabot proposals and the exact `github-actions[bot]` proposal branch
`automation/dependency-lock-refresh` receive one read-only owner review notice. Product and governance jobs are excluded using
the original PR author, even when a human reruns an event. Their distinct
`unverified dependency /` names cannot satisfy required verification contexts.
An owner consolidates supported dependency changes into a locally qualified
human PR before normal merging. The former automatic merge workflow is a
manual explanation of this policy and grants no merge authority.

The governed repositories except Masterclass and Ontology declare
`main_verification: accepted-pull-request`; their
normal PR merge does not repeat the same complete verification on a main push.
GitHub updates its dependency graph from supported manifests and lockfiles.
Manual publication verifies the exact human PR that produced current main,
its normal merge parents, and latest required Actions checks including owner
approval. An older successful PR cannot authorize a different main revision.

Masterclass and Ontology declare `main_verification: existing-events`; Ontology
retains its repository-owned product verification events. Masterclass’s bounded bot-policy
promotion retains the accepted runtime pin and documentation/program execution
bytes, while recording a separate exact accepted execution-policy SHA in
`.github/standards/dependency-notification-source.json`. The source-owned
Masterclass verifier admits only that fixed baseline composition. Its governance
source selector reads the explicit policy authority; product and documentation
jobs keep their existing payloads and events.

## Foundation authority candidates

The reviewed repository profiles contain a closed `foundation_authority` schema
for Std and IaC. Schema 3 defaults to `github-owned` with GitLab execution prohibited.
GitHub publication ownership is desired; its active writer remains `none` until
separate qualified publication control enables it. Schemas 1 and 2 retain their
exact earlier declarations for historical replay. The `github-qualification`,
`frozen`, `github-validation` and `github-owned` profiles describe prospective states; selecting a
candidate never records observed ownership, activates a writer, enables Actions,
or makes a candidate check required. The frozen state has no integration or
publication writer. Each identity includes its provider, host, exact project or
repository ID and path; personal GitLab mirrors remain nonexecuting. Canonical
GitLab projects retain their identities and become nonexecuting only in the
prospective frozen, read-only validation or GitHub-owned states.

The schema-2 `github-validation` state separates enabled, read-only GitHub
qualification from writer activation. It has no development owner, integration
writer, publication writer or applied required contexts; both GitLab execution
paths are prohibited. Its use requires retained history custody and quarantined,
source-bound workflow roots. The frozen state continues to describe disabled
execution. Schema-1 inputs retain their exact historical four/seven-context
meaning and cannot select the added state.

Generate each foundation separately into a fresh directory under `artifacts/`:

```sh
python3 .github/scripts/render_repo_configs.py \
  --repo bijux-std --foundation-candidate github-qualification \
  --candidate-source-sha "$(git rev-parse HEAD)" \
  --candidate-output artifacts/foundation-authority/std-qualification
python3 .github/scripts/render_repo_configs.py \
  --repo bijux-iac --foundation-candidate github-owned \
  --candidate-source-sha "$(git rev-parse HEAD)" \
  --candidate-output artifacts/foundation-authority/iac-ownership
```

The owning generator verifies complete source inputs and all 14 default
projections, including managed membership, absent paths and executable modes.
Only `candidate.json` describes the selected foundation's prospective change.
Other repositories, including both documentation hubs, keep exactly the same
projection as this source's default. The output neither refreshes consumers nor
advances their pins. Changes to global contract, generator, source-snapshot and
checksum metadata are separate from unchanged default workflow and configuration
payloads; a downstream standards refresh would still carry that metadata.

A candidate's contract schema and canonical JSON SHA-256 digest bind at consumption
to an independently fetched, clean, exact accepted GitHub Std commit. The SHA is
supplied to the projection, avoiding a self-reference in authored contract bytes.
A candidate receipt labels acceptance unverified: configured transport identity,
recognized checkout layout and an App-published immutable GitHub snapshot do not
establish development authority or live qualification. Native candidate contexts
expect GitHub Actions App `15368`; historical GitLab publication used App `5768636`.
Workflow declarations record source ownership, runtime path, event population and
source-ref meaning without claiming those jobs have qualified.

Std owns the complete native standard and review roots and the checkout-free
`producer-signing.yml` callee. Both roots pin an earlier immutable Std commit
containing that callee; they do not depend on a temporary qualification repository.
The owning standard family includes `policy / github` among its 85 validation
owners, followed by its separate origin signer. The report and authenticated
whole-family census require that policy job; Std has no duplicate standalone
policy runtime. Shared and isolated defaults retain their historical 84-owner
family. Historical 84-owner proofs cannot qualify the owning 85-owner family.

Browser qualification requires unique scope, project, case and physical JUnit
member identities. Distinct members may contain identical bytes; one member
cannot represent separate shards. Root JUnit test and outcome totals are
mandatory. Child suites may omit outcome totals; present totals must agree
with the complete passing testcase population and root. Result retries, errors,
annotations and engine versions must have the supported types before any case
is credited. Both the local aggregate CLI and signed-family collector use this
same verifier. Independent native check collection rejects conflicting physical
check URLs before joining jobs to checks, including across historical suites.

The prospective Std policy requires the four policy/standard/report contexts plus
`std / origin / execution origin` and `policy / origin / execution origin`.
The prospective IaC policy requires its existing seven contexts plus
`iac / origin / execution origin`, `common / origin / execution origin` and
`review / origin / execution origin`. Every context is bound to App `15368`.
IaC owns its infrastructure, common and review roots and their separate callees;
the declaration grants no production trust to an isolated fixture.

GitHub is the development and integration authority for both Std and IaC.
The live Std ruleset requires the six GitHub Actions contexts above and retains
history protection; the former GitLab publisher no longer writes GitHub `main`.
The authority profiles are declarations, not live provider readbacks. Some
retained schema-1/2 contracts describe the earlier GitLab-owned default; do not
apply those historical inputs to restore an old writer.
GitLab history remains available for earlier revisions.

IaC's infrastructure declaration admits `pull_request` and `workflow_dispatch`
for read-only validation of `iac / contracts`, `iac / plan` and
`iac / governance`. It continues to require a qualified, exact IaC source
revision. The manual event declares a supported qualification route; it grants no application
or publication authority and does not enable execution. IaC owns the validation
adapter and its actual producer qualification.

The historical GitLab publisher required Actions disabled and is no longer the
active integration route. The root `.gitlab-ci.yml` refuses every pipeline and
imports no runtime, standards or publisher include. Both canonical and personal
foundation GitLab projects are archived; public history remains readable. Disabled
CI can make job APIs unavailable, so a failed job census is not an empty history.
The explicit `gitlab` capability retains historical adapters and fixture inputs,
including IaC publication-history compatibility. It is not active bootstrap supply.
GitLab source acquisition requires an explicit historical-replay flag and exact
commit; active validation resolves only GitHub source and public locked supply.
Preserve historical projects, refs, tags and review evidence; a profile edit alone
cannot restore a former writer or establish the state of a live provider.

## System Model

```mermaid
flowchart LR
    A[Canonical sources<br/>shared/] --> B[Contracts and generators]
    B --> C[Checksums and self-validation]
    C --> D[Accepted bijux-std commit]
    D --> E[Capability-selected update]
    E --> F[Consumer .bijux/shared/]
    F --> G[Consumer validation and CI]
    B --> H[Repository-local .github/ policy]
    H --> C
    I[bijux-iac] --> J[Live GitHub settings]
    H -. declares expected policy .-> J
```

Changes move left to right. Canonical sources must pass their own contracts
before consumers pin and vendor them. Consumer repositories never depend on a
developer's local checkout or on the moving state of `main`.

## Shared Packages

The managed inventory is declared in
[`shared/bijux-checks/bijux-std-checks.yml`](shared/bijux-checks/bijux-std-checks.yml).

| Package | Stable responsibility |
| --- | --- |
| [`shared/bijux-ci`](shared/bijux-ci) | Provider-neutral discovery, allocation, execution outcomes, and coverage contracts |
| [`shared/bijux-makes`](shared/bijux-makes) | Language-neutral Make entry points, artifact containment, documentation execution, help, and gate composition |
| [`shared/bijux-makes-py`](shared/bijux-makes-py) | Python-specific formatting, linting, testing, packaging, and environment targets |
| [`shared/bijux-makes-rs`](shared/bijux-makes-rs) | Rust and Cargo gates, nextest lanes, slow-test selection, and pinned-source full-suite execution |
| [`shared/bijux-docs`](shared/bijux-docs) | MkDocs shell, visual assets, navigation registry, synchronization, and documentation checks |
| [`shared/bijux-checks`](shared/bijux-checks) | Capability selection, remote synchronization, digest validation, and standards reporting |
| [`shared/bijux-gh`](shared/bijux-gh) | Canonical GitHub workflows, templates, policy scripts, and repository governance sources |

[`shared/shared-dir-sha256.txt`](shared/shared-dir-sha256.txt) records the
canonical digest of every managed shared package. The root [`.github/`](.github)
tree contains this repository's own rendered configuration and policy
workflows. Consumer-specific GitHub files are selected from the manifest-driven
sources rather than copied indiscriminately.

## Capability Contract

Consumers request coherent capabilities. The `common` capability is always
present because synchronization, checks, GitHub governance, and
language-neutral Make behavior form the baseline contract.

| Capability | Managed content |
| --- | --- |
| `common` | `bijux-ci`, `bijux-makes`, `bijux-checks`, and `bijux-gh` |
| `docs` | `bijux-docs` |
| `python` | `bijux-makes-py` |
| `rust` | `bijux-makes-rs` |
| `node` | `bijux-makes-node` |

For example, a Rust repository with a documentation site adopts:

```bash
BIJUX_STD_REF=<accepted-commit-sha> \
BIJUX_STD_CAPABILITIES="docs rust" \
make bijux-std-update
```

Explicit selection removes managed packages outside the selected capability
set. Omitting `BIJUX_STD_CAPABILITIES` retains the complete inventory for
repositories that consume every package. Unknown capabilities fail closed.

`BIJUX_STD_REF` accepts a SHA, branch, or tag, but downstream repositories
should commit updates produced from an accepted full commit SHA. An exact pin
makes the source auditable, prevents a moving branch from changing the result,
and allows the same bytes to be reproduced in CI.

## Consumer Layout

Managed packages are vendored into `.bijux/shared/` in each consumer:

```text
.bijux/
├── checks.consumer.json
└── shared/
    ├── bijux-ci/
    ├── bijux-checks/
    ├── bijux-gh/
    ├── bijux-makes/
    ├── bijux-makes-rs/
    └── shared-dir-sha256.txt
```

The exact directories depend on selected capabilities. A root-level `shared/`
tree in a consumer is not a second source of truth and is rejected as layout
drift. Checkout, staging, report, cache, and validation output belongs under
the consumer's `artifacts/` directory.

Consumer repositories configure the shared contract through their own Make
files and repository manifests. They may extend shared targets with
domain-specific gates, but they must not silently change the meaning of a
standard target such as `test`, `lint`, or `docs-check`.

## Change and Adoption Flow

**Author in `bijux-std`.** Change the package that owns the behavior. Update its
contract, tests, generated surfaces, and canonical digest together.

**Validate the source.** Run standards checks and contract tests. Generated
configuration must reproduce a clean worktree, and checksum verification must
match the committed content.

**Merge through review.** CI validates standards, contracts, reports, pinned
actions, and repository policy. The accepted commit becomes the immutable
source for downstream adoption.

**Refresh consumers.** Each consumer updates from that exact commit with its
declared capabilities, reviews the vendored diff, recomputes its managed
checksum manifest, and runs its repository gates.

**Promote independently.** Consumers merge their own updates only after local
behavior remains green. A standards merge does not silently mutate downstream
repositories.

This separation keeps a shared change reviewable both as a platform decision
and as an adoption decision in every affected product.

## Commands

Run these commands from the repository root.

| Command | Purpose |
| --- | --- |
| `make bijux-std-checks` | Validate the shared inventory, content digests, consumer contract, and repository policy |
| `make contract-tests` | Exercise synchronization, capability, checksum, Make, and policy contracts |
| `make bijux-std-update` | Refresh managed standards from the configured canonical source |
| `make bijux-std` | Run the standard compliance check entry point |
| `make ui-test` | Run viewport-aware regression checks for the shared documentation shell |
| `make ui-test-navigation` | Exercise shared navigation journeys |
| `make ui-test-release-gate` | Run the complete documentation-shell release gate |

Live documentation navigation can be checked against deployed sites with:

```bash
BIJUX_LIVE_E2E=1 make ui-test-live-navigation
```

The shared Make contracts document additional configuration and extension
points:

- [`shared/bijux-makes/CONTRACT.md`](shared/bijux-makes/CONTRACT.md)
- [`shared/bijux-makes-rs/CONTRACT.md`](shared/bijux-makes-rs/CONTRACT.md)
- [`shared/bijux-checks/README.md`](shared/bijux-checks/README.md)

## Integrity and Generated Content

There are two distinct integrity layers:

- [`shared/shared-dir-sha256.txt`](shared/shared-dir-sha256.txt) attests the
  canonical shared package directories;
- [`.github/bijux-std-shared.sha256`](.github/bijux-std-shared.sha256) attests
  managed GitHub files in this repository.

Consumer capability synchronization owns each consumer's scoped shared
manifest. GitHub configuration synchronization must preserve that manifest so
unselected language libraries do not become accidental requirements.

Repository configuration is rendered from typed manifests, including
[`.github/standards/repo-config.manifest.json`](.github/standards/repo-config.manifest.json)
and
[`.github/standards/workflow-inventory.json`](.github/standards/workflow-inventory.json).
Generated output must be changed through its source manifest or generator.
Hand-editing a synchronized consumer file creates drift and will be rejected by
the checks.

[Reviewed repository profiles](.github/standards/repository-profiles.json) record
capabilities and product check ownership when a repository keeps its own CI.
`bijux-ontology` consumes the common and Python standards for its vocabulary,
adapter, reasoning, and internal tooling packages. Its authored verification
workflow remains repository-owned; registration enables governance and its
Python 3.11/3.13 product checks without assigning documentation or release jobs.
Run `python3 .github/scripts/build_repo_manifest.py --repository-profiles-only`
to regenerate reviewed profiles without recapturing unrelated repositories.
The [Node workspace registry](.github/standards/node-workspaces.json) may be empty.
An empty registry does not enable a Node publication workflow.

## CI and Review Governance

The primary workflow,
[`.github/workflows/bijux-std.yml`](.github/workflows/bijux-std.yml), keeps
standards and contract checks independent for early feedback. Its required
report also waits for the applicable rendered qualification:

- `std / standard` verifies managed GitHub checksums, pinned actions, and the
  standards contract;
- `std / contracts` runs the contract test suite;
- `std / report` requires successful standards/contracts and, in `bijux-std`,
  the complete navigation and publication aggregate before running the shared
  check runner. Failed, cancelled or skipped rendered jobs cannot leave this
  required context green. Consumers require the std-only navigation aggregate
  to be explicitly inapplicable; their product-owned publication gates remain
  separate. Reports are retained for investigation.

Rendered qualification runs for every `bijux-std` pull request, including
Dependabot, as well as merge groups and main pushes. The existing required
`std / report` context enforces this dependency without changing the four
baseline required check names. The report records the actual current-attempt
frontend job durations and rejects any incomplete or unsuccessful job, or
assigned execution at or above the shared profile's three-minute limit. Std-owned
native jobs use five minutes for these short jobs, with matching collector bounds,
after observed checkout and bootstrap overhead exhausted the earlier ceiling.
Longer job limits and shared consumer profiles remain unchanged.
Queue delay is reported
separately; the budget does not claim control over provider availability.

Separate policy workflows validate GitHub configuration and pull-request
approval. An owner-authored pull request requires the
`owner-self-signoff` label as an explicit review decision. Required status
contexts and merge behavior are governed by the checked-in ruleset and the live
settings applied by `bijux-iac`.

Changes should be split by durable intent. A shared implementation, its tests,
its generated output, and its checksum update belong together when they are
inseparable for correctness. Unrelated standards must remain independently
reviewable.

## Deciding Where a Change Belongs

A change belongs in `bijux-std` when multiple repositories should consume the
same behavior and divergence would be a defect. It belongs in a consumer when
the behavior expresses that product's domain, release policy, supported
toolchain, data model, or operational needs. It belongs in `bijux-iac` when the
change applies live organization or repository administration through an API.

When the boundary is uncertain, start with the owner of the invariant. Shared
mechanics belong here; product decisions do not.

## License

This repository is licensed under the [MIT License](LICENSE).

### Local contract runtime

The native renderer contracts use Node 24.21.0 and Bash 4 or later. Select those
runtimes before running `make contract-tests`; the default macOS Bash 3.2 lacks
required shell syntax. Install the exact Python fixture graph from
`tests/bijux-docs/generated/requirements.lock.txt` into an environment under
`artifacts/` and select that environment's `python3`. System Python without this
graph cannot load all contracts. The Make target installs its pinned diagram
runtime under `artifacts/website-security/dependencies`.
