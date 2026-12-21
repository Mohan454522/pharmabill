"""Bill screens. Order matters: /bills/new and /bills/pdf must be matched before /bills/{bill_id}."""

from fastapi import APIRouter

from app.bills.routes import actions, add, drafts, register, review

router = APIRouter()
for module in (add, drafts, register, review, actions):
    router.include_router(module.router)
