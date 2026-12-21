"""YAML supplier layout rule loader (PRD Rule 6: rules are data files, never code branches)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml


@dataclass(frozen=True)
class SupplierRule:
    name: str
    gstin: str | None = None
    aliases: list[str] = field(default_factory=list)
    bill_no_labels: list[str] = field(default_factory=list)
    date_labels: list[str] = field(default_factory=list)
    total_labels: list[str] = field(default_factory=list)
    taxable_labels: list[str] = field(default_factory=list)
    tax_labels: list[str] = field(default_factory=list)
    exclude_total_labels: list[str] = field(default_factory=list)
    min_total_y: float | None = None
    supplier_name_override: str | None = None


def compile_rule_label_pattern(labels: list[str]) -> re.Pattern[str] | None:
    """Compile literal supplier YAML labels into a case-insensitive flexible-space regex."""
    parts: list[str] = []
    for raw in labels:
        cleaned = raw.strip()
        if not cleaned:
            continue
        escaped = re.sub(r"(\\\s)+", r"\\s+", re.escape(cleaned))
        parts.append(escaped)
    if not parts:
        return None
    return re.compile(r"(?<!\w)(?:" + "|".join(parts) + r")(?!\w)", re.IGNORECASE)


def _as_str_list(val: Any) -> list[str]:
    if not isinstance(val, list):
        return []
    return [str(x).strip() for x in val if str(x).strip()]


def load_rules(rules_dir: Path | None = None) -> list[SupplierRule]:
    """Load all YAML rule files from rules_dir."""
    directory = rules_dir or Path(__file__).resolve().parent / "rules"
    if not directory.exists():
        return []

    rules: list[SupplierRule] = []
    for path in sorted(directory.glob("*.y*ml")):
        with path.open("r", encoding="utf-8") as fh:
            data = yaml.safe_load(fh) or {}
        if not isinstance(data, dict):
            continue
        raw_min_y = data.get("min_total_y")
        min_total_y: float | None = None
        if raw_min_y is not None:
            try:
                min_total_y = max(0.0, min(0.95, float(raw_min_y)))
            except (TypeError, ValueError):
                min_total_y = None
        raw_override = data.get("supplier_name_override")
        supplier_override = str(raw_override).strip() if raw_override and str(raw_override).strip() else None

        rules.append(
            SupplierRule(
                name=str(data.get("name") or path.stem),
                gstin=str(data["gstin"]).strip().upper() if data.get("gstin") else None,
                aliases=_as_str_list(data.get("aliases")),
                bill_no_labels=_as_str_list(data.get("bill_no_labels")),
                date_labels=_as_str_list(data.get("date_labels")),
                total_labels=_as_str_list(data.get("total_labels")),
                taxable_labels=_as_str_list(data.get("taxable_labels")),
                tax_labels=_as_str_list(data.get("tax_labels")),
                exclude_total_labels=_as_str_list(data.get("exclude_total_labels")),
                min_total_y=min_total_y,
                supplier_name_override=supplier_override,
            )
        )
    return rules


def find_matching_rule(
    rules: list[SupplierRule],
    *,
    gstin: str | None = None,
    raw_text: str = "",
) -> SupplierRule | None:
    """Select matching supplier rule by GSTIN or alias substring, falling back to None."""
    norm_gstin = gstin.strip().upper() if gstin else None
    upper_text = raw_text.upper()

    for rule in rules:
        if rule.name == "default":
            continue
        if norm_gstin and rule.gstin and rule.gstin == norm_gstin:
            return rule

    for rule in rules:
        if rule.name == "default":
            continue
        for alias in rule.aliases:
            if alias.upper() in upper_text:
                return rule

    return None
