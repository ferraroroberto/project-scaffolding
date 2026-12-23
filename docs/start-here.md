# Start here: install and run Project Scaffolding

This page takes the scaffold from a fresh clone to a running Streamlit app, one step at a time. Each step has a command, a check that it worked, and what to do if it did not. How the repo works behind the screens: [quick-reference.md](quick-reference.md). Turning the clone into your own app: [app-onboarding.md](webapp/app-onboarding.md).

## 1. Check the prerequisites

You need `git` and Python 3.11 or newer (Windows, macOS or Linux).

```powershell
git --version
py -3 --version
```

- **Check:** both print a version, and Python is 3.11 or newer.
- **If it fails:** install the missing tool from git-scm.com or python.org, open a new terminal and run the check again. On macOS or Linux use `python3 --version`.

## 2. Clone and create the environment

```powershell
git clone https://github.com/ferraroroberto/project-scaffolding.git
cd project-scaffolding
py -3 -m venv .venv
& .\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

On macOS or Linux: `python3 -m venv .venv`, then `./.venv/bin/python -m pip install -r requirements.txt`. The environment is never activated; every command calls its interpreter by path.

- **Check:** the last command ends with `Successfully installed` (or `Requirement already satisfied` on a repeat run) and exits 0.
- **If it fails:** the error names the package that did not install. Fix that package's prerequisite, or upgrade pip with `& .\.venv\Scripts\python.exe -m pip install --upgrade pip`, and run the install again; a repeat changes nothing that is already installed.

## 3. Start the app

```powershell
.\launch_app.bat
```

On macOS or Linux: `./launch_app.sh`. To start it without opening a browser: `& .\.venv\Scripts\python.exe -m streamlit run app/app.py --server.headless true --browser.gatherUsageStats=false`.

- **Check:** the browser opens the app, and its health route answers `ok` at the printed local URL followed by `/_stcore/health`.
- **If it fails:** the console window prints the error. The usual cause is a port already in use: stop the other Streamlit instance, or start this one with `--server.port <free port>`.

## Next

- How the repo works behind the screens: [quick-reference.md](quick-reference.md).
- Checking a change before it ships: `scripts/verify-before-ship.ps1` runs the whole gate ([README](../README.md)).
- Turning the clone into your own app: [app-onboarding.md](webapp/app-onboarding.md).

## For an agent

Work the steps in order and run each success check before the next step. No step needs a secret, an account or a sign-in, so none is marked **human**. Never delete a file to get past a failed step, and never activate the environment: call `.venv` by path.
