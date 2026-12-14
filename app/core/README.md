# Core Module

Shared infrastructure only:
- `config.py`: Application settings and LAN IP discovery.
- `ids.py`: ULID generation and ISO 8601 time/date helpers (`local_day_utc_bounds` for "today" filters).
- `money.py`: the one place that parses and formats rupee amounts (`to_paise`, `fmt_rupees`).
- `keys.py`: match keys for bill numbers and batch numbers (`bill_no_key`, `batch_no_key`).
- `i18n.py`: Locale loader (`locales/en.json`).
- `db.py`: SQLAlchemy 2.x base, engine factory (SQLite WAL + foreign keys), session helpers, `acquire_write_lock` (call before any money write).
- `storage.py`: `FileStorage` interface and atomic local SHA-256 implementation (`save_original`, `save_preview`, `save_derived`).
- `audit.py`: Immutable `AuditLog` model and `record_audit` helper.
- `ctl.py`: Windows-friendly background server lifecycle controller (`start`, `stop`, `restart`, `status`) with PID (`data/pharmabill.pid`) and log (`data/pharmabill.log`) tracking.
- `release_notes.py`: Central mtime-cached `CHANGELOG.md` parser (`get_release_notes`, `parse_changelog_entry`) powering the top-corner version hover summary in `base.html`.
