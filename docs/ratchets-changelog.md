# fleet-ratchets changelog

One entry per release, newest first. Each names its kind (major, minor or patch) and why; the rule is in [ratchets-package.md](ratchets-package.md).

## 1.0.0 (major)

The first release: the ratchets that repos copied into `scripts/` become one installable package, so the shape is settled and semantic versioning applies from here.

- Every ratchet script and its siblings as `fleet_ratchets.<name>`, with the command line, `.fleet.toml` tables, baselines and exit codes of the vendored copies. Installed, a ratchet serves the repo it is run in.
- The security ratchet with `security_rules.yaml` as package data, the contract helper (`fleet_ratchets.security_contract`) and its test template. Every security failure prints a `FAIL (security baseline)` line.
- Warn-first for rules added after this release: `WARN_FIRST` and the `switch_on` key, wired into the personal data ratchet. No rule is warn-first yet.
- The ratchet docs under `fleet_ratchets/docs/`.
