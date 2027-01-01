- **The documentation says where rdflib changes the text of a literal before it is profiled** (#163, #176, #237), also in
  a file read with exact lexical forms: unquoted numbers such as `07` and `+7` in Turtle, line breaks written as CRLF,
  and no-break spaces around an `xsd:token`. It also says how to write such data so that the text is kept.
