"""Write the generated sample archive to docs/samples/paperline-sample-exam.zip."""

from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand

from apps.imports.sample import build_sample_zip


class Command(BaseCommand):
    help = "Build the sample ZIP (images are drawn with Pillow)."

    def add_arguments(self, parser):
        parser.add_argument("--out", default=None, help="Output file (default: <repo>/docs/samples/paperline-sample-exam.zip).")

    def handle(self, *args, **options):
        path = Path(options["out"]) if options["out"] else settings.BASE_DIR.parent / "docs" / "samples" / "paperline-sample-exam.zip"
        path.parent.mkdir(parents=True, exist_ok=True)
        data = build_sample_zip()
        path.write_bytes(data)
        self.stdout.write(f"wrote {path} ({len(data)} bytes)")
