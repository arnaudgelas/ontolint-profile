"""Write the ``shapes`` section for every folder here, with the ontolint-profile that runs this script.

The file is named after the output schema of that release. See README.md for the command that made ``schema-3.json``.
"""

import json
import sys
from pathlib import Path

from rdflib import Graph

from ontolint_profile import SCHEMA_VERSION
from ontolint_profile.shapes import profile_shapes

target = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).parent
for folder in sorted(p for p in Path(__file__).parent.iterdir() if (p / "shapes.ttl").is_file()):
    report = profile_shapes(Graph().parse(folder / "data.ttl"), Graph().parse(folder / "shapes.ttl"))
    out = target / folder.name / f"schema-{SCHEMA_VERSION}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(report, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    out.write_text(text, encoding="utf-8", newline="\n")
