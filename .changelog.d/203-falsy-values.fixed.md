- **A custom SHACL constraint component is now right about the values `0`, `false` and `""` (#203).** pyshacl ran the
  validator without a `$value` for them, so such a value could be reported as a violation it is not, or pass when it
  should fail. SHACL counts can change for shapes graphs with custom components whose query reads `$value`.
