# Glossary

project-scaffolding's own words. Read it, and the [fleet glossary](docs/fleet-glossary.md), before naming anything. A fleet term is used as the fleet glossary defines it and never defined here again. Format: [docs/repo-standards/glossary.md](docs/repo-standards/glossary.md).

**Component catalog**: The `[components]` table in this repo's `.fleet.toml`, one row for each component it publishes for vendoring.

**Shape**: A repo layout preset declared as `shape` in `.fleet.toml`, naming the root folders a repo of that kind must have.

**Propagation**: Re-vendoring a component's new bytes into every adopter that lists it, one PR per adopter.
