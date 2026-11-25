"""Meta result-type registry (MANIFESTO §3a).

Ads Manager reports a free-text ``Result type`` per row ("Link clicks", "Leads", "Reach",
or a custom conversion such as "OrderConfirmed"). Each type is classified into:

* a **family** (what the campaign is buying: purchases, leads, traffic, ...);
* whether its results are **additive** across rows ("Reach" counts unique people, so it is not);
* its **cost basis**: Meta prices awareness results per 1,000, everything else per result.

Custom conversions cannot be recognised from their name, so they are mapped in
``backend/config/result_types.json``.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Literal, get_args

from app.core.config import get_settings

ResultFamily = Literal[
    "purchase", "lead", "traffic", "engagement", "awareness", "video", "messaging", "app", "conversion", "other", "none",
]
CostBasis = Literal["result", "thousand"]

RESULT_FAMILIES: tuple[str, ...] = get_args(ResultFamily)

# Families whose result types all count the same unit, so different type labels may be summed
# (e.g. "Website purchases" + a custom "OrderConfirmed" mapped to purchase). Traffic is not:
# link clicks and landing page views are different units.
SUMMABLE_FAMILIES: frozenset[str] = frozenset({"purchase", "lead", "messaging", "app"})

_CONFIG_PATH = Path(__file__).resolve().parents[2] / "config" / "result_types.json"


@dataclass(frozen=True)
class ResultTypeInfo:
    family: ResultFamily
    additive: bool
    cost_basis: CostBasis
    recognised: bool


_NONE = ResultTypeInfo("none", True, "result", True)

# (pattern over the lower-cased type, family, additive, cost basis). First match wins.
_RULES: tuple[tuple[re.Pattern[str], ResultFamily, bool, CostBasis], ...] = tuple(
    (re.compile(pattern), family, additive, basis)
    for pattern, family, additive, basis in (
        (r"reach|accounts center accounts reached|people reached", "awareness", False, "thousand"),
        (r"estimated ad recall lift.*", "awareness", False, "thousand"),
        (r"impressions", "awareness", True, "thousand"),
        (r".*purchase.*", "purchase", True, "result"),
        (r".*lead.*", "lead", True, "result"),
        (r".*(link click|landing page view|outbound click).*", "traffic", True, "result"),
        (r".*(messag|conversation).*", "messaging", True, "result"),
        (r".*(thruplay|video).*", "video", True, "result"),
        (r".*(install|app event|app activation).*", "app", True, "result"),
        (
            r".*(add(s)? to cart|checkout|registration|content view|subscri|search|payment info|wishlist|"
            r"contact|schedul|trial|donat|application|appointment).*",
            "conversion", True, "result",
        ),
        (r".*(engagement|like|follow|reaction|comment|share|profile visit|event response|post save|call).*",
         "engagement", True, "result"),
    )
)


@lru_cache
def custom_conversions(path: Path = _CONFIG_PATH) -> dict[str, ResultFamily]:
    """Lower-cased custom conversion name -> family.

    From the config file, then the DASH_CUSTOM_CONVERSIONS setting on top of it, so a client's
    conversion names can be configured on the server without being committed.
    """
    sources: list[tuple[str, dict[str, str]]] = []
    if path.exists():
        sources.append((path.name, json.loads(path.read_text(encoding="utf-8")).get("custom_conversions", {})))
    sources.append(("DASH_CUSTOM_CONVERSIONS", get_settings().custom_conversions))

    mapping: dict[str, ResultFamily] = {}
    for source, entries in sources:
        for name, family in entries.items():
            if family not in RESULT_FAMILIES or family == "none":
                raise ValueError(f"{source}: '{name}' maps to unknown family '{family}'.")
            mapping[name.strip().lower()] = family
    return mapping


def classify_result_type(result_type: str) -> ResultTypeInfo:
    label = result_type.strip().lower()
    if label in ("", "mixed", "-", "—"):
        return _NONE
    custom = custom_conversions().get(label)
    if custom is not None:
        return ResultTypeInfo(custom, True, "result", True)
    for pattern, family, additive, basis in _RULES:
        if pattern.fullmatch(label):
            return ResultTypeInfo(family, additive, basis, True)
    return ResultTypeInfo("other", True, "result", False)
