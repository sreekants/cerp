"""Write docs/webos/lang/lang.md from lang.en.s3db, the authority for webos enumerations.

lang.en.s3db holds the option lists the webos web UI shows for status, priority, type and similar columns.
The schema documents in docs/webos/<module>/ must match it. Run this after lang.en.s3db changes:

    uv run python scripts/lang_reference.py <path-to-lang.en.s3db> [docs/webos/lang/lang.md]

The database is opened read-only. COLUMNS below records which list each database column uses and the
evidence; extend it when a mapping is confirmed.
"""

from __future__ import annotations

import sqlite3
import sys
from collections import defaultdict
from contextlib import closing
from pathlib import Path

# (module.table.column, resource, evidence)
COLUMNS = [
    ("im.tickets.status", "OPTIONS.TICKET.STATUS", "ticket screens; live data 1000/5000"),
    ("im.tickets.type", "OPTIONS.TICKET.TYPE", "ticket screens; live data 100/200"),
    ("im.tickets.priority", "OPTIONS.PRIORITY", "ticket screens; live data 5/9"),
    (
        "im.tickets.severity",
        "OPTIONS.TICKET.SEVERITY",
        "ticket edit dialog; live data also holds 400/500 (see im.md §3.4)",
    ),
    ("im.tickets.reproducible", "OPTIONS.TICKET.REPRODUCIBLE", "ticket screens; live data 100"),
    (
        "im.ticket_links.link_type",
        "OPTIONS.TICKET.LINKAGE",
        "only link vocabulary; no screen found using it; live data 1",
    ),
    (
        "im.released_products.status",
        "OPTIONS.SERVICE.PRODUCT_STATUS",
        "released-product screens; live data 100",
    ),
    (
        "pm.projects.stage",
        "OPTIONS.PROJECT.STATUS",
        "named in LogBuilder.cpp; project screens; live data 100000-900000",
    ),
    ("pm.project_activities.status", "OPTIONS.TASK.STATUS", "activity screens; live data 10000/70000"),
    ("pm.todo_lists.status", "OPTIONS.TASK.STATUS", "task-list screens; live data 10000-70000"),
    (
        "pm.todo_list_items.status",
        "OPTIONS.TASK.STATUS",
        "same ladder as task lists; live data 10000/20000/70000",
    ),
    ("pm.milestones.status", "OPTIONS.TASK.STATUS", "live data 10000/70000"),
    ("pm.todo_lists.priority", "OPTIONS.PRIORITY", "task-list screens; live data 1/5/7/9 (and 8)"),
    ("dms.resources.type", "OPTIONS.REFERENCE.TYPE", "resource screens; live data 1000/2106/2201"),
    ("dms.resources.status", "OPTIONS.PROJECT.STATUS", "resource screens; live data 100000/600000"),
    ("dms.notes.status", "OPTIONS.PROJECT.STATUS", "same template as resources; live data 100000"),
    ("dms.feeds.type", "OPTIONS.FEED.TYPE", "feed screens; live data 1/2 is not in the list"),
    (
        "personal.personal_waitings.category",
        "OPTIONS.WAITING_LIST",
        "waiting-for screens; live data also has REMINDER keys",
    ),
    ("personal.personal_maybes.category", "OPTIONS.REMINDER", "maybe screens; live data matches"),
    (
        "crm.opportunities.sales_stage",
        "OPTION.OPPORTUNITY.TYPE",
        "named in LogBuilder.cpp; live data 100000-910000",
    ),
    ("crm.opportunities.priority", "OPTIONS.OPPORTUNITY.PRIORITY", "opportunity screens; live data 5/7/9"),
    ("crm.opportunities.source", "OPTIONS.OPPORTUNITY.SOURCE", "opportunity and lead screens; live data 100"),
    ("crm.leads.source", "OPTIONS.OPPORTUNITY.SOURCE", "lead screens"),
    ("crm.activities.type", "OPTION.ACTIVITY.TYPE", "activity screens; live data 1-4"),
    ("crm.activities.priority", "OPTIONS.ACTIVITY.PRIORITY", "activity screens; live data 200"),
    ("crm.activities.status", "OPTIONS.TASK.STATUS", "activity screens; live data 10000/70000"),
    ("crm.opportunity_reminders.status", "OPTIONS.TASK.STATUS", "live data 10000/20000/70000"),
    ("crm.accounts.type", "OPTIONS.BUSINESS.TYPE", "account and lead screens; live data 1-6 (0 = unset)"),
    ("crm.accounts.status", "OPTIONS.ACTIVE", "account screens; live data 1000/5000 (also 100, 0)"),
    ("crm.contacts.status", "OPTIONS.ACTIVE", "contact screens; live data 1000/5000 (also 10000)"),
]


def load(path: Path) -> dict[str, list[str]]:
    with closing(sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)) as con:
        rows = con.execute(
            "SELECT res_id, value FROM string_resources "
            "WHERE res_type = 'OPTIONS' OR res_id LIKE 'OPTION.%' OR res_id LIKE 'OPTIONS.%' ORDER BY id"
        ).fetchall()
    out: dict[str, list[str]] = defaultdict(list)
    for rid, value in rows:
        if value not in out[rid]:
            out[rid].append(value)
    return out


def table(value: str) -> list[str]:
    if "=" not in value:
        return [f"Label only: {value}"]
    lines = ["| Code | Label |", "|---|---|"]
    for item in value.split(","):
        code, _, label = item.partition("=")
        lines.append(f"| `{code.strip()}` | {label.strip().replace('&amp;', '&')} |")
    return lines


def render(src: Path, lists: dict[str, list[str]]) -> str:
    used = {r for _, r, _ in COLUMNS}
    out = [
        "# `lang.en.s3db` — webos enumerations (authority)",
        "",
        "Generated by `scripts/lang_reference.py`; do not edit by hand.",
        "",
        f"**Source:** `{src.name}` (`string_resources`, option lists). This database is the **authority** "
        "for every status, type, priority and similar code: the web UI shows these labels, so the module "
        "documents in `docs/webos/<module>/` must match it. Where stored data disagrees with a list, the "
        "data is wrong, not the list. Each list appears twice in the source with identical values unless "
        "noted.",
        "",
        "## Columns and the lists they use",
        "",
        "| Column | List | Evidence |",
        "|---|---|---|",
        *[f"| `{c}` | `{r}` | {e} |" for c, r, e in COLUMNS],
        "",
        "## All option lists",
        "",
    ]
    for rid in sorted(lists):
        if ".FARM_ACTIVITY." in rid:
            continue
        mark = " (used above)" if rid in used else ""
        out += [f"### `{rid}`{mark}", ""]
        values = lists[rid]
        if len(values) > 1:
            out += ["The two copies differ; both are shown.", ""]
        for v in values:
            out += [*table(v), ""]
    farm = sorted(r for r in lists if ".FARM_ACTIVITY." in r)
    if farm:
        out += ["## Agriculture lists (not used by cerp)", "", ", ".join(f"`{r}`" for r in farm), ""]
    return "\n".join(out)


def main() -> int:
    if len(sys.argv) < 2:  # noqa: PLR2004
        print(__doc__)
        return 2
    src = Path(sys.argv[1])
    dst = Path(sys.argv[2]) if len(sys.argv) > 2 else Path("docs/webos/lang/lang.md")  # noqa: PLR2004
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(render(src, load(src)), encoding="utf-8", newline="\n")
    print(f"wrote {dst}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
