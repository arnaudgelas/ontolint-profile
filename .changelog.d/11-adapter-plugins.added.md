- **`population --adapter NAME` profiles a live store through an adapter of another package** (#11), registered under the
  entry-point group `ontolint_profile.adapters`. `--adapter-option KEY=VALUE` and `--adapter-config FILE` are handed to it.
  The core dependencies stay the same. A failing adapter ends in `error: …` and exit code 2, and only the text of an
  `AdapterError` is shown, because drivers quote passwords in theirs.
