- **A `--sparql` read with blank nodes on several pages is no longer `complete` (#161).** Their labels differ
  between responses, so their structure may be split and counts such as components or untyped entities wrong. Such a
  read is `unverified`; a `--sparql-page-size` of at least the number of triples avoids it, if the store returns that
  much at once. A read with all its blank nodes in one page no longer carries the blank-node warning.
