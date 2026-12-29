# Pending changelog entries

Do not edit `CHANGELOG.md` in a pull request. Add one file here instead. Two pull requests then add two
different files, and there is nothing to conflict on. A change users cannot notice needs no file.
The `Changelog entry` check fails on a pull request that changes `src/`, the schema version or what installing the
package requires, and adds no file here. Editing a pending file does not count, since it may be about another
change. If users cannot notice yours, or a pending entry already covers it, add the `no-changelog` label. Only
someone with triage or write access to the repository can add it (ask a maintainer otherwise), and the pull request
timeline records who did.

The check does not block merging. One new file satisfies it for the whole pull request, and it cannot tell whether
that file describes your change: that is for the review. A change outside what it looks at can still need an entry,
for example one to `MANIFEST.in` or to the package's name or license files.

## Name

`<name>.<category>.md`, in lower case, for example `93-declared-datatype-drift.added.md`.

- `<name>`: letters, digits and hyphens. Start with the issue number, when there is one, and add a few words.
  Do not use the pull request number: you do not know it before you open the pull request, and a guess can
  collide with another guess.
- `<category>`: `added`, `changed`, `deprecated`, `removed`, `fixed`, `security` or `documentation`.

A change that needs two categories gets two files.

## Content

The markdown list item (or items, each starting with `- `) exactly as it should appear in the changelog. Indent continuation lines and
sub-items by at least two spaces. Do not use headings. Start a breaking change with `**Breaking ...**` and say how to migrate.

```markdown
- **Short summary** (#93): what a user sees, and what to do about it.
  - A detail.
```

A test checks the names and the content, so a mistake fails the pull request instead of losing the entry.

## Release

`scripts/bump_version.py` assembles these files into the new section of `CHANGELOG.md` and deletes them.
`uv run python scripts/bump_version.py patch --dry-run` shows the section without writing anything. It includes a
new file that is not committed yet, but stops if a tracked file has uncommitted changes. See `docs/releasing.md`.
