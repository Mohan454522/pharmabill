# web: the shell

- `deps.py` one Jinja loader (`app/web/templates` + every `app/<feature>/templates`), template globals (`t`, `rupees`, `format_expiry`), `get_current_staff`, `guard_staff`, `build_base_context`, `safe_next` / `local_next` / `with_banner`, `BANNERS`, `store_and_read_proof_file` (save a proof photo and read it).
- `home.py` `/` (Home), `/qr.png`, `/backup`, `/health`; `get_dashboard_summary`.
- `templates/` `base.html` (shell), `_ui.html` (macros), `_period.html` (date filter), `start.html` (Home). Design rules: `docs/design.md`.
- `static/` `css/app.css` (all styles), `js/app.js`.
