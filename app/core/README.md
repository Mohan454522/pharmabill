# core: the shared kernel (imports no feature)

- `config.py` settings (`get_settings`), `get_lan_ip`. `db.py` engine (SQLite WAL + foreign keys), `db_session`, `get_db`, `acquire_write_lock` (call before any money write).
- `ids.py` ULIDs, shop-time dates (`today_iso`, `local_day_utc_bounds`, `fmt_date`), `validate_iso_date`, `parse_expiry` (expiry = last day of month).
- `money.py` the one place for rupees: `to_paise`, `fmt_rupees`, `parse_rupees_to_minor` (typed amounts, strict).
- `keys.py` match keys and checks: `bill_no_key`, `batch_no_key`, `medicine_key`, `validate_gstin_checksum`.
- `errors.py` `InputError` (bad input, shown to the user), `VersionConflictError` (page out of date).
- `periods.py` the date filter rule of every page (`resolve_period_choice`, `PERIOD_KEYS`).
- `audit.py` `AuditLog`, `record_audit`. `pdf.py` A4 table PDF (`render_table_pdf`). `i18n.py` `t()` over `locales/en.json`.
- `storage.py` files kept by SHA-256, atomic writes. `backup.py` daily copies (`copy_database` is the one online-backup copy). `ctl.py` start/stop/status (Control Panel). `release_notes.py` CHANGELOG for the version badge.
