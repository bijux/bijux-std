# Runnable standards image context

The context factory reads one full committed revision from the canonical Std Git
repository. It never packages current working-tree edits, ignored artifacts or a
sibling checkout. Its genuine sparse Git export contains only `shared/`, `LICENSE`
and `NOTICE` in the working tree, with actual commit/tree/blob objects and a shallow
history boundary. The existing physical source verifier checks that export. It is
not an independently approved release or a claim that the revision is accepted main.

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
docker run --rm --read-only --network none --cap-drop ALL \
  --security-opt no-new-privileges \
  --mount type=bind,src=/absolute/consumer,dst=/absolute/consumer,readonly \
  --mount type=bind,src=/absolute/owned-output,dst=/output \
  bijux-std:local --root /absolute/consumer --output /output/stage \
  update --plan-sha256 REVIEWED_PLAN_SHA256
```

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
