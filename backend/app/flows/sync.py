import argparse
import json
import logging
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from ..db import SessionLocal, run_migrations
from .ingest import sync_flows, upsert_flows
from .provider import FlowRecord, parse_flows_csv

log = logging.getLogger(__name__)


def load_records_from_file(
    file_path: Path,
    *,
    source_name: str,
    source_url: str = "",
    segment: str = "cash",
    is_sample: bool = False,
) -> list[FlowRecord]:
    if not file_path.exists():
        raise FileNotFoundError(f"Flows input file not found: {file_path}")

    raw_text = file_path.read_text(encoding="utf-8")
    if file_path.suffix.lower() == ".csv":
        return parse_flows_csv(
            raw_text,
            source_name=source_name,
            source_url=source_url,
            segment=segment,
            is_sample=is_sample,
        )

    payload = json.loads(raw_text)
    default_source_name = source_name
    default_source_url = source_url
    default_is_sample = is_sample

    if isinstance(payload, dict):
        default_source_name = str(payload.get("source_name") or default_source_name).strip()
        default_source_url = str(payload.get("source_url") or default_source_url).strip()
        if "is_sample" in payload:
            default_is_sample = bool(payload["is_sample"])
        raw_records = payload.get("records", [])
    elif isinstance(payload, list):
        raw_records = payload
    else:
        raise ValueError("JSON file must contain an object with 'records' or a list of records")

    if not isinstance(raw_records, list):
        raise ValueError("JSON 'records' field must be a list")

    records: list[FlowRecord] = []
    for idx, item in enumerate(raw_records):
        if not isinstance(item, dict):
            log.warning("Skipping non-object flow item at index %d", idx)
            continue
        merged: dict[str, Any] = {
            "source_name": default_source_name,
            "source_url": default_source_url,
            "segment": segment,
            "is_sample": default_is_sample,
            **item,
        }
        try:
            records.append(FlowRecord.model_validate(merged))
        except ValidationError as exc:
            log.warning("Skipping invalid flow item at index %d: %s", idx, exc)
    return records


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Sync FII/DII institutional flows")
    parser.add_argument(
        "--file",
        type=Path,
        default=None,
        help="Optional local .csv or .json file to import",
    )
    parser.add_argument(
        "--source-name",
        default="Manual CSV Import",
        help="Attribution label for imported rows (default: 'Manual CSV Import')",
    )
    parser.add_argument(
        "--source-url",
        default="",
        help="Optional primary source URL for imported rows",
    )
    parser.add_argument(
        "--segment",
        default="cash",
        help="Market segment (default: cash)",
    )
    parser.add_argument(
        "--sample",
        action="store_true",
        help="Mark imported rows as sample/demo data",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    run_migrations()
    with SessionLocal() as session:
        if args.file is not None:
            records = load_records_from_file(
                args.file,
                source_name=args.source_name,
                source_url=args.source_url,
                segment=args.segment,
                is_sample=args.sample,
            )
            inserted, updated = upsert_flows(session, records)
        else:
            inserted, updated = sync_flows(session)

    print(f"inserted={inserted} updated={updated}")
    return 0


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    raise SystemExit(main())
