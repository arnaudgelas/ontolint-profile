# Instructions for coding agents

`ontolint-profile` describes how RDF data populates an ontology. It reports observations, and what could not be
checked. It does not judge quality and gives no score.

Read [`CONTRIBUTING.md`](CONTRIBUTING.md) before you change anything. It has the setup, every check that CI runs, and
the rules for tests, output keys, the schema version, the changelog, commits and pull requests. This file adds only
what an agent tends to get wrong here.

No particular agent, plugin, MCP server or memory tool is needed. `uv` and `git` are enough. If your own setup asks
for other tools, that is between you and the person you work for: do not add their files or settings to the repository.

## Rules that a passing test suite does not prove

- **Unknown is a result.** What was not checked must never read as valid, as invalid or as zero. Use `null` or a
  status that gives no verdict, and say why. This is the most common serious defect in this project. The
  [measurement principles](docs/population-metrics.md#measurement-principles) list the conversions that are forbidden.
- **The same input gives the same report.** Sets, blank node labels and the order of a graph change from run to run.
  Sort what you emit, and label blank nodes with `BlankLabels` in `src/ontolint_profile/_blank_labels.py`.
- **A document must not reach the network or other files.** Anything that parses input or runs its queries does so
  inside `no_external_access` in `src/ontolint_profile/_isolation.py`.
- **rdflib and pyshacl keep state for the whole process.** Code that changes it, or depends on it, holds
  `PROCESS_STATE_LOCK` in `src/ontolint_profile/xsd.py`.
- **Do not trust memory about RDF, SHACL, XSD, rdflib or pyshacl.** Read the specification and the installed source,
  and run a small example. The two libraries differ from the specifications in places; comments in the code say where.
- **Reports hold text from the data.** Use made-up data in tests, issues and pull requests, never somebody's real
  data or credentials.

## Working on a change

Work in the order below. Each step fills a section of the
[pull request template](.github/pull_request_template.md), named in italics. Write it down when you do the step, not
at the end: the template is the plan first and the description later. When a step shows that an earlier one was wrong,
go back and correct it. A small change goes through the same steps, with a line for each.

**A bug**

1. Write a test that fails, and check that it fails for the reason you expect. *Reproduction*
2. Find the root cause, not only the place where it shows. Look for other places with the same cause. *Root cause*
3. Say what is wrong for the user, and what will be true after the fix. *Intent*
4. Decide what belongs to the fix and what does not. *Scope*
5. Update the tests to match the intent and the scope. *Tests*
6. Design the fix, and note the alternatives you rejected. *Design*, *Decisions*
7. Update the tests again if the design has cases of its own. *Tests*
8. Plan the edits: code, tests, documentation, changelog. *Changes*
9. Implement the plan.
10. Verify that it is built right. *Verification*
    - Run every check in [`CONTRIBUTING.md`](CONTRIBUTING.md#check-your-change). `ruff format --check`, `ruff check`,
      `pyright`, both `mypy` runs and the whole test suite end without an error. Fix the cause of a finding; an ignore
      comment is the last resort, and names its rule and its reason.
    - Mutate the code you changed, and see the new tests fail. For one module and its tests:
      `uv run --locked pytest tests/test_stats.py --gremlins --gremlin-targets=src/ontolint_profile/stats.py`. It
      changes comparisons, arithmetic, boolean logic and return values only, so also break by hand what it does not
      reach: leave out a line, a sort, a limit or a special case. For each mutant that survives, add a test or say why
      it does not matter.
11. Validate that it solves the problem: run the case of the user, on realistic input if you can. *Validation*
12. Think about what could go wrong, soon and later, and what you did not prove. *Impact*, *Risk and limitations*

**A feature**

1. Say what somebody cannot do today, and what they will be able to do. *Intent*
2. Decide what belongs to it and what does not. *Scope*
3. Write down the test cases, with missing, unknown and empty data among them. *Tests*
4. Design it, and note the alternatives you rejected. *Design*, *Decisions*
5. Then continue with steps 7 to 12 above. See each new test fail before you implement what it tests.

If the intent or the scope is not clear, ask before you design.

While you work:

- Run one test file at a time: `uv run --locked pytest tests/test_diff.py`.
- When a test fails, do not loosen it, skip it or add an ignore comment to get past it. If the test is wrong, say so
  and say why.
- A new output key needs a row in [`docs/metric-catalog.md`](docs/metric-catalog.md). Write what the number means and
  who would decide something by it. If nobody would, ask whether the key is needed.
- Keep to the scope. Report other problems you find, and do not fix them in the same change.

## Limits

- Do not push, open or edit issues and pull requests, or comment, unless the person you work for asked for it.
- Never push to `main`, merge, tag or publish a release. Maintainers do that.
- If you find what may be a security problem, stop and tell that person. Do not write about it in an issue, a commit
  message or a pull request: [`SECURITY.md`](SECURITY.md) says how to report it privately.
- Say what you ran, what you did not run, and what you are not sure of. The person who opens the pull request answers
  for every line of it.
