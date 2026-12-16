# Public dashboard workflow

1. [Prepare](tools/CONTEXT.md) the percentage snapshots from read-only sources.
2. [Check](tests/CONTEXT.md) the actual files and synthetic cases.
3. [Serve](docs/CONTEXT.md) the reviewed files and verify the public dashboard.

Each snapshot's `checked` timestamp records its last published observation.
The website is static. Private accounting and source configuration stay on the host.
