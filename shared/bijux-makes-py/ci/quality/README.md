# Python quality evidence

Each `quality` attempt removes its configured success marker and prior result
claims with a shell filesystem operation before invoking any Python helper,
hook or tool. A missing helper interpreter therefore cannot retain old success.
A failed or interrupted attempt retains diagnostic logs and cannot
reuse the prior marker. Successful completion atomically publishes a new marker
with the compatible `OK` content after every required check, post-hook and
requested documentation build succeeds. Marker publication failure fails Make.
Lint similarly invalidates its marker and Radon decisions before its pre-hooks
or text stage, then publishes success only after every configured lint duty.

Use separate artifact directories when running independent quality attempts
concurrently. The marker is a local completed-attempt observation, not a signed
release or publication authorization.

When `QUALITY_RUN_MKDOCS=1`, quality invokes the consumer's `docs-check` Make
target through `QUALITY_SELF_MAKE`; `QUALITY_DOCUMENTATION_TARGET` can select a
different target. The documentation owner configures the renderer, paths and
flags in that target. Legacy `QUALITY_MKDOCS_*` renderer settings are rejected
when this check is selected so a refresh cannot silently ignore them. A failed
or missing target prevents publication of the quality success marker.

Vulture, Interrogate and the configured Radon threshold retain separate raw
stdout, stderr and schema-1 result JSON. A nonzero tool status cannot become a
successful empty result. Vulture findings fail quality; its valid empty result
is distinct from a missing or failed executable.

Interrogate must provide a supported summary table with consistent per-file
counts, percentages and a mandatory matching `TOTAL` row. Missing, truncated or
malformed output supplies no coverage claim.
A valid empty documentation population is reported separately from fully
documented files. The tool's configured minimum and exit status remain decisive.

The Radon interpreter visits functions, class methods and nested closures.
Identical repeated method identities are reconciled, since Radon can emit both
a class-contained method and its top-level representation. Conflicting repeated
identities or unsupported blocks refuse. Each callable receives a threshold
decision; class aggregate complexity is not a callable decision. The JSON
producer must succeed before interpretation, and its raw output is retained.
