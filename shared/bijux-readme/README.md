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
Python registry links follow the selected existing catalogue's `badge_packages`
or its existing target/docs-package fallback; without an authoritative
catalogue selection, no PyPI link is inferred.

The returned availability is always `unverified`: a manifest describes a
package, and does not prove that a registry version, image or public site exists.
Rendering, availability observation and changing an authored README are separate
responsibilities.

`bijux_readme.discovery.discover` resolves native Cargo or Python workspace
membership, including native exclusions and an explicitly selected existing
Python catalogue. Cargo membership also includes bounded in-workspace path
dependencies, including inherited workspace dependencies. Excluded manifests
are not read. A README declaration never stores package names. Missing,
recursive, escaping and aliased member selections refuse.

`bijux_readme.presentation.plan` returns proposed README bytes and a digest-bound
read-only plan. It owns only the `bijux-readme:generated` block and preserves all
authored text outside it. A first generation follows the authored repository
heading; existing generated ownership requires an explicit migration. Purpose
and capabilities precede verification, distribution and documentation groups.
Metadata alone labels destinations unverified. An optional independent observer
may supply availability states; formatting does not certify those observations.
When several packages share one documentation URL, it is displayed once; the
native package inventory still determines which packages are present. Existing
generated badge blocks can be replaced only by setting `legacy_marker` to the
exact existing marker name, such as `bijux-core-badges`. A unique matching
start/end pair is required. The proposed migration retains everything outside
that block and rollback restores the original README bytes.

Select `readme@1` through the versioned component declaration and explicitly
refresh the selected Std source. Create a repository-owned `bijux-readme.json`:

```json
{
  "schema": 1,
  "kind": "docs",
  "repository": "https://github.com/example/project",
  "purpose": "Read the project documentation.",
  "capabilities": ["Find the supported guides."],
  "documentation": "https://example.com/docs/"
}
```

Set `kind` to `rust`, `python` or `docs`; Rust and Python package membership
comes from their existing native workspace or selected Python catalogue. From
the consumer root, run the selected `.bijux/shared/bijux-readme/readme.py`
with `plan` or `check`. After reviewing the proposed text, pass the exact plan
digest to `update --plan-sha256 DIGEST`; retain its receipt and use
`rollback --receipt PATH` to restore it. Add `--observe` only when an explicit
bounded public HEAD check is wanted; a successful response does not establish
package-version or release provenance. The same availability mode must be used
for planning and updating.

The component inventory is independent of the older broad capability groups.
The current component reader accepts earlier nine-directory sources and the
existing broad selections do not implicitly install this component. Older
component readers that require their source manifest to match the old complete
inventory fail closed against a source containing this additional directory;
upgrade the reader to a version that understands the new inventory before
selecting this source or component. Do not edit a managed manifest by hand.

## Representative local qualification

The command was exercised on isolated copies of committed README and native
package metadata, not on the source checkouts:

| Consumer | Source commit | Selection |
| --- | --- | --- |
| `bijux-core` | `70435da598b9500b0780c95da9650e230bcda247` | 9 Cargo packages and explicit existing badge-block migration |
| `bijux-phylogenetics` | `49275c129da7a6161af3e6774c3e03c409167dbf` | 3 catalogue packages, 2 selected for public badges |
| `bijux.github.io` | `85651619bfb80388d0f3da94524d249fdbf56c93` | Documentation only, with no package badge |

Each copy passed plan, update, drift check, unchanged second update and exact
README rollback. Chromium checks at 320 and 390 pixels found no horizontal
overflow and no missing badge alternative text in the generated blocks, using
downloaded badge SVGs replayed offline and a container that limits images to
its width. This is a
bounded layout observation, not a full accessibility audit or a downstream
adoption. A separate public HEAD observation of 13 Core destinations returned
seven HTTP 200 and six HTTP 404 responses; it does not establish registry
release provenance or the behavior of GET requests.

`bijux_readme.ownership.apply` requires the exact current plan digest, a fresh
source reobserver and an exclusive local writer lock. It retains fsynced original
bytes before replacement, preserves the ordinary README mode and records its
acknowledgment separately. Interrupted intent remains available for inspection.
Original and proposed README content are each limited to 1 MiB so the retained
recovery record remains readable for every admitted update.
`rollback` checks the same physical root and current README before restoring;
later authored changes refuse rather than being overwritten. Recovery records
are local data, not provenance, approvals or provider outcomes. The supported
writer hosts are Linux and macOS. Uncooperative concurrent filesystem writers
remain outside the cooperative local lock; use an isolated clean working tree.
