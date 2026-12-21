# capture: stored pages

- `models.py` `Document` (one page: original file by SHA-256, preview, rotation, page number, soft delete).
- `image_ops.py` file type by magic bytes (JPG, PNG, WEBP, PDF; HEIC refused with a message), previews, rotation copies.
- `service.py` `store_uploaded_file`, `find_duplicate_by_sha256` (same photo on another live bill), `rotate_bill_document`, `move_bill_document`, `soft_delete_document` (pages renumbered). Originals are never changed.
- `routes.py` `/documents/{id}/preview` and `/documents/{id}/original`.
