from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from navigator.services.ingestion import IngestionError, import_all


class Command(BaseCommand):
    help = "Auto-discover all floor packages under data/ and run a two-pass sync into SQLite."

    def add_arguments(self, parser):
        parser.add_argument(
            "--data-dir",
            default=None,
            help="Path direktori root data (default: settings.GRAPH_DATA_DIR / data/).",
        )
        parser.add_argument(
            "--floorplans-dir",
            default=None,
            help="Path direktori gambar denah (default: settings.FLOORPLANS_DIR / static/floorplans/).",
        )
        parser.add_argument(
            "--snap-tolerance",
            type=float,
            default=0.05,
            help="Toleransi snap vertex default dalam meter (default: 0.05).",
        )
        parser.add_argument(
            "--no-prune",
            action="store_true",
            help="Jangan hapus data lantai/node/edge lama yang tidak lagi ada di folder data/.",
        )

    def handle(self, *args, **options):
        data_dir = Path(options["data_dir"]) if options["data_dir"] else None
        floorplans_dir = Path(options["floorplans_dir"]) if options["floorplans_dir"] else None

        try:
            report = import_all(
                data_dir=data_dir,
                floorplans_dir=floorplans_dir,
                default_snap_tolerance=options["snap_tolerance"],
                prune=not options["no_prune"],
            )
        except IngestionError as exc:
            raise CommandError(str(exc)) from exc

        total_nodes = report.nodes_created + report.nodes_updated
        total_edges = report.edges_created + report.edges_updated

        self.stdout.write(
            self.style.SUCCESS(
                f"Import selesai ({report.floors_discovered} lantai ditemukan): "
                f"{report.pois_count} POI, {report.junctions_count} junction, "
                f"{total_nodes} node (created={report.nodes_created}, updated={report.nodes_updated}, deleted={report.nodes_deleted}), "
                f"{total_edges} edge (created={report.edges_created}, updated={report.edges_updated}, deleted={report.edges_deleted}, "
                f"connectors={report.connector_edges_count}), "
                f"{report.connected_components} connected component."
            )
        )

        if report.zero_length_skipped:
            self.stdout.write(f"Segmen panjang nol dilewati: {report.zero_length_skipped}")

        for warning in report.warnings:
            self.stdout.write(self.style.WARNING(f"WARNING: {warning}"))
