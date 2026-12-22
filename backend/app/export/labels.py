"""Names and colours the report uses, matching ``frontend/src/lib/platforms.ts`` and ``index.css``.

Result wording follows the client's decision: a result is called by its family ("Purchases"),
never by the raw name Meta or the advertiser gave the conversion ("OrderConfirmed").
"""

from __future__ import annotations

from dataclasses import dataclass

HIGHLIGHT = "#1496E8"


@dataclass(frozen=True)
class FamilyLabel:
    plural: str
    singular: str


FAMILY_LABEL: dict[str, FamilyLabel] = {
    "purchase": FamilyLabel("Purchases", "purchase"),
    "lead": FamilyLabel("Leads", "lead"),
    "traffic": FamilyLabel("Traffic", "traffic result"),
    "engagement": FamilyLabel("Engagement", "engagement"),
    "awareness": FamilyLabel("Awareness", "awareness result"),
    "video": FamilyLabel("Video", "video result"),
    "messaging": FamilyLabel("Conversations", "conversation"),
    "app": FamilyLabel("App installs", "install"),
    "conversion": FamilyLabel("Conversions", "conversion"),
    "other": FamilyLabel("Other results", "result"),
    "none": FamilyLabel("No result type", "result"),
}

PLATFORM_LABEL = {
    "all": "All platforms",
    "facebook": "Facebook",
    "instagram": "Instagram",
    "threads": "Threads",
    "audience_network": "Audience Network",
    "whatsapp": "WhatsApp",
    "unknown": "Unattributed",
}

PLATFORM_COLOR = {
    "all": HIGHLIGHT,
    "facebook": "#1496E8",
    "instagram": "#EB6834",
    "threads": "#1BAF7A",
    "audience_network": "#EDA100",
    "whatsapp": "#E87BA4",
    "unknown": "#A7AFB8",
}

# The categorical slots other dimensions take, in the dataset's value order.
SLOT_COLORS = ("#1496E8", "#EB6834", "#1BAF7A", "#EDA100", "#E87BA4")
FALLBACK_COLOR = "#A7AFB8"


def family_plural(family: str | None) -> str:
    return FAMILY_LABEL[family or "none"].plural


def family_singular(family: str | None) -> str:
    return FAMILY_LABEL[family or "none"].singular


def result_wording(family: str, result_type: str) -> str:
    """How a row's result is named in running text.

    Families with a clear meaning use it ("Purchases"). The catch-all families would read as
    "Other results", so the export's own name for the result is kept there.
    """
    if family in ("other", "conversion", "none"):
        return result_type or FAMILY_LABEL[family].plural
    return FAMILY_LABEL[family].plural


def dimension_value_label(key: str, value: str) -> str:
    return PLATFORM_LABEL.get(value, value) if key == "publisher_platform" else value


def dimension_value_color(key: str, values: list[str], value: str) -> str | None:
    """Platforms keep their own colour; other dimensions take a slot by position.

    More values than slots get no colour (the dashboard does the same), so a swatch is shown
    only where it identifies something.
    """
    if key == "publisher_platform":
        return PLATFORM_COLOR.get(value, FALLBACK_COLOR)
    if len(values) > len(SLOT_COLORS) or value not in values:
        return None
    return SLOT_COLORS[values.index(value)]


def cost_basis_suffix(basis: str) -> str:
    return " / 1k" if basis == "thousand" else ""
