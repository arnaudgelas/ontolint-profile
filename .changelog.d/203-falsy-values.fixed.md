- **A custom SHACL constraint component is now right about the values `0`, `false` and `""` (#203).** pyshacl ran the
  validator without a `$value` for them, and dropped a failure that a `sh:select` validator reports for such a focus
  node. The value could pass when it should fail, or be reported as a violation it is not. SHACL counts can change for
  shapes graphs with custom components.
