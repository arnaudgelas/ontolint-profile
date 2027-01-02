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

- For a bug, first write the test and watch it fail for the reason you expect. Then look for the cause, and for other
  places that have it.
- After the fix, break the new code on purpose and check that a test fails. A test that cannot fail is not evidence.
- While you work, run one file: `uv run --locked pytest tests/test_diff.py`. Before you say that you are done, run
  every check in [`CONTRIBUTING.md`](CONTRIBUTING.md#check-your-change).
- When a test fails, do not loosen it, skip it or add an ignore comment to get past it. If the test is wrong, say so
  and say why.
- A new output key needs a row in [`docs/metric-catalog.md`](docs/metric-catalog.md). Write what the number means and
  who would decide something by it. If nobody would, ask whether the key is needed.
- Keep to the request. Report other problems you find, and do not fix them in the same change.

## Limits

- Do not push, open or edit issues and pull requests, or comment, unless the person you work for asked for it.
- Never push to `main`, merge, tag or publish a release. Maintainers do that.
- If you find what may be a security problem, stop and tell that person. Do not write about it in an issue, a commit
  message or a pull request: [`SECURITY.md`](SECURITY.md) says how to report it privately.
- Say what you ran, what you did not run, and what you are not sure of. The person who opens the pull request answers
  for every line of it.
