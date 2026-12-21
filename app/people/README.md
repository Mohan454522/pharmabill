# people: staff, roles, settings, PIN

- `models.py` `Staff` (role owner/staff), `Setting` (key -> JSON).
- `service.py` staff (`create_staff`, `get_staff_by_id`, `list_active_staff`), settings (`get_setting`, `set_setting`, `get_shop_name`), PIN (`set_pin`, `check_pin`, unlock tokens), `check_record_version` (who saved first).
- `access.py` `pin_middleware`: owner-only paths (`OWNER_PATH_RE`) and staff money entries (`STAFF_MONEY_PATH_RE`, PIN while the owner switch is on).
- `routes.py` `/bootstrap` (first person = owner), `/settings`, `/staff/pick|select|add`, `/unlock`.
- Templates: `bootstrap.html`, `settings.html`, `pick_staff.html`, `unlock.html`, `owner_only.html`.
