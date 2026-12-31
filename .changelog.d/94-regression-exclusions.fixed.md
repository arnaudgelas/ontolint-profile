- **`regression` no longer takes an excluded property for one that is gone** (#94). A profile made with
  `--exclude-predicate` or `--exclude-namespace` says nothing about the properties it left out. They were listed in
  `terms_became_unused`, or in `gaps` and `terms_reappeared`, as if the data had lost them. Those lists now use only the
  profiles that looked for the property, and `term_history` names the others in the new key `excluded_in`.
