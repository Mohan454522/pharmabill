# Capture Module

Owns uploaded document pages (`Document` model with `page_role`, `copy_label`), magic-byte validation (`JPG`, `PNG`, `WEBP`, `PDF`, friendly `HEIC` rejection), SHA-256 original preservation & same-photo detection (`find_duplicate_by_sha256`: pages on other, not void bills), multi-page PDF PNG previews, derived server-side page rotation (`rotate_document` keeping originals untouched), page reordering (`reorder_bill_documents` / `move_bill_document`), and soft-delete with sequential page re-numbering.
