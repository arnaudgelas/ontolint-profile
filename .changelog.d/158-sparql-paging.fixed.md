- **`--sparql` no longer cuts a read short and calls it complete (#158).** A triple held by several graphs, or a
  store that caps results below the page size, ended the read early.
  - Pages are read with `SELECT DISTINCT`, the read goes on until an empty page, and what was read is compared with
    the store's count of distinct triples. This costs more queries, and `pagination.pages_fetched` counts the empty
    page, so it is one higher than before in most runs.
  - `completeness` has a new value, `unverified`, for a read that nothing shows to be whole, for example when the
    store does not answer the count. `diff` refuses to compare it with a `complete` profile.
  - A read that now reaches all the data gives larger numbers than before.
  - A request that fails right after a page that may have been the last (short) keeps the triples read and warns, instead of raising.
  - `--sparql-max-pages` may be followed by one request for a single row, to see whether anything is left.
