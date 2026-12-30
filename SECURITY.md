# Security policy

## Reporting a vulnerability

Report it privately with
[*Report a vulnerability*](https://github.com/arnaudgelas/ontolint-profile/security/advisories/new). Do not open an
issue, a pull request or a discussion about it, and do not describe it in one.

If you are not sure whether something is a security problem, report it privately. It can always be moved to a public
issue later; the reverse is not possible.

Include what you can of:

- the version (`ontolint-profile --version`), Python version and operating system;
- the command or the Python calls, and the smallest input that shows the problem;
- what happens, what you expected, and what an attacker gains;
- whether anyone else knows about it, and whether you plan to publish.

Use made-up data. Do not send real personal or confidential data, or credentials. Test only systems that are yours or
that you have permission to test.

## What to expect

This is a small open-source project. These are aims, not guarantees:

| Step | Within |
|---|---|
| Acknowledgement of your report | 7 days |
| First assessment: accepted or not, and why | 14 days |
| Fix released, or a plan with a date | 90 days |

We will agree a disclosure date with you. A confirmed vulnerability is published as a GitHub security advisory when a
fixed release is available, with a CVE requested where it applies, and you are credited unless you prefer not to be.
If you have had no acknowledgement after 7 days, add a comment to your private report.

## Supported versions

Only the [latest release](https://pypi.org/project/ontolint-profile/) receives security fixes. The project is below
1.0.0: fixes are not backported, and a fix may arrive with other changes. The
[changelog](https://github.com/arnaudgelas/ontolint-profile/blob/main/CHANGELOG.md) says what to adjust.

## Using ontolint-profile safely

**Use only input you trust.** This includes the ontology, the data, the SHACL shapes, the pipeline manifest,
responses from a SPARQL endpoint and the saved profiles that `diff` and `regression` read. The third-party RDF and
SHACL libraries were not all designed for hostile input. SHACL shapes can carry queries that the validator runs:
treat a shapes file like code, and read one you did not write before using it.

If you have to use input you do not trust, run in an isolated environment, such as a container. Set memory, CPU and
elapsed time limits. Make only the inputs and the output directory available. For local runs, give the profiler
no network access and no credentials. With `--sparql`, allow connections only to the endpoint and provide only the
credentials it needs.

**Treat reports like the data they describe.** A report can contain values, IRIs and file paths taken from your input,
including in samples of findings. Check it before you share it.

**Live endpoints (`--sparql`).**

- Use `https`: credentials sent over `http` can be read on the way.
- Set `ONTOLINT_SPARQL_AUTHORIZATION` to the full value of the `Authorization` header, for example `Bearer <token>`.
  Keep credentials out of the URL, where shell history and process lists can show them.
- Use a read-only account. The profiler only needs to query.

## What counts as a vulnerability

In scope, for this package and its release pipeline:

- running code, writing files, or reading files or network addresses that the person running the profiler did not ask
  for;
- disclosing credentials, or data to anyone the person did not send it to;
- a small crafted input that uses time or memory far out of proportion to its size;
- unauthorized publication of a release or changes to its contents.

The resource use described in [#171](https://github.com/arnaudgelas/ontolint-profile/issues/171),
[#172](https://github.com/arnaudgelas/ontolint-profile/issues/172) and
[#179](https://github.com/arnaudgelas/ontolint-profile/issues/179) is already public. Report new suspected
vulnerabilities privately.

Not security vulnerabilities, so please open an ordinary
[issue](https://github.com/arnaudgelas/ontolint-profile/issues):

- wrong or missing numbers in a report;
- high time or memory use in proportion to a large input (the whole graph is held in memory);
- a crash with an error message on malformed input.

A vulnerability in a dependency belongs to that project. Tell us privately as well if it can be reached through
`ontolint-profile`, so that we can raise the minimum version or work around it.
