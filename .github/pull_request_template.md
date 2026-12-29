<!--
How to fill in this description

Each section has a comment, then a skeleton to fill in. The comment has four parts:
- Answers: the question the section answers for the reader.
- Write: what goes under each `###` topic of the skeleton.
- Not here: what belongs in another section instead.
- Example: the expected layout, to replace, never copy.

Rules (written so a CI check can enforce them):
- Keep every `##` and `###` heading and its marker as written: no renaming, reordering or deleting.
- A `###` topic with nothing under it is unfilled, and so is an Impact list item with nothing after
  its colon or an empty cell in the Tests table.
- A section marked `required` is never left unfilled. Except for Intent, a section that does not
  apply replaces its skeleton (topics, table or list) with one line,
  `None — <reason of three or more words>` (`None -` also works), such as
  `None — spelling fix only`; `None — docs only` is too short. Tests may do so only when the PR
  weakens no check.
- Inside a filled section, an empty topic holds `none` (an Impact item holds `unchanged`).
- A section marked `optional` may be deleted with its heading and topics.
- Commit messages say why each commit exists. This page says what no single commit can: how they
  fit together, the evidence, the impact and the risk.
- Write for a reader years from now with only this page and the code: paste key evidence (CI logs
  and artifacts expire) and do not rely on chats or meetings.
- Security vulnerabilities: follow the project's disclosure process, and keep reproduction steps,
  exploit details and affected configurations off this page until a fixed version is released.
-->

## Intent <!-- required -->

<!--
Answers: why does this PR exist, and how will we know it worked?
Write:
  - Problem: what is wrong or missing on the default branch, as a user or maintainer observes it:
    a symptom, not a cause, and not a metric ("a broken date parser would go unnoticed", not
    "coverage is 72%").
  - Outcome: what is true once this merges, stated so that Validation can show it.
Not here: how it is solved (Design), what changed (Changes).
Example:
  ### Problem
  Exporting a file over 2 GB fails with "out of memory" and writes nothing.

  ### Outcome
  Files of any size export, using less than 500 MB of memory.
-->

### Problem

### Outcome

## Decisions and open questions <!-- required -->

<!--
Answers: what was decided, what must the reviewer decide, and what is left open?
Write: a list under each topic.
  - Decisions: each choice a later reader could question, from the approach to a name or a
    default, including deviations from the ticket or plan and, where two sources disagreed (docs
    and code, a spec and an implementation), which one was taken as the truth. Each with the
    alternative rejected and why.
  - For the reviewer: questions to answer before merging, with the options and a recommendation;
    then the parts of the diff to read most closely, and why.
  - Open: questions that do not block merging, each with a tracking link.
Not here: the approach and invariants (Design), weaknesses of the result (Risk and limitations),
  work left out (Scope).
Example:
  ### Decisions
  - Stream records rather than use a temporary file, because the target may be read-only.

  ### For the reviewer
  - Keep the old flag past the one minor release the deprecation rule requires
    (https://github.com/arnaudgelas/ontolint/blob/main/docs/report-compatibility.md#the-python-api-and-the-command-line-options-issue-498)?
    Recommended: no, nothing in the repository uses it.
  - Read closely: the retry loop in `sync.py`, the only code touching shared state.

  ### Open
  - Should the import command share this writer? (#215)
-->

### Decisions

### For the reviewer

### Open

## Context <!-- required -->

<!--
Answers: where does this work come from, and what must the reader know that the diff does not show?
Write:
  - Ticket: `Closes #<issue>` only if this PR resolves it fully, otherwise `Refs #<issue>` and what
    is left; a full URL for other trackers; or why there is none.
  - Origin: an issue, review, incident or plan, and related PRs and commits.
  - Constraints: deadlines, compatibility promises, limits of a dependency, decisions made
    elsewhere.
  - Reproduction (bugs; `none` otherwise): steps that reproduce it on the default branch, how it was
    found, and since when it exists (version or commit, if known). If it could not be reproduced,
    say so and what the fix is based on. If nobody filed it and a release is affected, consider
    filing an issue: users search issues, not PRs.
Not here: the problem statement (Intent), the approach (Design).
Example:
  ### Ticket
  Closes #212.

  ### Origin
  Follows #198, which streamed reads but kept the in-memory writer.

  ### Constraints
  An external spec fixes the file layout.

  ### Reproduction
  Run `export big.dat` on a 2.1 GB file. Reported by a user; present since 1.4.0.
-->

### Ticket

### Origin

### Constraints

### Reproduction

## Scope <!-- required -->

<!--
Answers: where are the edges of this PR?
Write: a list under each topic.
  - In scope: what this PR delivers.
  - Out of scope: what a reader might expect here but is left out, each with the reason and a
    tracking link, so nothing is silently dropped.
  - Acceptance criteria (tickets; `none` otherwise): each criterion, with how it is met (a test ID,
    Validation evidence) or why it is not.
Not here: how it is built (Design, Changes).
Example:
  ### In scope
  - A streaming writer for the export command.

  ### Out of scope
  - The import command has the same problem; it needs a reader change first (#215).

  ### Acceptance criteria
  - Exports a 5 GB file: met, T1 and Validation.
-->

### In scope

### Out of scope

### Acceptance criteria

## Design <!-- required -->

<!--
Answers: how does the solution work, and what must stay true?
Write:
  - Root cause (fixes; `none` otherwise): what was wrong; how the change removes it, or that it only
    treats the symptom; other places with the same cause, fixed here or listed in Scope; and what
    stops it coming back (a test, a generated document, a CI check), or that nothing does.
  - Approach: the idea of the solution, above the level of the code.
  - Invariants: properties later changes must not break.
Not here: the choices and alternatives (Decisions and open questions), per-commit detail (Changes).
Example:
  ### Root cause
  The writer kept every record in memory until the end. T1 now guards against it.

  ### Approach
  Write records as they are produced instead of collecting them first.

  ### Invariants
  - The output is byte-identical to the old writer's.
-->

### Root cause

### Approach

### Invariants

## Changes <!-- required -->

<!--
Answers: how should the reviewer walk through the diff?
Write: a numbered list giving the order to read the commits in, grouped by purpose. Mark commits
  meant to change no behaviour. For mechanical edits (renames, moves, formatting, codemods), give
  the tool or command so the reviewer can rerun it. If commits are not squashed, name any that does
  not build and pass on its own.
Not here: a retelling of each commit (commit messages), the reasoning (Design).
Example:
  1. Two commits move the writer behind an interface (no behaviour change).
  2. One commit switches the export command to a streaming writer.
  3. One commit adds the tests; read it together with 2.
-->

1.

## Tests <!-- required -->

<!--
Answers: which tests were added or changed, and what does each prove?
Write:
  - The table: one row per test or group, covering normal, negative (invalid input, failures) and
    edge cases (empty, limits). "Evidence it can fail" shows the test would catch a regression:
    - New behaviour or a fix: it fails on the default branch, or with the fix reverted.
    - New tests for existing code: it fails when that code is broken on purpose (a mutant).
    - Refactoring: existing tests pass unchanged before and after and exercise the touched code;
      explain any existing test this PR edits.
    - Intermittent failure: repeated runs, such as "50 runs: 7 failures before, 0 after".
    - New CI check: it fails on a deliberately broken commit.
    With mutation testing, list the surviving or pardoned mutants in the touched code below the
    table, each with the reason.
  - Weakened checks: every test or check removed, skipped, expected to fail, retried, given a longer
    timeout or a lower threshold, or silenced (ignore rule, pardoned mutant, pinned dependency),
    each with the reason and a tracking link; or `none`.
Not here: results of the whole suite (Verification), evidence on real input (Validation).
Example:
  | ID | Scenario            | Proves                 | Evidence it can fail               |
  |----|---------------------|------------------------|------------------------------------|
  | T1 | 3 GB generated file | completes under 500 MB | on main: failed with out of memory |

  ### Weakened checks
  none
-->

| ID | Scenario | Proves | Evidence it can fail |
|----|----------|--------|----------------------|
| T1 |          |        |                      |

### Weakened checks

## Verification <!-- required -->

<!--
Answers: did we build it right?
Write:
  - Verified at: the commit SHA.
  - Checks run: each check beyond what CI shows (local commands, other platforms, manual steps),
    with its outcome and the output lines that matter. By kind of change:
    - Docs or visuals: where the rendered result was checked, and that links and anchors resolve.
    - CI or release pipeline: links to the runs, and which triggers ran (pull request, push, tag,
      schedule, manual, fork) and which did not; jobs that run only on the default branch or a tag
      are unproven here.
    - Coverage: coverage before and after for the touched modules.
  - Skipped or failed: each check not run or not passing, with the reason; or `none`.
Not here: the tests themselves (Tests), usefulness in practice (Validation).
Example:
  ### Verified at
  a1b2c3d

  ### Checks run
  - CI green; the test suite also passes locally on macOS and Windows.

  ### Skipped or failed
  - The ARM build: no runner available (#220).
-->

### Verified at

### Checks run

### Skipped or failed

## Validation <!-- required -->

<!--
Answers: did we build the right thing, so that the Outcome in Intent holds in real conditions?
Write:
  - Input: the real input or user (production-like data, the reporter, the requester), and how it
    was chosen, so its representativeness can be judged.
  - Result: before and after, or what a user now sees. By kind of change:
    - Visuals: before and after screenshots wherever the change appears, in light and dark themes
      and at each size shown.
    - Filed bug: the reporter's own reproduction, run on this branch.
    - Ticket with a requester: their acceptance, with a link.
Not here: test results (Tests, Verification).
Example:
  ### Input
  The three largest customer files (2.4, 5.1 and 9.8 GB), the worst known cases.

  ### Result
  All failed before; all export now, with a peak of 340 MB.
-->

### Input

### Result

## Impact <!-- required -->

<!--
Answers: who or what is affected, and how do we ship and undo this safely?
Write:
  - The list: for each surface, before -> after if this PR changes it, otherwise `unchanged`.
    Replace the list with the surfaces your users depend on. A fix changes behaviour too: someone
    may rely on the old one, so list it and give it a release note.
  - Release note: what users need to know when upgrading, or `none`. If not `none`, add it as a file
    in `.changelog.d/` (see its README); do not edit `CHANGELOG.md`.
  - Rollout: flags, ordering or migrations needed, or `none`.
  - Rollback: how to undo it, and what a revert cannot undo (published packages, pushed tags,
    written data, rotated secrets, messages sent).
Not here: doubt about whether this list is complete (Risk and limitations).
Example:
  - Performance and resource use: memory grew with file size -> under 500 MB.

  ### Rollback
  Revert; output files are identical, so nothing to migrate.
-->

- Public API, CLI or UI behaviour:
- Configuration, flags and defaults:
- Data formats, schemas and stored data:
- Outputs other tools parse (reports, logs, exit codes, events):
- Dependencies and supported runtimes or platforms:
- Security, permissions and secrets:
- Build, CI and release pipeline (required check names, triggers, duration, cost, workflow
  permissions, pinning of third-party actions):
- Performance and resource use:
- Accessibility (alternative text, contrast, keyboard use, legibility at small sizes):
- Licences and attribution of third-party code, icons, images or fonts:
- Documentation:

### Release note

### Rollout

### Rollback

## Risk and limitations <!-- required -->

<!--
Answers: what could still be wrong, and what must the reader not assume?
Write: a list under each topic, or `none`.
  - Not proven: what Tests, Verification and Validation leave unshown.
  - Risks: each with likelihood, consequence and mitigation.
  - Limitations: limits that users or maintainers will hit.
Not here: follow-up work (Scope), certain effects (Impact), the root cause (Design).
Example:
  ### Not proven
  - Network file systems: all runs used local disks.

  ### Risks
  - A slow consumer now stalls the export instead of failing; unlikely; no timeout yet (#221).

  ### Limitations
  none
-->

### Not proven

### Risks

### Limitations

## Self-review <!-- optional -->

<!--
Answers: what did reviews before this request find, and what became of each finding?
Write:
  - Reviews: each review run, with the tool and its settings, or the person.
  - Findings: each with its verdict (fixed, rejected with the reason, deferred with a link), the
    fix, and the test or check that fails without it.
Not here: comments made on this PR (review threads).
Example:
  ### Reviews
  - Automated review, high effort.

  ### Findings
  - "File handle leaks on error": fixed in d4e5f6a; T3 fails without it.
-->

### Reviews

### Findings
