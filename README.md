# Icon Assets DB Generator

## Folder Structure

### Icon Asset

```
src/images/{svg|png}/{icon_category_id}_{icon_category_name}/{icon_id}_{icon_name}_{icon_size}_X{icon_anchor_x}_Y{icon_anchor_y}.{svg|png}
```

Examples:
```
# SVG files
src/images/svg/2_Blue/8187_Checkpoint_160_X0,5_Y1,0.svg
src/images/svg/2_Blue/8188_Person 1_160_X0,5_Y1,0.svg
src/images/svg/2_Blue/8189_Person 2_160_X0,5_Y1,0.svg
src/images/svg/3_Red/18187_Target_160_X0,5_Y1,0.svg
src/images/svg/3_Red/18188_Person 1_160_X0,5_Y1,0.svg
src/images/svg/3_Red/18189_Person 2_160_X0,5_Y1,0.svg

# PNG files
src/images/png/2_Blue/8187_Point_160_X0,5_Y1,0.png
src/images/png/2_Blue/8188_Person 1_160_X0,5_Y1,0.png
src/images/png/2_Blue/8189_Person 2_160_X0,5_Y1,0.png
src/images/png/3_Red/18187_Point_160_X0,5_Y1,0.png
src/images/png/3_Red/18188_Person 1_160_X0,5_Y1,0.png
src/images/png/3_Red/18189_Person 2_160_X0,5_Y1,0.png
```

## Database

### ER Diagram

```mermaid
erDiagram
    ICONS }o--|| ICON_CATEGORIES : in
    ICONS {
        uint icon_id
        string icon_name
        uint icon_size
        float icon_anchor_x
        float icon_anchor_y
        blob icon_image
    }
    ICON_CATEGORIES {
        ubyte icon_category_id
        string icon_category_name
    }
```

### DB Schema

Create tables:
```sql
DROP TABLE IF EXISTS icons;
DROP TABLE IF EXISTS icon_categories;

CREATE TABLE icon_categories (
    icon_category_id TINYINT UNSIGNED NOT NULL,
    icon_category_name VARCHAR(255) NOT NULL,
    PRIMARY KEY (icon_category_id)
);

CREATE TABLE icons (
    icon_id INT UNSIGNED NOT NULL,
    icon_category_id TINYINT UNSIGNED NOT NULL,
    icon_name VARCHAR(255) NOT NULL,
    icon_size INT UNSIGNED DEFAULT 160,
    icon_anchor_x FLOAT(24) DEFAULT 0.5,
    icon_anchor_y FLOAT(24) DEFAULT 0.5,
    icon_image BLOB NOT NULL,
    PRIMARY KEY (icon_id),
    CONSTRAINT fk_icon_categories
        FOREIGN KEY (icon_category_id)
        REFERENCES icon_categories(icon_category_id)
);
```

### Export to SQL and SQLite DB

1. Install [uv](https://docs.astral.sh/uv/getting-started/installation/).
2. Run this script

```bash
uv sync && uv run ./generate_db.py
```

Output:

```
dist/{YYYYMMDDHHmmss}_iconassets_{svg|png}.sql
dist/{YYYYMMDDHHmmss}_iconassets_{svg|png}.db
```

A SQLite `.db` is always written. Use `--dialect` to pick the SQL dump flavour:

```bash
uv run ./generate_db.py --dialect postgres
uv run ./generate_db.py --dialect all          # every dialect
uv run ./generate_db.py --image-type png       # svg, png, or all (default)
uv run ./generate_db.py --lenient              # skip invalid assets instead of aborting
```

Run `uv run ./generate_db.py --help` for the full option list.

Can be exported to supported SQL file:
- SQLite
- MySQL
- PostgreSQL
- Microsoft SQL

## Icon Image Specifications

- SVG or PNG (PNG-8 for efficient file size, PNG-24 for high quality) image type
- Canvas/image size must be 160x160 px (1:1 aspect ratio); validation aborts on any other canvas
- Supports Alpha channel (RGBA)
- Maximum image file size is 64 Kilobytes (64 KB)
- Normalized anchor point (0.0-1.0); `anchor(0.0, 0.0)` is top/left edge, `anchor(1.0, 1.0)` is bottom/right edge

## License

[MIT](LICENSE.md) license.