from __future__ import annotations

import html
import json
import re
from dataclasses import dataclass, asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

TYPE_MAP = {1: "Bug", 2: "Feature Request", 3: "Customer Issue", 6: "Vulnerability"}
PRIORITY_MAP = {1: "P0", 2: "P1", 3: "P2", 4: "P3", 5: "P4"}
SEVERITY_MAP = {1: "S0", 2: "S1", 3: "S2", 4: "S3", 5: "S4"}
STATUS_MAP = {
    1: "New", 2: "Assigned", 3: "Accepted", 4: "Fixed", 5: "Verified",
    6: "Duplicate", 7: "Inactive", 8: "Infeasible", 9: "Intended Behavior",
    10: "Not Reproducible", 11: "Obsolete",
}
EMPTY_MIGRATION = "[Empty comment from Monorail migration]"
FIELD_LABELS = {
    "component_id": "Component ID", "type": "Type", "status": "Status",
    "priority": "Priority", "severity": "Severity", "title": "Title",
    "reporter": "Reporter", "assignee": "Assignee", "ccs": "CC",
    "hotlist_ids": "Hotlists", "blocked_by_issue_ids": "Blocked by",
    "blocking_issue_ids": "Blocking", "custom_fields": "Custom fields",
    "access_limit": "Access", "in_prod": "In production",
}
URL_RE = re.compile(r"https?://[^\s<>()\]]+")


def strip_xssi(text: str) -> str:
    text = text.lstrip("\ufeff")
    if text.startswith(")]}'"):
        text = text[4:]
        text = text.lstrip("\r\n")
    return text


def load_proto_json(path: Path) -> Any:
    return json.loads(strip_xssi(path.read_text(encoding="utf-8")))


def user_name(value: Any) -> str | None:
    if not isinstance(value, list):
        return None
    # User usually looks like [id-or-null, display/email, type, groups].
    for index in (1, 0):
        if index < len(value) and isinstance(value[index], str) and value[index].strip():
            return value[index].strip()
    return None


def timestamp_value(value: Any) -> int | None:
    if isinstance(value, list) and value and isinstance(value[0], int):
        return value[0]
    if isinstance(value, int):
        return value
    return None


def iso_time(epoch: int | None) -> str | None:
    if not epoch:
        return None
    try:
        return datetime.fromtimestamp(epoch, timezone.utc).isoformat()
    except Exception:
        return None


def flatten_scalars(value: Any) -> list[Any]:
    out: list[Any] = []
    if isinstance(value, list):
        for item in value:
            out.extend(flatten_scalars(item))
    elif isinstance(value, dict):
        for item in value.values():
            out.extend(flatten_scalars(item))
    elif value is not None:
        out.append(value)
    return out


def decode_typed(value: Any, field: str | None = None) -> Any:
    """Decode common JSON-protobuf wrappers, retaining unknown structures."""
    if value is None:
        return None

    if isinstance(value, list):
        # Wrapper: [null, ["type.googleapis.com/...", payload]]
        if len(value) == 2 and value[0] is None and isinstance(value[1], list):
            return decode_typed(value[1], field)

        # Any: ["type.googleapis.com/google.protobuf.XValue", payload]
        if len(value) == 2 and isinstance(value[0], str) and value[0].startswith("type.googleapis.com/"):
            type_name = value[0].rsplit("/", 1)[-1]
            payload = value[1]
            scalars = flatten_scalars(payload)

            if type_name.endswith("User"):
                return user_name(payload) or scalars
            if type_name.endswith("BoolValue"):
                return bool(scalars[0]) if scalars else False
            if type_name.endswith(("Int32Value", "Int64Value")):
                raw = scalars[0] if scalars else None
                if isinstance(raw, int):
                    if field == "type": return TYPE_MAP.get(raw, raw)
                    if field == "priority": return PRIORITY_MAP.get(raw, raw)
                    if field == "severity": return SEVERITY_MAP.get(raw, raw)
                    if field == "status": return STATUS_MAP.get(raw, raw)
                return raw
            if type_name.endswith("StringValue"):
                return scalars[0] if scalars else ""
            if type_name.endswith("CustomFieldValue"):
                # Last string is normally the human-readable display value.
                strings = [x for x in scalars if isinstance(x, str)]
                return strings[-1] if strings else scalars
            if type_name.endswith("IssueAccessLimit"):
                return scalars
            return {"type": type_name, "value": decode_typed(payload, field)}

        return [decode_typed(x, field) for x in value]

    if isinstance(value, dict):
        return {str(k): decode_typed(v, field) for k, v in value.items()}

    return value


def simplify(value: Any) -> Any:
    if isinstance(value, list):
        clean = [simplify(x) for x in value]
        clean = [x for x in clean if x not in (None, [], {}, "")]
        if len(clean) == 1:
            return clean[0]
        return clean
    if isinstance(value, dict):
        return {k: simplify(v) for k, v in value.items() if v not in (None, [], {}, "")}
    return value


def parse_change(change: Any) -> dict[str, Any] | None:
    if not isinstance(change, list) or not change or not isinstance(change[0], str):
        return None
    field = change[0]
    payload = change[2] if len(change) > 2 else None

    old = new = None
    if isinstance(payload, list) and len(payload) == 2:
        # A two-element payload is often [old, new], but wrappers also use
        # [null, typed-any]. Distinguish by looking at the second element.
        if payload[0] is None and isinstance(payload[1], list) and payload[1] and isinstance(payload[1][0], str) and payload[1][0].startswith("type.googleapis.com/"):
            new = decode_typed(payload, field)
        else:
            old = decode_typed(payload[0], field)
            new = decode_typed(payload[1], field)
    else:
        new = decode_typed(payload, field)

    # Repeated-field changes are sometimes stored in change[3].
    if new is None and len(change) > 3 and change[3] is not None:
        new = decode_typed(change[3], field)

    return {
        "field": field,
        "label": FIELD_LABELS.get(field, field.replace("_", " ").title()),
        "old": simplify(old),
        "new": simplify(new),
        "raw": change,
    }


def html_to_plain(value: str) -> str:
    value = re.sub(r"<br\s*/?>", "\n", value, flags=re.I)
    value = re.sub(r"</p\s*>", "\n\n", value, flags=re.I)
    value = re.sub(r"</li\s*>", "\n", value, flags=re.I)
    value = re.sub(r"<[^>]+>", "", value)
    return html.unescape(value).strip()


def extract_html(comment: Any) -> str | None:
    if not isinstance(comment, list) or len(comment) <= 15:
        return None
    candidate = comment[15]
    # Find the longest HTML-looking string in the subtree.
    strings = [x for x in flatten_scalars(candidate) if isinstance(x, str)]
    htmls = [x for x in strings if "<" in x and ">" in x]
    return max(htmls, key=len) if htmls else None


def parse_comment(comment: Any) -> dict[str, Any] | None:
    if not isinstance(comment, list):
        return None
    text = comment[0] if len(comment) > 0 and isinstance(comment[0], str) else None
    author = user_name(comment[2]) if len(comment) > 2 else None
    epoch = timestamp_value(comment[3]) if len(comment) > 3 else None
    issue_id = comment[5] if len(comment) > 5 and isinstance(comment[5], int) else None
    number = comment[6] if len(comment) > 6 and isinstance(comment[6], int) else None
    kind = comment[8] if len(comment) > 8 and isinstance(comment[8], int) else None
    rich_html = extract_html(comment)

    if not text and rich_html:
        text = html_to_plain(rich_html)

    attachments = []
    if len(comment) > 4 and isinstance(comment[4], list):
        attachments = simplify(decode_typed(comment[4])) or []
        if not isinstance(attachments, list):
            attachments = [attachments]

    return {
        "number": number,
        "author": author,
        "timestamp": epoch,
        "timestamp_iso": iso_time(epoch),
        "text": text,
        "html": rich_html,
        "issue_id": issue_id,
        "kind": kind,
        "attachments": attachments,
        "is_empty_migration": text == EMPTY_MIGRATION,
        "urls": URL_RE.findall(text or ""),
        "raw": comment,
    }


def parse_update(update: Any) -> dict[str, Any] | None:
    if not isinstance(update, list):
        return None
    actor = user_name(update[0]) if len(update) > 0 else None
    epoch = timestamp_value(update[1]) if len(update) > 1 else None
    comment = parse_comment(update[2]) if len(update) > 2 else None
    sequence = update[3] if len(update) > 3 and isinstance(update[3], int) else None
    changes_raw = update[5] if len(update) > 5 and isinstance(update[5], list) else []
    issue_id = update[9] if len(update) > 9 and isinstance(update[9], int) else None
    changes = [x for x in (parse_change(c) for c in changes_raw) if x]

    return {
        "sequence": sequence,
        "actor": actor or (comment or {}).get("author"),
        "timestamp": epoch or (comment or {}).get("timestamp"),
        "timestamp_iso": iso_time(epoch or (comment or {}).get("timestamp")),
        "comment": comment,
        "changes": changes,
        "issue_id": issue_id or (comment or {}).get("issue_id"),
        "raw": update,
    }


def timeline_from_response(data: Any) -> tuple[list[Any], dict[str, Any]]:
    # Expected envelope:
    # [["b.ListIssueUpdatesResponse", [timeline, continuation, count]]]
    if not isinstance(data, list) or not data:
        raise ValueError("Top-level response is not a non-empty list")
    envelope = data[0]
    if not isinstance(envelope, list) or len(envelope) < 2:
        raise ValueError("Unexpected response envelope")
    body = envelope[1]
    if not isinstance(body, list) or not body:
        raise ValueError("Unexpected ListIssueUpdatesResponse body")
    timeline = body[0] if isinstance(body[0], list) else []
    return timeline, {
        "message_type": envelope[0],
        "continuation": body[1] if len(body) > 1 else None,
        "reported_count": body[2] if len(body) > 2 else None,
    }


def parse_updates_file(path: Path, db_metadata: dict[str, Any] | None = None) -> dict[str, Any]:
    data = load_proto_json(path)
    raw_timeline, response_meta = timeline_from_response(data)
    updates = [x for x in (parse_update(u) for u in raw_timeline) if x]

    issue_id = next((u["issue_id"] for u in updates if u.get("issue_id")), None)
    initial_changes = updates[0]["changes"] if updates else []
    initial = {c["field"]: c["new"] for c in initial_changes if c.get("new") is not None}

    current: dict[str, Any] = dict(initial)
    for update in updates:
        for change in update["changes"]:
            if change.get("new") is not None:
                current[change["field"]] = change["new"]

    db_metadata = db_metadata or {}
    title = db_metadata.get("title") or current.get("title") or initial.get("title")
    description = None
    for update in updates:
        comment = update.get("comment")
        if comment and comment.get("number") == 1 and comment.get("text"):
            description = comment["text"]
            break
    if description is None:
        for update in updates:
            comment = update.get("comment")
            if comment and comment.get("text") and not comment.get("is_empty_migration"):
                description = comment["text"]
                break

    meaningful = [
        u for u in updates
        if (u.get("comment") and u["comment"].get("text") and not u["comment"].get("is_empty_migration"))
        or u.get("changes")
    ]

    return {
        "schema_version": 1,
        "id": issue_id or db_metadata.get("id"),
        "title": title,
        "url": f"https://issues.chromium.org/issues/{issue_id or db_metadata.get('id')}",
        "issue_type": db_metadata.get("issue_type") or current.get("type"),
        "priority": db_metadata.get("priority") or current.get("priority"),
        "severity": current.get("severity"),
        "status": db_metadata.get("status") or current.get("status"),
        "component_id": current.get("component_id"),
        "reporter": current.get("reporter"),
        "assignee": current.get("assignee"),
        "classes": db_metadata.get("classes", []),
        "description": description,
        "created_at": updates[0]["timestamp_iso"] if updates else None,
        "modified_at": updates[-1]["timestamp_iso"] if updates else None,
        "update_count": len(updates),
        "meaningful_update_count": len(meaningful),
        "response": response_meta,
        "current_fields": current,
        "initial_fields": initial,
        "updates": updates,
        "raw_source": str(path),
    }
