"""Run the full server-side validation on a ZIP without creating an import job."""

import json
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from apps.imports.archive import ArchiveRejected, read_archive
from apps.imports.stagestore import NullSink
from apps.imports.validate import validate_archive


class Command(BaseCommand):
    help = (
        "Validate a Paperline ZIP exactly like the upload endpoint does (security checks, schemas, grading rules, "
        "presets, images) but store nothing and create no import job. Exit status 1 when there are errors."
    )

    def add_arguments(self, parser):
        parser.add_argument("path", help="Path of the .zip file.")
        parser.add_argument("--json", action="store_true", help="Print the report as JSON.")

    def handle(self, *args, **options):
        path = Path(options["path"])
        if not path.is_file():
            raise CommandError(f"{path} is not a file.")
        errors: list[dict] = []
        warnings: list[dict] = []
        summary: dict = {}
        version = ""
        try:
            with path.open("rb") as handle:
                contents = read_archive(handle, NullSink())
            result = validate_archive(contents)
            errors = [e.to_dict() for e in result.errors]
            warnings = [w.to_dict() for w in result.warnings]
            summary, version = result.summary, result.format_version
        except ArchiveRejected as exc:
            errors = [{"path": path.name, "code": exc.code, "message": exc.message}]
        report = {"valid": not errors, "format_version": version, "summary": summary, "errors": errors, "warnings": warnings}
        if options["json"]:
            self.stdout.write(json.dumps(report, indent=2))
        else:
            self.stdout.write(f"{path.name}: format {version or '?'}, {len(errors)} error(s), {len(warnings)} warning(s)")
            for label, items in (("ERROR", errors), ("WARNING", warnings)):
                for item in items:
                    where = f" [{item['question_id']}]" if item.get("question_id") else ""
                    self.stdout.write(f"  {label} {item['path']}{where}: {item['code']}: {item['message']}")
            if summary:
                self.stdout.write(f"  summary: {json.dumps(summary)}")
        if errors:
            raise SystemExit(1)
