# Start here: install and run <APP NAME>

<!-- Template: copy to docs/start-here.md in the app, replace every <ANGLE BRACKET> placeholder, delete this
     comment and the lines that do not apply. Convention: project-scaffolding docs/repo-standards/readme-and-docs.md
     ("Start here and quick reference"). Run every command once on a clean checkout so each success check is
     observed. Use the repo's .venv interpreter by path, never an activated shell. -->

This page takes <APP NAME> from a fresh clone to a running app, one step at a time. Each step has a command, a check that it worked, and what to do if it did not. How the app works once it runs: [quick-reference.md](quick-reference.md). Updating and moving to another PC: [install.md](install.md).

## 1. Check the prerequisites

You need <e.g. Windows 10 or 11, `git`, Python 3.11 or newer, ANY EXTERNAL TOOL WITH WHERE TO GET IT>.

```powershell
git --version
py -3 --version
```

- **Check:** both print a version, <e.g. Python is 3.11 or newer>.
- **If it fails:** install the missing tool from <WHERE>, open a new terminal and run the check again.

## 2. Clone and set up

```powershell
git clone <REPOSITORY URL>
cd <FOLDER>
.\setup.bat
```

<REPLACE WITH THE APP'S OWN SETUP IF IT HAS NO setup.bat: create `.venv`, then install `requirements.txt` with `& .\.venv\Scripts\python.exe -m pip install -r requirements.txt`.>

- **Check:** the run ends with `Setup complete` and exits 0.
- **If it fails:** the report names the failing item (`missing` or `unknown`). Fix that item and run `.\setup.bat` again; a second run changes nothing that is already done.

## 3. Configure

<ONLY IF THE APP HAS CONFIG: say which file setup created from its sample (e.g. `config/config.json`) and which keys to review.>

- **Check:** <e.g. `& .\.venv\Scripts\python.exe -m src.config --check` prints `ok`>.
- **If it fails:** <WHAT THE MESSAGE MEANS AND THE KEY TO FIX>.

## 4. Secrets (human)

<ONLY IF THE APP NEEDS SECRETS: name each `.env` key, what it unlocks and where the owner gets it. The owner types the value; an agent never does.>

- **Check:** <e.g. the key names are present in `.env`; never print the values>.
- **If it fails:** <WHAT THE APP REPORTS WHEN A KEY IS MISSING>.

## 5. Start the app

```powershell
<START COMMAND, e.g. .\tray.bat>
```

- **Check:** <e.g. `https://127.0.0.1:<PORT>/healthz` answers 200 and `/api/version` reports the checkout's commit>.
- **If it fails:** <WHERE THE LOG IS, e.g. `data/logs/`, AND THE COMMON CAUSE, e.g. the port is already in use>.

## 6. Optional: HTTPS and phone access (human)

<DELETE IF THE APP HAS NO PHONE OR REMOTE ACCESS. Name the certificate command, the trust step and the install-on-phone step, each with its check. These need the owner's device and accounts.>

- **Check:** <e.g. the phone opens the app's HTTPS address without a certificate warning>.
- **If it fails:** <e.g. the certificate is not trusted on the phone: repeat the trust step>.

## Next

- How the app works behind the screens: [quick-reference.md](quick-reference.md).
- Update, migrate, uninstall: [install.md](install.md).

## For an agent

Work the steps in order and run each success check before the next step. Stop and ask the owner at every step marked **human**: <LIST THEM, e.g. step 4 (sign-in password), step 5 (HTTPS certificate trust), step 6 (phone install)>. Never invent a secret, never write a value into `.env` the owner has not given, and never delete a file to get past a failed step.
