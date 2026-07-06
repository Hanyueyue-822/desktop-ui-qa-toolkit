ACTIONABLE_EVENT_KINDS = {"mouse_down", "mouse_up", "scroll", "key_down", "key_up"}


def summarize_raw_events(raw_events):
    counts = {}
    for event in raw_events:
        kind = event.get("kind", "unknown")
        counts[kind] = counts.get(kind, 0) + 1

    total = sum(counts.values())
    actionable = sum(counts.get(kind, 0) for kind in ACTIONABLE_EVENT_KINDS)
    return {
        "total": total,
        "actionable": actionable,
        "counts": counts,
    }


def format_raw_event_summary(raw_events):
    summary = summarize_raw_events(raw_events)
    counts = summary["counts"]
    parts = [
        f"raw: {summary['total']}",
        f"down/up: {counts.get('mouse_down', 0)}/{counts.get('mouse_up', 0)}",
        f"keys: {counts.get('key_down', 0)}/{counts.get('key_up', 0)}",
        f"scroll: {counts.get('scroll', 0)}",
        f"move: {counts.get('mouse_move', 0)}",
    ]
    return ", ".join(parts)
