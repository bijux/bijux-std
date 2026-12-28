# Python quality evidence

Each `quality` attempt removes its configured success marker before hooks or
tools run. A failed or interrupted attempt retains diagnostic logs and cannot
reuse the prior marker. Successful completion atomically publishes a new marker
with the compatible `OK` content after every required check, post-hook and
requested documentation build succeeds. Marker publication failure fails Make.

Use separate artifact directories when running independent quality attempts
concurrently. The marker is a local completed-attempt observation, not a signed
release or publication authorization.
