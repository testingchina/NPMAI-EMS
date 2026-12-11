"""
Decides whether a push notification is worth sending, based on what this
joint's notification history already says (notification_history is the one
source of truth - there is no separate "last severity" table to drift out of
sync with it).

The rule: push when this severity has NOT yet been successfully pushed for
this joint during its current run at that severity. That means:
  - first alert ever for the joint            -> push
  - severity changed (any direction)           -> push
  - same severity again, already delivered     -> no push (the dedup case)
  - same severity again but every earlier push
    attempt failed (FCM outage, no devices
    registered yet)                            -> push again, so an alert
    is never silently lost
  - joint recovered, then got bad again        -> push (the run was broken
    by the in-between rows with a different severity)

"Run" = everything after this joint's most recent history row whose severity
is different from the current one.
"""
from typing import Optional

import asyncpg


async def is_severity_change(
    pool: asyncpg.Pool,
    panel_id: Optional[str],
    breaker_id: Optional[str],
    severity: str,
    building_id: Optional[str] = None,
) -> bool:
    """
    True = this severity has not been delivered yet for this joint, so a push
    is warranted. panel_id/breaker_id are None for building-wide audit
    results; those are scoped by building_id instead (pass it).
    """
    already_delivered = await pool.fetchval(
        """
        SELECT EXISTS (
            SELECT 1
            FROM notification_history h
            WHERE h.panel_id   IS NOT DISTINCT FROM $1
              AND h.breaker_id IS NOT DISTINCT FROM $2
              AND ($4::text IS NULL OR h.building_id = $4)
              AND h.severity = $3
              AND h.push_sent
              AND h.ts > COALESCE(
                    (SELECT max(o.ts)
                       FROM notification_history o
                      WHERE o.panel_id   IS NOT DISTINCT FROM $1
                        AND o.breaker_id IS NOT DISTINCT FROM $2
                        AND ($4::text IS NULL OR o.building_id = $4)
                        AND o.severity <> $3),
                    '-infinity'::timestamptz)
        )
        """,
        panel_id, breaker_id, severity, building_id,
    )
    return not already_delivered
