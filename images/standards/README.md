# Runnable standards image context

The context factory reads one full committed revision from the canonical Std Git
repository. It never packages current working-tree edits, ignored artifacts or a
sibling checkout. Its genuine sparse Git export contains only `shared/`, `LICENSE`
and `NOTICE` in the working tree, with actual commit/tree/blob objects and a shallow
history boundary. The existing physical source verifier checks that export. It is
not an independently approved release or a claim that the revision is accepted main.
All tree objects are retained, but nonconsumer blobs and earlier history are
intentionally unavailable. This sparse source export is not a repository backup.

```sh
python images/standards/context.py --revision FULL_COMMITTED_SHA \
  --output artifacts/runnable-standards/context --fetch-runtime
docker build --network none --platform linux/arm64 \
  --tag bijux-std:local artifacts/runnable-standards/context
```

Without `--fetch-runtime`, all locked APKs must already be materialized under
`artifacts/runnable-standards/runtime/apks` (or an explicit `--apk-cache` directory).
Missing, changed or aliased archives refuse; the factory never replaces poisoned
cache entries. The lock records the full ARM64 and AMD64 archive populations from
Alpine 3.25, including each exact version, architecture, size and SHA256. Downloads
use the fixed official origin, and installation verifies Alpine signatures with
the pinned base image's keyring. Build installation is offline. The immutable
Python base actually contains Python 3.14.11 and Alpine 3.25.1. Git is 2.56.1.
No pip or browser/test-tool installation is part of the final executable contract.
ARM64 and AMD64 are separate platform identities; an emulated AMD64 run is not a
native AMD64 qualification. Image publication and promotion use a separate route.

The installed entrypoint is fixed at `/opt/bijux-std/entrypoint.py`, with user
`65532:65532`. Version, discovery, check and plan call the embedded consumer Python
API directly. They support a read-only root filesystem, no network and read-only
consumer mounts. Declaration, materialization and recovery commands remain
host-owned and are refused by this wrapper. `export-source` returns only the versioned JSON contract containing
the exact source revision, Git-pack SHA256 and base64 bytes; raw packs are bounded
at 16 MiB. It grants no trust independently of the host's reviewed runtime record.

Image `update` is stage-only:

```sh
REVIEWED_IMAGE=sha256:FULL_REVIEWED_IMAGE_INDEX_DIGEST
docker run --rm --pull never --platform linux/arm64 --read-only --network none --cap-drop ALL \
  --security-opt no-new-privileges \
  --mount type=bind,src=/absolute/consumer,dst=/absolute/consumer,readonly \
  --mount type=bind,src=/absolute/owned-output,dst=/output \
  "$REVIEWED_IMAGE" --root /absolute/consumer --output /output/stage \
  update --plan-sha256 REVIEWED_PLAN_SHA256
```

Replace the illustrative digest only after independently reviewing the source,
runtime record and exact platform/index/configuration bindings. The host resolver
performs these checks; a local build tag or an image's version output alone does
not establish release trust.

The parent output must be exclusively owned for this operation and writable by
the runtime user; `stage` must not exist. It must be separate from the consumer
tree, without aliases. The adapter checks the current plan and conflicts, stages
only changed owned after-images plus the managed index, explicitly records
removals, and atomically publishes the complete directory with `stage.json`.
It never applies changes or deletes input files. A failed staging attempt cannot
publish a successful partial stage. The host independently compares the full plan,
population, descriptors and bytes with its own immutable-source observation before
using the existing reviewed transaction/recovery kernel. Staged output alone
cannot authorize host ownership or mutation. Filesystem or abrupt-exit uncertainty
does not establish a successful stage or an applied update.

## Local qualification and cost boundary

The 2026-12-28 source candidate `c0a6dd463fb6129e6f75214b6ab72af2dbe226dd`
was built with no cache reuse and offline APK installation in 14.377 seconds,
with its locked base and APK archives already materialized. It ran in a native
Linux ARM64 Docker VM on macOS ARM64; AMD64 execution is explicitly emulated.
This is local candidate evidence, with no registry publication or public-pull claim.

Thirty-nine public CLI invocations exercised Python, Cargo-workspace, Node and
manifest-less roots, migration from a retained previous candidate, read-only
checks, separate update staging, no-op, managed edits and independent pins.
Caught mid-update failure restored original bytes automatically; abrupt exit
required explicit offline recovery. The Cargo fixture's 35 owned package files
matched the native SHA-mode result byte for byte. These small fixed fixtures are
functional evidence, not product/scientific tests or a workload capacity promise.

| Operation on the Cargo fixture | Observed seconds |
| --- | ---: |
| Read-only runtime resolution | 0.059 |
| Offline image/source materialization | 1.015 |
| Image check after installation | 0.783 |
| Reviewed image staging and host application | 2.100 |
| Image update no-op, including writer exclusion | 2.448 |
| Native SHA check, macOS ARM64 Python 3.14.10 | 0.642 |
| Native SHA application | 0.672 |

Image mode remains optional. These timings include local engine/host verification
and do not establish native AMD64, hosted-runner or large-repository performance.
Both platform archives were scanned with their actual architecture checked;
the tool reported zero detected vulnerabilities/secrets, while its Alpine EOL
catalogue and third-party SBOM warnings remain. The source-only index-lookup
correction reused those reports after checking identical pinned runtime inputs
and unchanged readable runtime-file hashes; it did not claim a new scan or a
zero-CVE guarantee.
