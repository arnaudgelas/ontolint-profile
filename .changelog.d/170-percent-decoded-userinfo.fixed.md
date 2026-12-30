- **The user name and password in a `--sparql` URL are percent-decoded before they are sent (#170).** `p%40ss` is
  now sent as `p@ss`. **This can break a setup that works today:** a password that holds a literal `%` followed by
  two hexadecimal digits, or one the store was given in its encoded form, is now sent differently. Write each literal
  `%` as `%25`.
