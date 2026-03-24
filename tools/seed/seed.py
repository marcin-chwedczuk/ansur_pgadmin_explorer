#!/usr/bin/env python3
from __future__ import annotations

import argparse
import csv
import gzip
import re
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

import psycopg
from psycopg import sql
import yaml

NA_VALUES = {"", "na", "n/a", "null", "none", "nan"}


@dataclass
class ColumnDef:
    name: str
    sql_type: str


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Seed anthropometric datasets into Postgres")
    parser.add_argument("--db-url", required=True, help="PostgreSQL connection URL")
    parser.add_argument("--config", required=True, help="Path to dataset YAML config")
    parser.add_argument("--data-dir", required=True, help="Directory containing dataset CSV(.gz) files")
    parser.add_argument(
        "--drop-existing",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Drop tables before recreate (default: true)",
    )
    parser.add_argument(
        "--only",
        nargs="*",
        default=None,
        help="Optional dataset keys to process",
    )
    return parser.parse_args()


def normalize_source_name(name: str) -> str:
    return name.strip().strip('"').strip().lower()


def sanitize_identifier(name: str) -> str:
    value = normalize_source_name(name).lower()
    value = re.sub(r"[^a-z0-9]+", "_", value)
    value = re.sub(r"_+", "_", value).strip("_")
    if not value:
        value = "col"
    if value[0].isdigit():
        value = f"c_{value}"
    return value


def open_csv(path: Path):
    if path.suffix == ".gz":
        return gzip.open(path, "rt", newline="", encoding="utf-8")
    return path.open("r", newline="", encoding="utf-8")


def parse_number(value: str) -> float | None:
    if value is None:
        return None
    cleaned = str(value).strip().strip('"')
    if cleaned.lower() in NA_VALUES:
        return None
    try:
        return float(cleaned)
    except ValueError:
        return None


def convert_units(value: float | None, unit: str) -> tuple[float | None, float | None]:
    if value is None:
        return None, None
    u = unit.lower()
    if u == "mm":
        cm = value / 10.0
        inch = cm / 2.54
    elif u == "cm":
        cm = value
        inch = value / 2.54
    elif u in {"in", "inch", "inches"}:
        inch = value
        cm = value * 2.54
    else:
        raise ValueError(f"Unsupported unit: {unit}")
    return round(cm, 6), round(inch, 6)


def infer_column_types(
    source_path: Path,
    headers: list[str],
    measurement_headers: set[str],
) -> dict[str, str]:
    state: dict[str, str] = {
        h: "int" for h in headers if normalize_source_name(h) not in measurement_headers
    }

    with open_csv(source_path) as handle:
        reader = csv.DictReader(handle)
        for row in reader:
            for original in headers:
                key = normalize_source_name(original)
                if key in measurement_headers:
                    continue
                raw = row.get(original, "")
                if raw is None:
                    continue
                value = str(raw).strip().strip('"')
                if value.lower() in NA_VALUES:
                    continue

                current = state[original]
                if current == "text":
                    continue

                if re.fullmatch(r"-?\d+", value):
                    continue
                if re.fullmatch(r"-?\d+\.\d+", value):
                    state[original] = "float"
                    continue
                state[original] = "text"

    result: dict[str, str] = {}
    for original, inferred in state.items():
        if inferred == "int":
            result[original] = "BIGINT"
        elif inferred == "float":
            result[original] = "DOUBLE PRECISION"
        else:
            result[original] = "TEXT"
    return result


def build_columns(
    headers: list[str],
    type_map: dict[str, str],
    measurement_headers: set[str],
    rename_map: dict[str, str],
) -> tuple[list[ColumnDef], dict[str, str]]:
    used_names: set[str] = set()
    mapped: dict[str, str] = {}
    columns: list[ColumnDef] = []

    for original in headers:
        normalized = normalize_source_name(original)
        renamed = rename_map.get(normalized, normalized)
        base_name = sanitize_identifier(renamed)
        name = base_name
        i = 2
        while name in used_names:
            name = f"{base_name}_{i}"
            i += 1
        used_names.add(name)
        mapped[normalized] = name

        if normalized in measurement_headers:
            columns.append(ColumnDef(name, "DOUBLE PRECISION"))
            columns.append(ColumnDef(f"{name}_cm", "DOUBLE PRECISION"))
            columns.append(ColumnDef(f"{name}_in", "DOUBLE PRECISION"))
        else:
            columns.append(ColumnDef(name, type_map[original]))

    columns.append(ColumnDef("source_dataset", "TEXT"))
    return columns, mapped


def to_sql_identifier(name: str) -> sql.Identifier:
    return sql.Identifier(name)


def create_table(
    conn: psycopg.Connection,
    table_name: str,
    columns: list[ColumnDef],
    drop_existing: bool,
) -> None:
    with conn.cursor() as cur:
        if drop_existing:
            cur.execute(
                sql.SQL("DROP TABLE IF EXISTS {} CASCADE").format(to_sql_identifier(table_name))
            )

        col_sql = []
        for col in columns:
            col_sql.append(
                sql.SQL("{} {}").format(to_sql_identifier(col.name), sql.SQL(col.sql_type))
            )
        col_sql.append(sql.SQL("loaded_at TIMESTAMPTZ NOT NULL DEFAULT NOW()"))

        cur.execute(
            sql.SQL("CREATE TABLE {} ({})").format(
                to_sql_identifier(table_name),
                sql.SQL(", ").join(col_sql),
            )
        )
    conn.commit()


def clean_raw_value(raw: str | None) -> str | None:
    if raw is None:
        return None
    value = str(raw).strip().strip('"')
    if value.lower() in NA_VALUES:
        return None
    return value


def insert_rows(
    conn: psycopg.Connection,
    source_path: Path,
    headers: list[str],
    table_name: str,
    mapped_names: dict[str, str],
    measurement_headers: set[str],
    measurement_unit: str,
    source_dataset: str,
    batch_size: int = 2000,
) -> tuple[int, Counter]:
    insert_columns: list[str] = []
    for original in headers:
        normalized = normalize_source_name(original)
        mapped = mapped_names[normalized]
        if normalized in measurement_headers:
            insert_columns.extend([mapped, f"{mapped}_cm", f"{mapped}_in"])
        else:
            insert_columns.append(mapped)
    insert_columns.append("source_dataset")

    placeholders = sql.SQL(", ").join([sql.Placeholder() for _ in insert_columns])
    query = sql.SQL("INSERT INTO {} ({}) VALUES ({})").format(
        to_sql_identifier(table_name),
        sql.SQL(", ").join(to_sql_identifier(c) for c in insert_columns),
        placeholders,
    )

    batch: list[list[object]] = []
    rows_loaded = 0
    stats: Counter = Counter()

    with conn.cursor() as cur, open_csv(source_path) as handle:
        reader = csv.DictReader(handle)
        for row in reader:
            out: list[object] = []
            for original in headers:
                normalized = normalize_source_name(original)
                raw = row.get(original)
                if normalized in measurement_headers:
                    num = parse_number(raw)
                    cm, inch = convert_units(num, measurement_unit)
                    if num is None and clean_raw_value(raw) is not None:
                        stats[f"non_numeric_measurement:{normalized}"] += 1
                    out.extend([num, cm, inch])
                else:
                    value = clean_raw_value(raw)
                    out.append(value)
            out.append(source_dataset)
            batch.append(out)

            if len(batch) >= batch_size:
                cur.executemany(query, batch)
                rows_loaded += len(batch)
                batch.clear()

        if batch:
            cur.executemany(query, batch)
            rows_loaded += len(batch)

    conn.commit()
    return rows_loaded, stats


def load_config(path: Path) -> dict:
    with path.open("r", encoding="utf-8") as handle:
        return yaml.safe_load(handle)


def load_rename_map(dataset: dict, config_dir: Path) -> dict[str, str]:
    combined: dict[str, str] = {}

    renames_file = dataset.get("column_renames_file")
    if renames_file:
        renames_path = (config_dir / renames_file).resolve()
        with renames_path.open("r", encoding="utf-8") as handle:
            content = yaml.safe_load(handle) or {}
        file_map = content.get("column_renames", content)
        if not isinstance(file_map, dict):
            raise ValueError(f"Invalid rename map in file: {renames_path}")
        combined.update({normalize_source_name(k): v for k, v in file_map.items()})

    inline_map = dataset.get("column_renames") or {}
    combined.update({normalize_source_name(k): v for k, v in inline_map.items()})
    return combined


def process_dataset(
    conn: psycopg.Connection,
    dataset: dict,
    data_dir: Path,
    config_dir: Path,
    drop_existing: bool,
) -> tuple[str, int, Counter]:
    source_file = dataset["source_file"]
    source_path = data_dir / source_file
    if not source_path.exists():
        raise FileNotFoundError(f"Missing source file: {source_path}")

    measurement_headers = {normalize_source_name(c) for c in dataset.get("measurement_columns", [])}
    rename_map = load_rename_map(dataset, config_dir)
    if dataset.get("column_renames_file"):
        print(
            f"[seed] rename_map_file={dataset['column_renames_file']} mapped_columns={len(rename_map)}"
        )
    measurement_unit = dataset.get("measurement_unit", "mm")

    with open_csv(source_path) as handle:
        reader = csv.DictReader(handle)
        if not reader.fieldnames:
            raise RuntimeError(f"No headers found in {source_path}")
        headers = [h for h in reader.fieldnames]

    type_map = infer_column_types(source_path, headers, measurement_headers)
    columns, mapped_names = build_columns(headers, type_map, measurement_headers, rename_map)

    table_name = dataset["table_name"]
    create_table(conn, table_name, columns, drop_existing)
    rows, stats = insert_rows(
        conn=conn,
        source_path=source_path,
        headers=headers,
        table_name=table_name,
        mapped_names=mapped_names,
        measurement_headers=measurement_headers,
        measurement_unit=measurement_unit,
        source_dataset=dataset.get("source_dataset", dataset["key"]),
    )
    return table_name, rows, stats


def main() -> int:
    args = parse_args()
    config_path = Path(args.config)
    config = load_config(config_path)
    config_dir = config_path.parent
    datasets = config.get("datasets", [])

    if args.only:
        wanted = set(args.only)
        datasets = [d for d in datasets if d.get("key") in wanted]

    if not datasets:
        print("No datasets selected", file=sys.stderr)
        return 1

    data_dir = Path(args.data_dir)

    with psycopg.connect(args.db_url) as conn:
        for dataset in datasets:
            key = dataset.get("key", "<unknown>")
            print(f"[seed] dataset={key} table={dataset['table_name']} file={dataset['source_file']}")
            table_name, rows, stats = process_dataset(
                conn=conn,
                dataset=dataset,
                data_dir=data_dir,
                config_dir=config_dir,
                drop_existing=args.drop_existing,
            )
            print(f"[seed] loaded table={table_name} rows={rows}")
            if stats:
                for name, count in sorted(stats.items()):
                    print(f"[seed] warning {name}={count}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
