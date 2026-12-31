#!/bin/bash
# The Mac half of the pre-merge check, sent by scripts/ci/mac_premerge.py over
# `ssh <host> bash -s -- <args>` (docs/testing/mac-runner.md, "Pre-merge check").
# It runs a branch's e2e tests on the Mac's WebKit with the nightly's settings
# and ends on one line: MAC_PREMERGE=pass|fail|unknown [flaky=N] [waited=N] [reason=...].
#
# Arguments (each already checked against a conservative character set by the
# PC half; the lists are space-joined tokens and may be empty):
#   1 repo  2 adopter url  3 adopter sha  4 scaffold url  5 scaffold branch
#   6 python version  7 test budget s  8 install cap s  9 run stamp
#   10 requirements  11 e2e args  12 test ids  13 samples folder
#   14 lock wait s  15 the word "bundle" when the PC spliced a git bundle into this script
#      (a private adopter), else absent
# No argument or variable here carries a credential: a private adopter's tree arrives
# inside the script text, read by the PC with its own git credentials.
#
# Holds the shared Mac lock (scripts/ci/mac_lock.py) for the whole run. A busy Mac
# (a nightly job, or the lock held) is waited for up to the lock wait, then is
# unknown: the merge is never blocked by it. The checkout is
# disposable; the venv is cached per repo and requirements hash: a new one
# replaces the repo's older ones, and one unused for 14 days is pruned. Junit files and traces stay in ~/mac-premerge-results on the Mac.
# macOS ships bash 3.2: no arrays under `set -u` when empty, no mapfile.
set -uo pipefail

# A non-interactive ssh session starts with PATH=/usr/bin:/bin:/usr/sbin:/sbin, so a Node
# installed under the Homebrew prefix is not found and an adopter that bundles its ES modules
# at start (npx esbuild) serves them separately. Appended, so a tool already on PATH wins.
for brew_bin in /opt/homebrew/bin /usr/local/bin; do
  case ":$PATH:" in
    *":$brew_bin:"*) ;;
    *) [ -d "$brew_bin" ] && PATH="$PATH:$brew_bin" ;;
  esac
done
export PATH

# An empty value arrives as this word (an MSYS ssh drops a quoted empty argument), and every
# value goes through unempty so none of them shifts the numbering.
EMPTY_ARG='@@EMPTY@@'
unempty() {
  [ "$1" = "$EMPTY_ARG" ] || printf '%s' "$1"
}
REPO=$(unempty "$1") ADOPTER_URL=$(unempty "$2") SHA=$(unempty "$3")
SCAFFOLD_URL=$(unempty "$4") SCAFFOLD_REF=$(unempty "$5") PYVER=$(unempty "$6")
BUDGET=$(unempty "$7") INSTALL_CAP=$(unempty "$8") STAMP=$(unempty "$9")
REQS=$(unempty "${10}") E2E=$(unempty "${11}") TESTS=$(unempty "${12}") SAMPLES=$(unempty "${13}")
LOCK_WAIT=$(unempty "${14}")
BUNDLE=${15:-}

LOCK="$HOME/.mac-ci-lock"
OWNER="premerge-$REPO-$STAMP"
# The longest holder is a nightly adopter job (its 90-minute cap); a lock older
# than that lost its holder.
STALE=6000
# How often a running nightly job is looked at again while waiting.
POLL=10
WAITED=0
# user-path-exempt: the fixed folder setup-python installs into on macOS
TOOLCACHE=/Users/runner/hostedtoolcache/Python
CACHE_ROOT="$HOME/mac-premerge-cache"
RESULTS="$HOME/mac-premerge-results/$REPO/$STAMP"
WORK=$(mktemp -d "${TMPDIR:-/tmp}/mac-premerge.XXXXXX")
HAVE_LOCK=0
TOOLS=""

verdict() {
  echo "MAC_PREMERGE=$1${2:+ $2}"
}

cleanup() {
  if [ "$HAVE_LOCK" = 1 ]; then
    "$TOOLS" "$MAC_LOCK" release --lock "$LOCK" --owner "$OWNER" >&2 || true
  fi
  rm -rf "$WORK"
}
trap cleanup EXIT

finish() {
  verdict "$1" "${2:-}"
  exit "$3"
}

# The newest toolcache interpreter whose version starts with $1 (e.g. "3.14").
toolcache_python() {
  local found
  found=$(ls -d "$TOOLCACHE/$1".*/arm64/bin/python3 2>/dev/null | sort -t. -k3 -n | tail -n 1)
  [ -n "$found" ] && echo "$found"
}

# Run "$@" in its own process group, killed whole after $1 seconds; prints the exit code.
capped() {
  local cap=$1; shift
  perl -e 'setpgrp(0, 0); alarm shift; exec @ARGV or exit 127' "$cap" "$@" &
  local pid=$!
  wait "$pid"
  local code=$?
  kill -TERM -- "-$pid" 2>/dev/null || true
  return "$code"
}

# The last error lines of an install log, fit for the verdict line, which is public: no folder of
# this Mac and no credential from an index URL.
install_error() {
  local lines
  lines=$(grep '^ERROR:' "$1" | tail -n 3)
  [ -n "$lines" ] || lines=$(grep -v -e '^[[:space:]]*$' -e '^\[notice\]' "$1" | tail -n 3)
  printf '%s' "${lines:-no output}" | tr '\r\n' '  ' \
    | sed -E -e "s#[^ '\"]*/mac-premerge\.[A-Za-z0-9]+/(adopter/)?##g" -e "s#$HOME#~#g" -e 's#://[^/@ ]*@#://#g' \
    | LC_ALL=C tr -cd ' -~' | tr -d '`|' | cut -c1-300
}

# Builds $VENV from the branch's requirements files, capped at $INSTALL_CAP; a failure sets REASON.
# pip resolves a relative `file:` requirement (a committed wheel) against the folder it runs in, so
# it runs in the checkout.
build_venv() {
  local log="$WORK/install.log" reqs="" r code
  for r in $REQS; do reqs="$reqs -r $r"; done
  # $reqs is checked tokens joined by spaces.
  capped "$INSTALL_CAP" bash -c "cd '$WORK/adopter' && '$PY' -m venv '$VENV' && '$VENV/bin/python' -m pip install -q --upgrade pip \
    && '$VENV/bin/python' -m pip install -q $reqs" >"$log" 2>&1
  code=$?
  cat "$log" >&2
  [ "$code" = 0 ] && return 0
  rm -rf "$VENV"
  # 142 is 128 + SIGALRM: the cap fired, so the log holds no error of pip's own.
  if [ "$code" = 142 ]; then
    REASON="installing the requirements ran past ${INSTALL_CAP}s"
  else
    REASON="installing the requirements failed: $(install_error "$log")"
  fi
  return 1
}

anon_git() {
  GIT_TERMINAL_PROMPT=0 git -c credential.helper= "$@"
}

# Prints one line, "pid=N age=E parent=listener|other", for a running job's worker and nothing
# when none runs. A worker is a process whose executable is Runner.Worker: a command line that
# merely contains the name (an editor, a grep, a shell wrapping a probe) is not a job, and the
# pid and age go into the verdict so a later report can be checked.
runner_worker() {
  ps -axo pid=,ppid=,etime=,command= 2>/dev/null | awk '
    { pid = $1; exe[pid] = $4; ppid_of[pid] = $2; age_of[pid] = $3; order[++n] = pid }
    END {
      for (i = 1; i <= n; i++) {
        pid = order[i]
        if (exe[pid] ~ /(^|\/)Runner\.Worker$/) {
          parent = (exe[ppid_of[pid]] ~ /(^|\/)Runner\.Listener$/) ? "listener" : "other"
          printf "pid=%s age=%s parent=%s\n", pid, age_of[pid], parent
          exit
        }
      }
    }'
}

# Takes the lock once no nightly job is running, waiting up to $LOCK_WAIT seconds in all; sets
# WAITED. The lock is never held while waiting on a job: a nightly job may be waiting for it.
take_mac() {
  local began left worker lock_line busy
  began=$(date +%s)
  while :; do
    left=$(( LOCK_WAIT - ($(date +%s) - began) ))
    [ "$left" -gt 0 ] || left=0
    worker=$(runner_worker)
    if [ -z "$worker" ]; then
      lock_line=$("$TOOLS" "$MAC_LOCK" acquire --lock "$LOCK" --owner "$OWNER" --wait "$left" --stale "$STALE")
      case $lock_line in
        LOCK=acquired*) HAVE_LOCK=1 ;;
        LOCK=held*) busy=${lock_line#LOCK=held }; break ;;
        *) finish unknown "reason=could not take the Mac lock" 3 ;;
      esac
      # The runner may have picked up a job between the first look and the lock.
      worker=$(runner_worker)
      if [ -z "$worker" ]; then
        WAITED=$(( $(date +%s) - began ))
        return 0
      fi
      "$TOOLS" "$MAC_LOCK" release --lock "$LOCK" --owner "$OWNER" >&2 || true
      HAVE_LOCK=0
    fi
    busy="the nightly runner is running a job, Runner.Worker $worker"
    left=$(( LOCK_WAIT - ($(date +%s) - began) ))
    [ "$left" -gt 0 ] || break
    [ "$left" -lt "$POLL" ] || left=$POLL
    sleep "$left"
  done
  finish unknown "reason=lock-wait-expired waited=$(( $(date +%s) - began )) ($busy)" 3
}

TOOLS=$(toolcache_python 3.13 || toolcache_python 3.14 || toolcache_python 3.12)
[ -n "$TOOLS" ] || finish unknown "reason=no Python 3.12+ in the runner's toolcache" 3
PY=$(toolcache_python "$PYVER")
[ -n "$PY" ] || finish unknown "reason=Python $PYVER is not in the runner's toolcache" 3

mkdir -p "$WORK/scaffold" "$WORK/adopter"
if ! (cd "$WORK/scaffold" && anon_git init -q && anon_git fetch -q --depth 1 --no-tags "$SCAFFOLD_URL" "refs/heads/$SCAFFOLD_REF" \
      && anon_git checkout -q FETCH_HEAD) >&2; then
  finish unknown "reason=could not fetch the scaffold scripts" 3
fi

MAC_LOCK="$WORK/scaffold/scripts/ci/mac_lock.py"
GATE_DISK="$WORK/scaffold/scripts/ci/gate_disk.py"
take_mac

if [ "$BUNDLE" = bundle ]; then
  # The PC replaces the slot line with the base64 of a one-commit bundle (the tested tree); the
  # here-document is quoted, so nothing in it is expanded. No network is touched.
  if ! "$TOOLS" -c 'import base64, sys; sys.stdout.buffer.write(base64.b64decode(sys.stdin.buffer.read()))' \
        >"$WORK/adopter.bundle" <<'PREMERGE_BUNDLE_END'
@@PREMERGE_BUNDLE_BASE64@@
PREMERGE_BUNDLE_END
  then
    finish unknown "reason=the bundle transfer failed: the Mac could not decode it" 3
  fi
  if ! (cd "$WORK/adopter" && git init -q && git fetch -q "$WORK/adopter.bundle" refs/premerge/tested \
        && git checkout -q FETCH_HEAD) >&2; then
    finish unknown "reason=the bundle transfer failed: the Mac could not unpack it" 3
  fi
elif ! (cd "$WORK/adopter" && anon_git init -q && anon_git fetch -q --depth 1 --no-tags "$ADOPTER_URL" "$SHA" \
      && anon_git checkout -q FETCH_HEAD) >&2; then
  finish unknown "reason=could not fetch the branch commit" 3
fi

# The venv key: the interpreter version and the bytes of every requirements file.
key_input=$("$PY" --version 2>&1)
for r in $REQS; do
  [ -f "$WORK/adopter/$r" ] || finish unknown "reason=requirements file $r is missing on the branch" 3
  key_input="$key_input $(shasum -a 256 "$WORK/adopter/$r" | cut -c1-64)"
done
KEY=$(printf '%s' "$key_input" | shasum -a 256 | cut -c1-16)
VENV="$CACHE_ROOT/$REPO/$KEY"
mkdir -p "$CACHE_ROOT/$REPO" "$RESULTS"
find "$CACHE_ROOT" -mindepth 2 -maxdepth 2 -type d -mtime +14 -exec rm -rf {} + 2>/dev/null || true
find "$HOME/mac-premerge-results" -mindepth 2 -maxdepth 2 -type d -mtime +14 -exec rm -rf {} + 2>/dev/null || true

if [ ! -f "$VENV/ready" ]; then
  # A venv without `ready` is a half-built one from a killed run: rebuild it.
  rm -rf "$VENV"
  disk=$("$TOOLS" "$GATE_DISK" guard --path "$CACHE_ROOT") || finish unknown "reason=no new environment: ${disk:-the disk guard did not run}" 3
  echo "$disk" >&2
  build_venv || finish unknown "reason=$REASON" 3
  touch "$VENV/ready"
  # Only now: a build that failed leaves the older environment usable.
  "$TOOLS" "$GATE_DISK" keep-only --env "$VENV" >&2 || true
fi
touch "$VENV"
if ! capped "$INSTALL_CAP" "$VENV/bin/python" -m playwright install webkit >&2; then
  finish unknown "reason=installing WebKit failed" 3
fi

if [ -n "$SAMPLES" ]; then
  for src in "$WORK/adopter/$SAMPLES"/*.sample.*; do
    [ -e "$src" ] || continue
    dest="${src/.sample./.}"
    [ -e "$dest" ] || cp "$src" "$dest"
  done
fi

# Named tests replace the suite paths of the e2e arguments; options stay.
args=""
for t in $E2E; do
  case $t in
    -*) args="$args $t" ;;
    *) if [ -n "$TESTS" ] && [ -e "$WORK/adopter/$t" ]; then :; else args="$args $t"; fi ;;
  esac
done
args="$TESTS$args --browser webkit --tracing retain-on-failure --screenshot only-on-failure --output $RESULTS/e2e"

started=$(date +%s)
leg_log="$WORK/leg.log"
(
  cd "$WORK"
  export FLEET_DATA_ROOT="$WORK/fleet-data" PYTHONUTF8=1 PYTHONUNBUFFERED=1
  capped "$BUDGET" "$TOOLS" scaffold/scripts/ci/nightly_matrix.py leg --name e2e \
    --python "$VENV/bin/python" --cwd adopter \
    --args "$args" --retry-args "--output $RESULTS/e2e/retry" \
    --junit "$RESULTS/junit.xml" --retry-junit "$RESULTS/junit-retry.xml" \
    --flaky-out "$RESULTS/e2e-flaky.txt"
) >"$leg_log" 2>&1
cat "$leg_log" >&2
spent=$(( $(date +%s) - started ))
line=$(grep '^LEG=e2e ' "$leg_log" | tail -n 1)
result=$(echo "$line" | sed -n 's/^LEG=e2e result=\([a-z-]*\).*/\1/p')
flaky=$(echo "$line" | sed -n 's/.* flaky=\([0-9]*\).*/\1/p')

case $result in
  pass) finish pass "seconds=$spent waited=$WAITED" 0 ;;
  flaky) finish pass "flaky=${flaky:-0} seconds=$spent waited=$WAITED" 0 ;;
  fail) finish fail "seconds=$spent" 1 ;;
  no-plugin) finish unknown "reason=pytest-playwright is not installed on the branch" 3 ;;
  unknown) finish unknown "reason=${line#*reason=}" 3 ;;
  *) finish unknown "reason=no result within the ${BUDGET}s budget" 3 ;;
esac
