# fleet-helpers changelog

One entry per release, newest first. Each names its kind (major, minor or patch) and why; the rule is in [helpers-package.md](helpers-package.md#versioning).

## 1.0.1 (patch)

- `fleet_paths` and `fleet_root` start their walk from the app's `src/`, not from the installed package. In a worktree whose `.venv` is linked from another checkout they answered for that checkout.

## 1.0.0 (major)

The first release: the helpers that repos copied into `src/` become one installable package, so the shape is settled and semantic versioning applies from here. No repo pins an earlier version, so nothing can break.

- Every shared `src/` helper, imported as `src.<name>` exactly as its copy was, through the shim in the app's `src/__init__.py`.
- A helper finds the app's checkout through the app's `src` package (`repo_root()` in `src.build_info`), so the build identity, password file, certificates folder and `tray.bat` stay the app's own.
- A Pull that moves the `fleet-helpers` pin installs it before it reports `pulled`.
