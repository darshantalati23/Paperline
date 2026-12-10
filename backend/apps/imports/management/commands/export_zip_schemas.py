"""Write the JSON Schemas of the ZIP format to docs/schemas/<name>.schema.json."""

import json
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand

from apps.imports.schemas import json_schemas


class Command(BaseCommand):
    help = "Generate docs/schemas/*.schema.json from the pydantic models."

    def add_arguments(self, parser):
        parser.add_argument("--out", default=None, help="Output directory (default: <repo>/docs/schemas).")

    def handle(self, *args, **options):
        out = Path(options["out"]) if options["out"] else settings.BASE_DIR.parent / "docs" / "schemas"
        out.mkdir(parents=True, exist_ok=True)
        for name, schema in json_schemas().items():
            path = out / f"{name}.schema.json"
            path.write_text(json.dumps(schema, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            self.stdout.write(f"wrote {path}")
