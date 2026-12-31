- **Error messages no longer repeat endpoint secrets.** With `--sparql` or `SparqlAdapter`, a password holding an
  unencoded `/`, `?` or `#`, a header value ending in a newline, a query string with a space, a refused redirect, a
  response that is not RDF and echoes the request, and a mistyped option could put a password, token or API key, or part of one, on
  stderr, in an exception or in `context.snapshot.warnings`; a password starting with digits could also be written to
  the report as part of `context.snapshot.endpoint`. Check saved reports and logs of such runs, and change any secret
  found in them.
  - **Breaking for some URLs:** a literal `@` after the host name is now refused when the URL also has a port or
    credentials before it, or no path, unless the host is `localhost` or an IP address. For example
    `http://host:8080/a@b` and `http://host:8080/sparql?email=a@b.com` are refused: write `a%40b` and
    `?email=a%40b.com`.
  - While a response is parsed, rdflib no longer logs or warns about its terms, which quoted the response. This also
    silences those messages for data that is only malformed.
  - A redirect error still shows the path of the target.
  - When a proxy refuses an `https` connection, only its status code is shown: its text can echo the proxy password.
  - `AdapterError` raised for a failed page no longer carries the underlying exception as `__cause__` or
    `__context__`, which quoted the request. Its message names the exception type, and the HTTP status.
  - Errors about an unreadable response give its content type and, for Turtle, the line, not the parser's excerpt.
  - Surrounding spaces, tabs and newlines of header values, `ONTOLINT_SPARQL_AUTHORIZATION` included, are trimmed.
