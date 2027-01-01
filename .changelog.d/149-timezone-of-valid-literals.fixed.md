- **`timezone_consistency` counts valid literals only** (#149). A literal that `invalid_lexical_form_count` reports, such
  as `"2020-02-30T00:00:00Z"^^xsd:dateTime` or an `xsd:dateTimeStamp` without a time zone, also counted here and could
  turn `consistent` to `false`. **Numbers move** for data with such literals: `evaluated_count`, `with_timezone`,
  `without_timezone`, `timezone_rate` and `consistent`.
