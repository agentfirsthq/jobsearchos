"""Public API of the jso_match package."""

from jso_match.evaluate import EvaluateStats, evaluate, evaluate_many, set_verdict
from jso_match.render import typst_available
from jso_match.schema import migrate
from jso_match.store import (
    Document,
    Match,
    Reasons,
    Verdict,
    get_document,
    get_match,
    list_documents,
    list_matches,
    matched_job_ids,
)
from jso_match.tailor import save_edit, tailor

__all__ = [
    "Document",
    "EvaluateStats",
    "Match",
    "Reasons",
    "Verdict",
    "evaluate",
    "evaluate_many",
    "get_document",
    "get_match",
    "list_documents",
    "list_matches",
    "matched_job_ids",
    "migrate",
    "save_edit",
    "set_verdict",
    "tailor",
    "typst_available",
]
