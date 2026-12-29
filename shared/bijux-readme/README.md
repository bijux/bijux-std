# Repository presentation metadata

`bijux_readme.metadata` reads package presentation facts from native manifests without
contacting a registry or modifying the consumer. Rust callers supply their
existing Cargo package catalogue and workspace manifest; Python callers supply
the manifests selected by their existing workspace or package catalogue. This
module does not maintain a second editable package inventory.

- `rust(root, manifests, workspace='Cargo.toml')` resolves supported inherited
  repository and documentation fields from the native Cargo workspace.
- `python(root, manifests)` reads native Python project names and URL fields.
- `documentation(repository, site)` represents a documentation-only consumer
  without inventing package or container destinations.

Selected manifests must be distinct bounded ordinary files within the physical
consumer root. Duplicate normalized names, aliases, missing inheritance and
malformed publication selections refuse. Private packages and custom-only Cargo
registries do not acquire a public distribution. Missing repository or docs
metadata remains absent. Container destinations are never inferred.

The returned availability is always `unverified`: a manifest describes a
package, and does not prove that a registry version, image or public site exists.
Rendering, availability observation and changing an authored README are separate
responsibilities.

`bijux_readme.discovery.discover` resolves native Cargo or Python workspace
membership, including native exclusions and an explicitly selected existing
Python catalogue. A README declaration never stores package names. Missing,
recursive, escaping and aliased member selections refuse.

`bijux_readme.presentation.plan` returns proposed README bytes and a digest-bound
read-only plan. It owns only the `bijux-readme:generated` block and preserves all
authored text outside it. A first generation follows the authored repository
heading; existing generated ownership requires an explicit migration. Purpose
and capabilities precede verification, distribution and documentation groups.
Metadata alone labels destinations unverified. An optional independent observer
may supply availability states; formatting does not certify those observations.

`bijux_readme.ownership.apply` requires the exact current plan digest, a fresh
source reobserver and an exclusive local writer lock. It retains fsynced original
bytes before replacement, preserves the ordinary README mode and records its
acknowledgment separately. Interrupted intent remains available for inspection.
`rollback` checks the same physical root and current README before restoring;
later authored changes refuse rather than being overwritten. Recovery records
are local data, not provenance, approvals or provider outcomes. The supported
writer hosts are Linux and macOS. Uncooperative concurrent filesystem writers
remain outside the cooperative local lock; use an isolated clean working tree.
