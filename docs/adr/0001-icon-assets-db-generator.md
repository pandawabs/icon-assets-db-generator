# Icon assets are exported through a validated CLI generator

Icon assets are validated strictly before export, then written to a mandatory SQLite database plus
dialect-specific SQL dumps. We kept the generator a single dependency-light Python script because
the output is a small, reproducible artifact, not a service.

## Considered Options

- **A runtime library that reads assets from disk**: rejected, because consumers embed the icon
  set as a database file; a library would make them re-run validation at startup.
- **Shipping only SQL dumps**: rejected, because SQLite is the primary consumer target and a raw
  `.db` avoids an import step entirely.
- **A permissive pipeline that exports everything found**: rejected in favour of failing early, so
  a malformed asset never reaches a shipped database. A `--lenient` flag keeps the escape hatch.

## Consequences

- Every export requires a canonical 160x160 canvas, an asset under 64 KB, and globally unique icon
  identifiers; anything else aborts the run in strict mode.
- Adding a new **Export Target** means adding its schema plus a BLOB literal form, since each
  dialect spells binary literals differently.
- `uv` is required to run the generator; there is no plain `pip install` path documented.
