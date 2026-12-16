"""One fixed vocabulary of issue types, shared by axe rules, manual findings and the
W3C BAD barriers, so recall can be broken down by type."""
from __future__ import annotations

ISSUE_TYPES = {
    "images": "Images and text alternatives",
    "contrast": "Contrast and use of color",
    "forms": "Form labels and instructions",
    "structure": "Headings, landmarks, reading order, page titles",
    "keyboard": "Keyboard access and visible focus",
    "links": "Link and button names",
    "tables": "Tables",
    "language": "Page language",
    "aria": "ARIA, name / role / value",
    "media": "Audio and video",
    "other": "Other",
}

# axe-core 4.10 rule id -> issue type. Rules not listed fall back to "other".
RULE_TYPE = {
    "image-alt": "images", "input-image-alt": "links", "area-alt": "images",
    "role-img-alt": "images", "svg-img-alt": "images", "object-alt": "images",
    "image-redundant-alt": "images",
    "color-contrast": "contrast", "link-in-text-block": "contrast",
    "label": "forms", "select-name": "forms", "form-field-multiple-labels": "forms",
    "autocomplete-valid": "forms", "input-button-name": "links",
    "link-name": "links", "button-name": "links",
    "document-title": "structure", "bypass": "structure", "heading-order": "structure",
    "empty-heading": "structure", "list": "structure", "listitem": "structure",
    "definition-list": "structure", "dlitem": "structure", "frame-title": "structure",
    "frame-title-unique": "structure", "meta-viewport": "structure",
    "html-has-lang": "language", "html-lang-valid": "language", "valid-lang": "language",
    "html-xml-lang-mismatch": "language",
    "td-headers-attr": "tables", "th-has-data-cells": "tables",
    "scrollable-region-focusable": "keyboard", "nested-interactive": "keyboard",
    "tabindex": "keyboard", "frame-focusable-content": "keyboard",
    "video-caption": "media", "audio-caption": "media", "blink": "media",
    "marquee": "media", "meta-refresh": "other",
}


def rule_type(rule_id: str) -> str:
    if rule_id in RULE_TYPE:
        return RULE_TYPE[rule_id]
    if rule_id.startswith("aria-"):
        return "aria"
    return "other"
