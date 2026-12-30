- **The user name and password in a `--sparql` URL are percent-decoded before they are sent (#170).** `p%40ss` is
  now sent as `p@ss`. If you worked around this by writing a literal `%` followed by two hexadecimal digits, write
  the `%` as `%25`.
