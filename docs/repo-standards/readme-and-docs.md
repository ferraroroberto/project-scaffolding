# README and docs: shape and the no-history rule

How a fleet repo splits what it tells a reader between `README.md` and `docs/`, and what neither may carry. The deterministic check is the [docs ratchet](../ratchets/writing/docs-ratchet.md); this page is the convention it enforces.

## Why

The README is the first file every agent and every new reader opens, so its size is a cost paid on every session. A README that has grown into a reference manual makes that cost large and buries the three things a reader came for: what the repo is, how to run it, how to verify a change.

History in a doc has a second cost: it goes stale silently. "Added in #NNN", "we changed X after the outage", a dated walk log and a changelog section all describe a past that git, the pull requests and the issues already hold, precisely and with dates. A doc that repeats them drifts from them, and teaches the next editor to append another paragraph of story instead of correcting the current statement.

The rule is the docs counterpart of the [comment ratchet](../ratchets/code/comment-ratchet.md): **a doc states what is true now and why, in the present tense. How it got that way lives in git, the pull request and the issue.**

## The README

The README is what the repo is, how to install and run it, the gate command, and a **one-line index per feature** that links to a `docs/<topic>.md`. Nothing else earns a place in it.

| Belongs in the README | Belongs in `docs/<topic>.md` |
|---|---|
| What the repo is, in a paragraph | The full description of one feature or subsystem |
| Install, configure, run | Configuration tables, every flag, every endpoint |
| The verification gate command | Design records: what is true and why it is shaped that way |
| One line per feature, linking its doc | Integration guides, playbooks, troubleshooting |
| Expiry and rotation dates (certificates, tokens, deprecations) | Limits and known false positives of a mechanism |

Budget: **40 KiB (40,960 bytes)**, measured in bytes, not lines (a README of a few hundred very long lines can be several times the size of one with a thousand short ones). A repo may set a different `readme_max_bytes` in its `[docs_ratchet]` table; the default is what the fleet expects.

### Splitting an oversized README

A split is a docs-only change that shrinks the baseline:

1. List the README's top-level sections and their sizes. Anything that is reference rather than orientation moves.
2. Move each section verbatim to `docs/<topic>.md` with a topic filename (never a date), then rewrite it in the present tense as it goes.
3. Replace it in the README with one line: the feature in a clause, then the link.
4. Delete, rather than relocate, any history narrative: dated rounds, "what changed" stories, resolved-incident write-ups. The pull request and the issue are the record.
5. Run the docs ratchet's `--update-baseline`. It lowers the README's recorded size, and drops the entry once the README is back under budget.

Do not split first and adopt later: an oversized README is baselined at today's size, and may only shrink from there.

## Start here and quick reference

Every fleet app ships two fixed documents, so a person or a coding agent can be pointed at one file with "install my app and guide me step by step", and can read one page to learn how the app works.

| File | Answers | Shape |
|---|---|---|
| `docs/start-here.md` | How do I install and run this? | Numbered steps. Each step has an exact command, a success check and a "if it fails" line. A closing **For an agent** block gives the order and marks the steps only a human can do. |
| `docs/quick-reference.md` | How does it work behind the screens? | One page: the processes and what starts them, the ports, where state lives, the restart matrix (touched X → restart Y), and links to the deeper docs. |

Rules for both:

- **Present tense, no history**, like every doc ([the rule](#why)). A step states what is true now.
- **One step, one action.** The command is copy-pasteable as written: the repo's `.venv` interpreter by path, never an activated shell, never bare `python` or `pip`. The success check is something the reader can observe (an exit code, a line of output, a URL that answers), and the fail line names the likely cause and the next move.
- **Human-only steps are named.** Sign-ins, certificate trust, secrets typed into `.env`, anything on a phone or in another account: the **For an agent** block lists them, and an agent stops there and asks rather than guessing a value.
- **The README points, it does not repeat.** Its install section is a sentence and a link to `docs/start-here.md`; the commands live in one place.
- **`start-here.md` and the install playbook do not overlap.** An app that has the [clone-and-setup installer](../shared-code/installer.md) keeps its `docs/install.md` playbook (Install, Update, Migrate, checked by the [install standard ratchet](../ratchets/machine/install-standard-ratchet.md)); `start-here.md` is the guided path to a working app and links to it for update and migration rather than restating them.
- **`quick-reference.md` links, it does not duplicate.** A fact with a deeper home (the tray lifecycle, the polling budget, the layout) is one line plus the link.
- **An in-app documents surface lists both** under a "Start here" section, ahead of the other documents.

### Adopting it in a repo

1. Copy [`templates/start-here.md`](../templates/start-here.md) to `docs/start-here.md` and [`templates/quick-reference.md`](../templates/quick-reference.md) to `docs/quick-reference.md`.
2. Replace every `<ANGLE BRACKET>` placeholder, delete the comment block and the lines that do not apply, and run each command once on a clean checkout so the success checks are observed, not assumed.
3. Cut the README's install section down to a pointer to `docs/start-here.md`.
4. If the app has an in-app documents surface, add the "Start here" section to it.
The [start here ratchet](../ratchets/writing/start-here-ratchet.md) checks that both files exist, that the README links the first and that it keeps the template's steps and closing block; a repo with nothing to install declares an exemption with its reason.

## `docs/`

`docs/` holds **durable reference** a future reader will re-open: design records, architecture overviews, integration guides, shared playbooks. Topic filenames, never dates.

What a doc does not hold:

- **Issue and pull-request references used as narrative** ("added in #NNN", "fixed by repo#NNN"). If the reader needs the reasoning, state it. If they need the provenance, `git log -- <file>` has it.
- **Dated headings** that make a section a log entry (a walk log, a "Round N" narrative, a decision stamped into its heading). Put the decision in the present tense and, if its date matters, in prose.
- **Changelog, release-notes, release-history or "what's new" sections.** Releases and merged pull requests are the changelog.
- **Plans and TODOs.** Those are issues.

What stays legal: dates in prose where they are the point (a certificate expires on a given day, a deprecation lands on one), measurement stamps ("measured on this host"), and a link to a canonical design issue when a reader genuinely needs it. A pointer a repo wants to keep without it counting goes in `allow_refs` (exact text, empty by default); anything else is paid for with a visible baseline raise in review.

## What the check can and cannot say

The ratchet counts three lexical markers (issue references, dated headings, changelog headings) and a byte size. It cannot tell a navigational reference from a narrative one, so a legitimate pointer costs one baseline entry, visible in review. It does not judge phrasing such as "previously" or "no longer"; that stays a review call. Mechanism, exit codes and adoption steps: [docs-ratchet.md](../ratchets/writing/docs-ratchet.md).
