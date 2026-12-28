# Foundation executable image release contract

This package declares a separate executable-image capability for exactly
`bijux/bijux-std` and `bijux/bijux-iac`. Existing product ORAS bundles retain their
own media, paths, switches and publisher identity. Declaring an image profile
never grants publication authority.

`contracts.py` owns the exact workflow dispatch fields and produces their source
schema. The canonical workflow is `release-foundation-image.yml`; its candidate
operation carries no prior producer or promotion fields. Promotion binds an
accepted source, stable version tag, exact candidate run and attempt, tested image
digest, complete platform-manifest map and the semantic candidate-evidence JSON
SHA256. That last hash is distinct from a provider artifact's outer ZIP digest.
The actual repository ID selects the profile and canonical destination; callers
cannot supply an alternate namespace. Version must match the actual source/tool
report, rather than acquiring an arbitrary requested tool version.

`oci.py` verifies bounded ordinary layout files, all content-addressed bytes and
the complete supported platform/configuration population against independently
supplied source intent. It reports licence labels and expected paths separately
from physical filesystem/third-party licence qualification. A tar bundle cannot
be treated as a successful executable smoke test. Existing native verification
artifact limits remain separate from this explicit OCI transfer domain.

## Explicit accepted-source API

A controller must first verify the complete shared root against its accepted Std
pin and managed checksums. It can then load the finite read-only contract closure
without adding directories to `sys.path` or claiming generic `consumer` module
names in its process:

```python
from pathlib import Path

shared_root = Path(VERIFIED_SHARED_ROOT)
loader = shared_root / "bijux-gh/scripts/foundation_image/source.py"
namespace = {"__file__": str(loader), "__name__": "bijux_foundation_source"}
exec(compile(loader.read_bytes(), str(loader), "exec"), namespace)
api = namespace["load_api"](shared_root, expected_source_files=VERIFIED_SOURCE_FILE_HASHES)
normalized = api.contracts.inputs(dispatch_inputs, repository, repository_id=repository_id)
```

`load_api` returns API schema 1, `contracts`, `oci`, `evidence`, a captured-byte SHA256 and a
per-file source hash census. The mandatory `expected_source_files` is the exact
finite relative-path/SHA256 map independently derived from accepted Git objects;
the factory compares it before executing any captured module. A post-return hash
comparison alone cannot authorize execution. The captured-byte SHA256 is not a Git commit or
provider approval. Consumer dependencies are a finite four-module closure loaded
under a private source namespace, preserving caller module/path state and other
loaded source versions. The factory refuses aliases, multiple links, oversized or
changed source files. It compiles captured bytes and does not create bytecode
caches in the accepted checkout. Missing old-source APIs remain unavailable;
there is no fallback to another local Std checkout.

The source CLI/context adapters are profile-owned. Std uses its explicit Python
script interface. IaC source modules use `-E -s -B -m` from the verified checkout:
`-I -m` is reserved for its installed image package because isolated Python removes
the source working directory. Neither adapter learns trust from candidate data.

## Candidate evidence

`evidence.create` assembles schema 1 `foundation-executable-image` evidence from
actual retained context, whole OCI graph, whole-platform executable/source-parity
qualification, source version, SBOM and provenance bytes. `evidence.candidate`
requires the independently normalized request, independently authenticated producer
and exact retained artifact bytes. Descriptor paths, media types, byte sizes and
hashes are exact. Producer claims must bind the accepted main commit, owning
workflow, actual run/attempt and Actions App 15368; the JSON cannot authenticate
itself. Promotion additionally binds the semantic candidate JSON hash and both
platform manifests. Partial qualification or archive media cannot satisfy it.

The custom provenance predicate is
`https://bijux.github.io/attestations/foundation-image/v1`; it binds the executable
OCI subject to its source, producer and context hash. Producing that statement is
separate from verifying its maintained signature and provider/source closure.
SBOM syntax and root project licence qualification do not assert third-party
licence compliance or absence of vulnerabilities.

The old ORAS default and executable profiles share `ghcr.io/<repository>`.
Version ownership therefore covers that whole package/tag across media types.
An unresolved archive claim, partial copy or unknown prior image publisher blocks
promotion; a workflow rename never clears history. Product ORAS paths and media
remain unchanged. No mutable `latest` alias, deletion of old supported digests or
candidate-derived publication approval is part of this capability.
