"""Validate icon assets and export them to SQLite and SQL dumps."""

from __future__ import annotations

import argparse
import re
import sqlite3
import sys
import xml.etree.ElementTree as ET
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Iterable

from PIL import Image, UnidentifiedImageError

MAX_IMAGE_BYTES = 64 * 1024
EXPECTED_CANVAS = (160, 160)
UINT8_MAX = 2**8 - 1
UINT32_MAX = 2**32 - 1
IMAGE_TYPES = ("svg", "png")
DIALECTS = ("sqlite", "mysql", "postgres", "mssql")
NUMBER_PATTERN = r"(?:\d+(?:[.,]\d*)?|[.,]\d+)"
ASSET_NAME = re.compile(
    rf"(?P<id>\d+)_(?P<name>.+)_(?P<size>\d+)_X(?P<x>{NUMBER_PATTERN})_Y(?P<y>{NUMBER_PATTERN})"
)
CATEGORY_NAME = re.compile(r"(?P<id>\d+)_(?P<name>.+)")


@dataclass(frozen=True)
class IconAsset:
    icon_id: int
    category_id: int
    category_name: str
    name: str
    size: int
    anchor_x: float
    anchor_y: float
    image: bytes
    image_type: str
    source: Path


@dataclass(frozen=True)
class ValidationIssue:
    source: Path
    message: str

    def __str__(self) -> str:
        return f"{self.source}: {self.message}"


class ValidationError(Exception):
    """Raised when input assets cannot safely be exported."""

    def __init__(self, issues: Iterable[ValidationIssue | str]):
        self.issues = [str(issue) for issue in issues]
        super().__init__("\n".join(self.issues))


def parse_anchor(value: str) -> float:
    """Parse a filename decimal using either comma or dot separators."""
    return float(value.replace(",", "."))


def _svg_dimension(value: str) -> float:
    match = re.fullmatch(r"\s*(\d+(?:\.\d*)?|\.\d+)(?:px)?\s*", value)
    if not match:
        raise ValueError(f"unsupported SVG dimension {value!r}")
    return float(match.group(1))


def _validate_svg(data: bytes) -> tuple[float, float]:
    try:
        root = ET.fromstring(data)
    except ET.ParseError as error:
        raise ValueError(f"invalid SVG XML: {error}") from error
    if root.tag.rsplit("}", 1)[-1] != "svg":
        raise ValueError("document root is not <svg>")

    view_box = root.get("viewBox")
    view_dimensions: tuple[float, float] | None = None
    if view_box:
        values = [value for value in re.split(r"[\s,]+", view_box.strip()) if value]
        if len(values) != 4:
            raise ValueError("SVG viewBox must contain four numbers")
        try:
            view_dimensions = (float(values[2]), float(values[3]))
        except ValueError as error:
            raise ValueError("SVG viewBox width and height must be numbers") from error

    dimensions: list[float] = []
    for key, index in (("width", 0), ("height", 1)):
        value = root.get(key)
        if value is not None:
            dimensions.append(_svg_dimension(value))
        elif view_dimensions is not None:
            dimensions.append(view_dimensions[index])
        else:
            raise ValueError(f"SVG needs {key!r} or a viewBox dimension")
    return dimensions[0], dimensions[1]


def _read_image(path: Path, image_type: str) -> tuple[bytes, tuple[float, float]]:
    file_size = path.stat().st_size
    if file_size > MAX_IMAGE_BYTES:
        raise ValueError(f"image is {file_size} bytes; maximum is {MAX_IMAGE_BYTES} bytes")
    data = path.read_bytes()
    if image_type == "png":
        try:
            with Image.open(path) as image:
                if image.format != "PNG":
                    raise ValueError("file contents are not PNG data")
                dimensions = image.size
                image.verify()
        except (UnidentifiedImageError, OSError) as error:
            raise ValueError(f"invalid PNG image: {error}") from error
        return data, (float(dimensions[0]), float(dimensions[1]))

    return data, _validate_svg(data)


def _parse_category(path: Path) -> tuple[int, str]:
    match = CATEGORY_NAME.fullmatch(path.name)
    if not match:
        raise ValueError("category directory must be named <category_id>_<category_name>")
    category_id = int(match.group("id"))
    category_name = match.group("name")
    if category_id > UINT8_MAX:
        raise ValueError(f"category ID must be between 0 and {UINT8_MAX}")
    if len(category_name) > 255:
        raise ValueError("category name exceeds 255 characters")
    return category_id, category_name


def _parse_asset_name(path: Path) -> tuple[int, str, int, float, float]:
    match = ASSET_NAME.fullmatch(path.stem)
    if not match:
        raise ValueError(
            "filename must be <icon_id>_<name>_<size>_X<anchor_x>_Y<anchor_y>.<type>"
        )
    icon_id = int(match.group("id"))
    name = match.group("name")
    size = int(match.group("size"))
    anchor_x = parse_anchor(match.group("x"))
    anchor_y = parse_anchor(match.group("y"))
    if icon_id > UINT32_MAX:
        raise ValueError(f"icon ID must be between 0 and {UINT32_MAX}")
    if not name.strip():
        raise ValueError("icon name cannot be empty")
    if len(name) > 255:
        raise ValueError("icon name exceeds 255 characters")
    if not 1 <= size <= UINT32_MAX:
        raise ValueError(f"icon size must be between 1 and {UINT32_MAX}")
    for label, anchor in (("X", anchor_x), ("Y", anchor_y)):
        if not 0.0 <= anchor <= 1.0:
            raise ValueError(f"anchor {label} must be between 0.0 and 1.0")
    return icon_id, name, size, anchor_x, anchor_y


def scan_assets(
    source_root: Path, image_type: str, *, lenient: bool = False
) -> tuple[list[IconAsset], dict[int, str], list[ValidationIssue]]:
    """Scan one image type, returning valid assets, categories, and issues."""
    type_root = source_root / image_type
    if not type_root.is_dir():
        raise ValidationError([ValidationIssue(type_root, "image type directory does not exist")])

    assets: list[IconAsset] = []
    categories: dict[int, str] = {}
    icon_ids: set[int] = set()
    issues: list[ValidationIssue] = []

    for category_path in sorted(type_root.iterdir()):
        if category_path.name.startswith("."):
            continue
        if not category_path.is_dir():
            issues.append(ValidationIssue(category_path, "expected a category directory"))
            continue
        try:
            category_id, category_name = _parse_category(category_path)
        except ValueError as error:
            issues.append(ValidationIssue(category_path, str(error)))
            continue

        previous_name = categories.get(category_id)
        if previous_name is not None and previous_name != category_name:
            issues.append(
                ValidationIssue(
                    category_path,
                    f"category ID {category_id} already has name {previous_name!r}, not {category_name!r}",
                )
            )
            continue

        for path in sorted(category_path.iterdir()):
            if path.name.startswith("."):
                continue
            if not path.is_file():
                issues.append(ValidationIssue(path, "nested directories are not supported"))
                continue
            if path.suffix != f".{image_type}":
                issues.append(ValidationIssue(path, f"expected .{image_type} file extension"))
                continue
            try:
                icon_id, name, size, anchor_x, anchor_y = _parse_asset_name(path)
                if icon_id in icon_ids:
                    raise ValueError(f"duplicate icon ID {icon_id}")
                data, dimensions = _read_image(path, image_type)
                if dimensions != EXPECTED_CANVAS:
                    raise ValueError(
                        f"canvas must be {EXPECTED_CANVAS[0]}x{EXPECTED_CANVAS[1]} pixels; "
                        f"found {dimensions[0]:g}x{dimensions[1]:g}"
                    )
            except (OSError, ValueError) as error:
                issues.append(ValidationIssue(path, str(error)))
                continue

            categories[category_id] = category_name
            icon_ids.add(icon_id)
            assets.append(
                IconAsset(
                    icon_id=icon_id,
                    category_id=category_id,
                    category_name=category_name,
                    name=name,
                    size=size,
                    anchor_x=anchor_x,
                    anchor_y=anchor_y,
                    image=data,
                    image_type=image_type,
                    source=path,
                )
            )

    if not assets:
        issues.append(ValidationIssue(type_root, "no valid icon assets found"))
    if issues and not lenient:
        raise ValidationError(issues)
    if not assets:
        raise ValidationError(issues)
    return assets, categories, issues


def _schema_statements(dialect: str) -> list[str]:
    drops = (
        [
            "IF OBJECT_ID(N'icons', N'U') IS NOT NULL DROP TABLE icons;",
            "IF OBJECT_ID(N'icon_categories', N'U') IS NOT NULL DROP TABLE icon_categories;",
        ]
        if dialect == "mssql"
        else ["DROP TABLE IF EXISTS icons;", "DROP TABLE IF EXISTS icon_categories;"]
    )

    schemas = {
        "sqlite": [
            "CREATE TABLE icon_categories (icon_category_id INTEGER NOT NULL CHECK (icon_category_id BETWEEN 0 AND 255), icon_category_name TEXT NOT NULL, PRIMARY KEY (icon_category_id));",
            "CREATE TABLE icons (icon_id INTEGER NOT NULL CHECK (icon_id BETWEEN 0 AND 4294967295), icon_category_id INTEGER NOT NULL, icon_name TEXT NOT NULL, icon_size INTEGER NOT NULL DEFAULT 160 CHECK (icon_size > 0), icon_anchor_x REAL NOT NULL DEFAULT 0.5 CHECK (icon_anchor_x BETWEEN 0.0 AND 1.0), icon_anchor_y REAL NOT NULL DEFAULT 0.5 CHECK (icon_anchor_y BETWEEN 0.0 AND 1.0), icon_image BLOB NOT NULL, PRIMARY KEY (icon_id), FOREIGN KEY (icon_category_id) REFERENCES icon_categories(icon_category_id));",
        ],
        "mysql": [
            "CREATE TABLE icon_categories (icon_category_id TINYINT UNSIGNED NOT NULL, icon_category_name VARCHAR(255) NOT NULL, PRIMARY KEY (icon_category_id));",
            "CREATE TABLE icons (icon_id INT UNSIGNED NOT NULL, icon_category_id TINYINT UNSIGNED NOT NULL, icon_name VARCHAR(255) NOT NULL, icon_size INT UNSIGNED NOT NULL DEFAULT 160, icon_anchor_x FLOAT NOT NULL DEFAULT 0.5, icon_anchor_y FLOAT NOT NULL DEFAULT 0.5, icon_image BLOB NOT NULL, PRIMARY KEY (icon_id), CONSTRAINT fk_icon_categories FOREIGN KEY (icon_category_id) REFERENCES icon_categories(icon_category_id));",
        ],
        "postgres": [
            "CREATE TABLE icon_categories (icon_category_id SMALLINT NOT NULL CHECK (icon_category_id BETWEEN 0 AND 255), icon_category_name VARCHAR(255) NOT NULL, PRIMARY KEY (icon_category_id));",
            "CREATE TABLE icons (icon_id BIGINT NOT NULL CHECK (icon_id BETWEEN 0 AND 4294967295), icon_category_id SMALLINT NOT NULL, icon_name VARCHAR(255) NOT NULL, icon_size INTEGER NOT NULL DEFAULT 160 CHECK (icon_size > 0), icon_anchor_x DOUBLE PRECISION NOT NULL DEFAULT 0.5 CHECK (icon_anchor_x BETWEEN 0.0 AND 1.0), icon_anchor_y DOUBLE PRECISION NOT NULL DEFAULT 0.5 CHECK (icon_anchor_y BETWEEN 0.0 AND 1.0), icon_image BYTEA NOT NULL, PRIMARY KEY (icon_id), CONSTRAINT fk_icon_categories FOREIGN KEY (icon_category_id) REFERENCES icon_categories(icon_category_id));",
        ],
        "mssql": [
            "CREATE TABLE icon_categories (icon_category_id TINYINT NOT NULL, icon_category_name NVARCHAR(255) NOT NULL, PRIMARY KEY (icon_category_id));",
            "CREATE TABLE icons (icon_id BIGINT NOT NULL CHECK (icon_id BETWEEN 0 AND 4294967295), icon_category_id TINYINT NOT NULL, icon_name NVARCHAR(255) NOT NULL, icon_size INT NOT NULL DEFAULT 160 CHECK (icon_size > 0), icon_anchor_x FLOAT NOT NULL DEFAULT 0.5 CHECK (icon_anchor_x BETWEEN 0.0 AND 1.0), icon_anchor_y FLOAT NOT NULL DEFAULT 0.5 CHECK (icon_anchor_y BETWEEN 0.0 AND 1.0), icon_image VARBINARY(MAX) NOT NULL, PRIMARY KEY (icon_id), CONSTRAINT fk_icon_categories FOREIGN KEY (icon_category_id) REFERENCES icon_categories(icon_category_id));",
        ],
    }
    prefix = ["PRAGMA foreign_keys = ON;"] if dialect == "sqlite" else []
    return prefix + drops + schemas[dialect]


def _sql_string(value: str, dialect: str) -> str:
    escaped = value.replace("'", "''")
    if dialect == "mssql":
        return f"N'{escaped}'"
    return f"'{escaped}'"


def _blob_literal(data: bytes, dialect: str) -> str:
    hex_data = data.hex()
    if dialect in ("sqlite", "mysql"):
        return f"X'{hex_data}'"
    if dialect == "postgres":
        return f"decode('{hex_data}', 'hex')"
    return f"0x{hex_data}"


def render_sql(assets: list[IconAsset], categories: dict[int, str], dialect: str) -> str:
    """Render a complete schema and data dump for a supported SQL dialect."""
    if dialect not in DIALECTS:
        raise ValueError(f"unsupported SQL dialect: {dialect}")

    statements = _schema_statements(dialect)
    for category_id, category_name in sorted(categories.items()):
        statements.append(
            "INSERT INTO icon_categories (icon_category_id, icon_category_name) VALUES "
            f"({category_id}, {_sql_string(category_name, dialect)});"
        )
    for asset in sorted(assets, key=lambda item: item.icon_id):
        statements.append(
            "INSERT INTO icons (icon_id, icon_category_id, icon_name, icon_size, "
            "icon_anchor_x, icon_anchor_y, icon_image) VALUES "
            f"({asset.icon_id}, {asset.category_id}, {_sql_string(asset.name, dialect)}, "
            f"{asset.size}, {asset.anchor_x!r}, {asset.anchor_y!r}, "
            f"{_blob_literal(asset.image, dialect)});"
        )
    return "\n".join(statements) + "\n"


def write_sqlite_database(
    destination: Path, assets: list[IconAsset], categories: dict[int, str]
) -> None:
    """Write a SQLite database with the same schema and records as the SQL dump."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(destination)) as connection:
        connection.executescript("\n".join(_schema_statements("sqlite")))
        connection.executemany(
            "INSERT INTO icon_categories (icon_category_id, icon_category_name) VALUES (?, ?)",
            sorted(categories.items()),
        )
        connection.executemany(
            "INSERT INTO icons (icon_id, icon_category_id, icon_name, icon_size, "
            "icon_anchor_x, icon_anchor_y, icon_image) VALUES (?, ?, ?, ?, ?, ?, ?)",
            [
                (
                    asset.icon_id,
                    asset.category_id,
                    asset.name,
                    asset.size,
                    asset.anchor_x,
                    asset.anchor_y,
                    sqlite3.Binary(asset.image),
                )
                for asset in sorted(assets, key=lambda item: item.icon_id)
            ],
        )
        connection.commit()


def write_outputs(
    assets: list[IconAsset],
    categories: dict[int, str],
    image_type: str,
    dialect: str,
    output_dir: Path,
    timestamp: str | None = None,
) -> list[Path]:
    """Write a mandatory SQLite database and selected dialect SQL dump(s)."""
    output_dir.mkdir(parents=True, exist_ok=True)
    stamp = timestamp or datetime.now().strftime("%Y%m%d%H%M%S")
    database_path = output_dir / f"{stamp}_iconassets_{image_type}.db"
    write_sqlite_database(database_path, assets, categories)
    outputs = [database_path]

    selected_dialects = DIALECTS if dialect == "all" else (dialect,)
    for selected in selected_dialects:
        suffix = "" if dialect != "all" and selected == "sqlite" else f"_{selected}"
        sql_path = output_dir / f"{stamp}_iconassets_{image_type}{suffix}.sql"
        sql_path.write_text(render_sql(assets, categories, selected), encoding="utf-8")
        outputs.append(sql_path)
    return outputs


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Validate icon assets and export SQLite databases and SQL dumps."
    )
    parser.add_argument(
        "--image-type",
        choices=(*IMAGE_TYPES, "all"),
        default="all",
        help="image format to export (default: all available formats)",
    )
    parser.add_argument(
        "--dialect",
        choices=(*DIALECTS, "all"),
        default="sqlite",
        help="SQL dump dialect; SQLite database is always generated (default: sqlite)",
    )
    parser.add_argument(
        "--source-dir",
        type=Path,
        default=Path("src/images"),
        help="image source directory (default: src/images)",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("dist"),
        help="output directory (default: dist)",
    )
    parser.add_argument(
        "--lenient",
        action="store_true",
        help="skip invalid assets and continue; strict validation is the default",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.image_type == "all":
        image_types = [
            image_type
            for image_type in IMAGE_TYPES
            if (args.source_dir / image_type).is_dir()
        ]
        if not image_types:
            print(f"error: no image type directories found in {args.source_dir}", file=sys.stderr)
            return 1
    else:
        image_types = [args.image_type]

    exit_code = 0
    for image_type in image_types:
        try:
            assets, categories, issues = scan_assets(
                args.source_dir, image_type, lenient=args.lenient
            )
            for issue in issues:
                print(f"warning: {issue}", file=sys.stderr)
            outputs = write_outputs(
                assets, categories, image_type, args.dialect, args.output_dir
            )
        except (OSError, ValidationError, sqlite3.Error) as error:
            print(f"error: {error}", file=sys.stderr)
            exit_code = 1
            continue
        print(f"Exported {len(assets)} {image_type} icon(s):")
        for output in outputs:
            print(f"  {output}")
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
