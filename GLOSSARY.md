# Icon Assets DB

Generation and export of icon image assets into embeddable SQL databases. Terms describe assets and output formats only; implementation details never belong here.

## Language

**Icon Asset**:
An **Icon** image file (SVG or PNG) together with the identifier, size, and **Anchor Point** encoded in its file name.
_Avoid_: Symbol, picture, sprite

**Icon**:
A single drawable image with an identifier, a name, and a **Size**, belonging to exactly one **Icon Category**.
_Avoid_: Symbol, glyph, picture

**Icon Category**:
A named group of **Icon** records sharing an identifier prefix and a visual theme.
_Avoid_: Folder, set, pack

**Size**:
The pixel canvas the **Icon** was authored for, encoded in the file name and stored alongside it.
_Avoid_: Resolution, scale, dimension

**Anchor Point**:
Normalized (0.0-1.0) origin of the **Icon** used when placing it, where `(0.0, 0.0)` is top/left and `(1.0, 1.0)` is bottom/right.
_Avoid_: Origin, pivot, hotspot

**Image Blob**:
Raw bytes of an **Icon Asset** as stored in the database.
_Avoid_: Icon image column, payload, data

**Export Target**:
One SQL dialect (SQLite, MySQL, PostgreSQL, Microsoft SQL) that **Icon Assets** can be exported to.
_Avoid_: Dialect output, engine, backend
