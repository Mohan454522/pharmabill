# people: staff, roles, settings, PIN

- `models.py` `Staff` (role owner/staff), `Setting` (key -> JSON).
- `service.py` staff (`create_staff`, `get_staff_by_id`, `list_active_staff`), settings (`get_setting`, `set_setting`, `get_shop_name`), PIN (`set_pin`, `check_pin`, unlock tokens), `check_record_version` (who saved first).
- `routes.py` `/bootstrap` (first person = owner), `/settings` (+ `/settings/export.zip` and `/settings/database`, built by `reports/all_data.py`), `/staff/pick|select|add`, `/unlock`. The PIN check on every request is `app/web/access.py`.
- Templates: `bootstrap.html`, `settings.html`, `pick_staff.html`, `unlock.html`, `owner_only.html`.
