"""Public API for the hunt package."""

from jso_hunt.apply import FillResult, detect, prepare
from jso_hunt.contacts import (
    add_contact,
    delete_contact,
    get_contact,
    link_contact,
    list_contacts,
    unlink_contact,
    update_contact,
)
from jso_hunt.followups import digest, digest_markdown, due, mark_ghosted, snooze
from jso_hunt.offers import MarketStats, compare, draft_counter, save_offer
from jso_hunt.pipeline import (
    create_application,
    delete_application,
    log,
    record_posting_closed,
    set_status,
    update_application,
)
from jso_hunt.prep import build_prep, latest_prep, list_prep
from jso_hunt.store import (
    ACTIVE,
    STATUSES,
    TERMINAL,
    WAITING_ON_THEM,
    Application,
    Contact,
    Offer,
    Prep,
    TimelineEntry,
    migrate,
)
from jso_hunt.tools import HuntContext, tools

__all__ = [
    "ACTIVE",
    "STATUSES",
    "TERMINAL",
    "WAITING_ON_THEM",
    "Application",
    "Contact",
    "FillResult",
    "HuntContext",
    "MarketStats",
    "Offer",
    "Prep",
    "TimelineEntry",
    "add_contact",
    "build_prep",
    "compare",
    "create_application",
    "delete_application",
    "delete_contact",
    "detect",
    "digest",
    "digest_markdown",
    "draft_counter",
    "due",
    "get_contact",
    "latest_prep",
    "link_contact",
    "list_contacts",
    "list_prep",
    "log",
    "mark_ghosted",
    "migrate",
    "prepare",
    "record_posting_closed",
    "save_offer",
    "set_status",
    "snooze",
    "tools",
    "unlink_contact",
    "update_application",
    "update_contact",
]
