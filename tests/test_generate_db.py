"""Tests for the icon assets database generator."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from PIL import Image

import generate_db
from generate_db import (
    ValidationError,
    parse_anchor,
    render_sql,
    scan_assets,
    write_outputs,
    write_sqlite_database,
)

VALID_SVG = """<?xml version="1.0" encoding="UTF-8" standalone="no"?>
<svg xmlns="http://www.w3.org/2000/svg" width="160" height="160" viewBox="0 0 160 160">
  <path d="M 10 10 L 150 150" />
</svg>
"""


def write_png(path: Path, size: tuple[int, int] = (160, 160)) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGBA", size, (0, 0, 0, 0)).save(path)


def write_svg(path: Path, body: str = VALID_SVG) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")


@pytest.fixture
def source_root(tmp_path: Path) -> Path:
    root = tmp_path / "images"
    write_svg(root / "svg" / "2_Blue" / "8187_Checkpoint_160_X0,5_Y1,0.svg")
    write_png(root / "png" / "2_Blue" / "8187_Checkpoint_160_X0,5_Y1,0.png")
    return root


def test_parse_anchor_accepts_comma_and_dot() -> None:
    assert parse_anchor("0,5") == 0.5
    assert parse_anchor("0.5") == 0.5
    assert parse_anchor("1,0") == 1.0
    assert parse_anchor("0") == 0.0


def test_scan_assets_reads_metadata(source_root: Path) -> None:
    assets, categories, issues = scan_assets(source_root, "svg")

    assert issues == []
    assert categories == {2: "Blue"}
    assert len(assets) == 1
    asset = assets[0]
    assert asset.icon_id == 8187
    assert asset.name == "Checkpoint"
    assert asset.size == 160
    assert asset.anchor_x == 0.5
    assert asset.anchor_y == 1.0
    assert asset.category_id == 2
    assert asset.category_name == "Blue"
    assert asset.image.startswith(b"<?xml")


def test_scan_assets_reads_png_metadata(source_root: Path) -> None:
    assets, categories, issues = scan_assets(source_root, "png")

    assert issues == []
    assert categories == {2: "Blue"}
    assert len(assets) == 1
    assert assets[0].image[:8] == b"\x89PNG\r\n\x1a\n"


def test_scan_assets_rejects_duplicate_icon_id(source_root: Path) -> None:
    write_svg(source_root / "svg" / "3_Red" / "8187_Other_160_X0,5_Y1,0.svg")

    with pytest.raises(ValidationError) as error:
        scan_assets(source_root, "svg")

    assert "duplicate icon ID 8187" in str(error.value)


def test_scan_assets_rejects_conflicting_category_name(source_root: Path) -> None:
    write_svg(source_root / "svg" / "2_Green" / "8188_Other_160_X0,5_Y1,0.svg")

    with pytest.raises(ValidationError) as error:
        scan_assets(source_root, "svg")

    assert "already has name 'Blue'" in str(error.value)


def test_scan_assets_rejects_bad_canvas(tmp_path: Path) -> None:
    root = tmp_path / "images"
    write_png(root / "png" / "2_Blue" / "8187_Checkpoint_160_X0,5_Y1,0.png", size=(64, 64))

    with pytest.raises(ValidationError) as error:
        scan_assets(root, "png")

    assert "canvas must be 160x160 pixels" in str(error.value)


def test_scan_assets_rejects_oversized_file(tmp_path: Path) -> None:
    root = tmp_path / "images"
    path = root / "png" / "2_Blue" / "8187_Checkpoint_160_X0,5_Y1,0.png"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + b"0" * (64 * 1024))

    with pytest.raises(ValidationError) as error:
        scan_assets(root, "png")

    assert "maximum is 65536 bytes" in str(error.value)


def test_scan_assets_rejects_out_of_range_anchor(tmp_path: Path) -> None:
    root = tmp_path / "images"
    write_svg(root / "svg" / "2_Blue" / "8187_Checkpoint_160_X1,5_Y1,0.svg")

    with pytest.raises(ValidationError) as error:
        scan_assets(root, "svg")

    assert "anchor X must be between 0.0 and 1.0" in str(error.value)


def test_scan_assets_rejects_malformed_filename(tmp_path: Path) -> None:
    root = tmp_path / "images"
    write_svg(root / "svg" / "2_Blue" / "Checkpoint_160_X0,5_Y1,0.svg")

    with pytest.raises(ValidationError) as error:
        scan_assets(root, "svg")

    assert "filename must be" in str(error.value)


def test_scan_assets_lenient_skips_invalid(tmp_path: Path) -> None:
    root = tmp_path / "images"
    write_svg(root / "svg" / "2_Blue" / "8187_Checkpoint_160_X0,5_Y1,0.svg")
    write_svg(root / "svg" / "2_Blue" / "8188_Broken_160_X0,5_Y1,0.svg", body="<svg><oops>")

    assets, _categories, issues = scan_assets(root, "svg", lenient=True)

    assert len(assets) == 1
    assert len(issues) == 1
    assert "invalid SVG XML" in issues[0].message


def test_scan_assets_requires_existing_type_directory(tmp_path: Path) -> None:
    with pytest.raises(ValidationError) as error:
        scan_assets(tmp_path / "images", "png")

    assert "image type directory does not exist" in str(error.value)


def test_render_sql_uses_dialect_blob_literals(source_root: Path) -> None:
    assets, categories, _issues = scan_assets(source_root, "svg")
    image_hex = assets[0].image.hex()

    sqlite_sql = render_sql(assets, categories, "sqlite")
    mysql_sql = render_sql(assets, categories, "mysql")
    postgres_sql = render_sql(assets, categories, "postgres")
    mssql_sql = render_sql(assets, categories, "mssql")

    assert f"X'{image_hex}'" in sqlite_sql
    assert f"X'{image_hex}'" in mysql_sql
    assert f"decode('{image_hex}', 'hex')" in postgres_sql
    assert f"0x{image_hex}" in mssql_sql
    assert "icon_categories" in sqlite_sql
    assert "icon_anchor_x" in postgres_sql


def test_render_sql_escapes_quotes(source_root: Path) -> None:
    assets, categories, _issues = scan_assets(source_root, "svg")
    assets[0] = type(assets[0])(**{**assets[0].__dict__, "name": "Bob's icon"})

    assert "'Bob''s icon'" in render_sql(assets, categories, "sqlite")
    assert "N'Bob''s icon'" in render_sql(assets, categories, "mssql")


def test_render_sql_rejects_unknown_dialect(source_root: Path) -> None:
    assets, categories, _issues = scan_assets(source_root, "svg")

    with pytest.raises(ValueError, match="unsupported SQL dialect"):
        render_sql(assets, categories, "oracle")


def test_write_sqlite_database_round_trips(source_root: Path, tmp_path: Path) -> None:
    assets, categories, _issues = scan_assets(source_root, "svg")
    destination = tmp_path / "out" / "icons.db"

    write_sqlite_database(destination, assets, categories)

    with sqlite3.connect(destination) as connection:
        rows = connection.execute(
            "SELECT icon_id, icon_category_id, icon_name, icon_size, icon_anchor_x, "
            "icon_anchor_y, icon_image FROM icons"
        ).fetchall()
        category_rows = connection.execute(
            "SELECT icon_category_id, icon_category_name FROM icon_categories"
        ).fetchall()

    assert rows == [(8187, 2, "Checkpoint", 160, 0.5, 1.0, assets[0].image)]
    assert category_rows == [(2, "Blue")]


def test_write_outputs_creates_database_and_sql(source_root: Path, tmp_path: Path) -> None:
    assets, categories, _issues = scan_assets(source_root, "svg")
    output_dir = tmp_path / "dist"

    outputs = write_outputs(
        assets, categories, "svg", "sqlite", output_dir, timestamp="20260101120000"
    )

    assert outputs == [
        output_dir / "20260101120000_iconassets_svg.db",
        output_dir / "20260101120000_iconassets_svg.sql",
    ]
    assert all(output.exists() for output in outputs)


def test_write_outputs_supports_all_dialects(source_root: Path, tmp_path: Path) -> None:
    assets, categories, _issues = scan_assets(source_root, "svg")
    output_dir = tmp_path / "dist"

    outputs = write_outputs(
        assets, categories, "svg", "all", output_dir, timestamp="20260101120000"
    )

    assert len(outputs) == 5
    names = {output.name for output in outputs}
    assert "20260101120000_iconassets_svg.db" in names
    assert "20260101120000_iconassets_svg_sqlite.sql" in names
    assert "20260101120000_iconassets_svg_postgres.sql" in names


def test_main_exports_both_image_types(source_root: Path, tmp_path: Path, capsys) -> None:
    exit_code = generate_db.main(
        ["--source-dir", str(source_root), "--output-dir", str(tmp_path / "dist")]
    )

    assert exit_code == 0
    output = capsys.readouterr().out
    assert "Exported 1 svg icon(s)" in output
    assert "Exported 1 png icon(s)" in output


def test_main_reports_validation_failure(tmp_path: Path, capsys) -> None:
    root = tmp_path / "images"
    write_svg(root / "svg" / "2_Blue" / "8187_Checkpoint_160_X0,5_Y1,0.svg", body="<svg>")

    exit_code = generate_db.main(
        ["--source-dir", str(root), "--image-type", "svg", "--output-dir", str(tmp_path / "d")]
    )

    assert exit_code == 1
    assert "invalid SVG XML" in capsys.readouterr().err
