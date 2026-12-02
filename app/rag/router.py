"""
Department router: decides which department(s) a question is about.

Priority:
  1. Department passed explicitly by the caller / UI          -> always used
  2. Keyword scoring (built-in + optional storage/router_keywords.json)
  3. Not confident                                            -> search ALL departments

We only filter when the signal is clear: filtering on a wrong guess hides the right answer,
while searching everything just costs a little precision.
"""
import json
import logging
import re
from dataclasses import dataclass
from functools import lru_cache
from typing import Optional

from app.config import get_settings

logger = logging.getLogger(__name__)

DEFAULT_KEYWORDS: dict[str, list[str]] = {
    "IT": ["laptop", "computer", "vpn", "password", "email", "outlook", "server", "network",
           "wifi", "wi-fi", "internet", "software", "install", "printer", "helpdesk", "help desk",
           "login", "account", "backup", "firewall", "antivirus", "access card", "asset"],
    "HR": ["hr", "leave", "holiday", "salary", "payroll", "payslip", "attendance", "employee",
           "joining", "onboarding", "resignation", "notice period", "appraisal", "increment",
           "insurance", "maternity", "paternity", "recruitment", "hiring", "bonus", "gratuity",
           "pf", "reimbursement", "travel policy", "code of conduct", "working hours"],
    "Plant_Quantity": ["plant", "production", "produced", "quantity", "output", "units", "capacity",
                       "shift", "manufacturing", "inventory", "stock", "batch", "yield", "target",
                       "dispatch", "monthly output"],
    "Product": ["product", "products", "model", "price", "pricing", "cost", "specification", "specs",
                "spec", "catalogue", "catalog", "datasheet", "warranty", "feature", "features",
                "variant", "dimensions", "rating", "pump", "pumps"],
}


@dataclass
class RouteDecision:
    department: Optional[str]          # None = search all departments
    reason: str
    scores: dict[str, int]


@lru_cache
def _keywords() -> dict[str, list[str]]:
    """Built-in keywords, extended by storage/router_keywords.json if present:
       {"Product": ["CP-100", "impeller"], "HR": ["mediclaim"]}"""
    kw = {k: list(v) for k, v in DEFAULT_KEYWORDS.items()}
    custom = get_settings().storage_dir / "router_keywords.json"
    if custom.exists():
        try:
            for dept, words in json.loads(custom.read_text(encoding="utf-8")).items():
                kw.setdefault(dept, []).extend(words)
            logger.info("Loaded custom router keywords from %s", custom)
        except (OSError, json.JSONDecodeError) as e:
            logger.warning("Ignoring invalid %s: %s", custom, e)
    return kw


def _count(term: str, text: str, case_sensitive: bool = False) -> int:
    flags = 0 if case_sensitive else re.IGNORECASE
    return len(re.findall(rf"(?<![\w-]){re.escape(term)}(?![\w-])", text, flags))


def _names_department(dept: str, question: str) -> bool:
    """'IT' must be upper-case (so the pronoun 'it' doesn't count); longer names any case."""
    if len(dept) <= 3:
        return _count(dept, question, case_sensitive=True) > 0
    return _count(dept, question) > 0 or _count(dept.replace("_", " "), question) > 0


def route(question: str, department: Optional[str] = None) -> RouteDecision:
    depts = get_settings().departments
    if department:
        match = next((d for d in depts if d.lower() == department.lower()), None)
        if match:
            return RouteDecision(match, "explicit", {})
        logger.warning("Unknown department '%s' — searching all", department)

    scores = {d: 0 for d in depts}
    for d in depts:
        if _names_department(d, question):
            scores[d] += 3                         # department named in the question
        scores[d] += sum(_count(w, question) for w in _keywords().get(d, []))

    ranked = sorted(scores.items(), key=lambda kv: kv[1], reverse=True)
    (best, s1), (_, s2) = ranked[0], ranked[1] if len(ranked) > 1 else ("", 0)
    if (s1 >= 2 and s1 >= 2 * max(s2, 1)) or (s1 >= 1 and s2 == 0):
        return RouteDecision(best, "keywords", scores)
    return RouteDecision(None, "ambiguous", scores)