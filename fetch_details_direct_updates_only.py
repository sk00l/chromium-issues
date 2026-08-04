#!/usr/bin/env python3
from __future__ import annotations

import argparse
import asyncio
import json
import os
import random
import sqlite3
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
DB = DATA / "issues.db"
RAW = DATA / "direct-raw"
BY_CLASS = DATA / "by-class"
STATE = DATA / "direct-fetch-state.json"

BASE_URL = "https://issues.chromium.org"
TRACKER_ID = "157"


@dataclass(frozen=True)
class IssueRecord:
    issue_id: int
    title: str | None
    classes: tuple[str, ...]


def log(message: str, *, error: bool = False) -> None:
    timestamp = time.strftime("%Y-%m-%d %H:%M:%S")
    stream = sys.stderr if error else sys.stdout
    print(f"[{timestamp}] {message}", file=stream, flush=True)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", type=Path, default=DB)
    parser.add_argument("--ids-file", type=Path)
    parser.add_argument("--class-name", action="append", default=[])
    parser.add_argument("--limit", type=int)
    parser.add_argument("--concurrency", type=int, default=8)
    parser.add_argument("--delay", type=float, default=0.2)
    parser.add_argument("--retries", type=int, default=5)
    parser.add_argument("--timeout", type=float, default=30.0)
    parser.add_argument("--connect-timeout", type=float, default=15.0)
    parser.add_argument("--updates-limit", type=int, default=1100)
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--include-issue-endpoint", action="store_true", help="Also fetch GET /action/issues/<id>; disabled by default because the updates endpoint is sufficient.")
    parser.add_argument("--only-missing", action="store_true")
    parser.add_argument("--cookie-env", default="CHROMIUM_COOKIE")
    parser.add_argument("--xsrf-env", default="CHROMIUM_XSRF")
    parser.add_argument("--verbose", action="store_true")
    parser.add_argument("--heartbeat", type=float, default=10.0)
    parser.add_argument(
        "--user-agent",
        default=(
            "Mozilla/5.0 (X11; Linux x86_64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/150 Safari/537.36"
        ),
    )
    return parser.parse_args()


def load_ids_db(db_path: Path, class_names: list[str]) -> list[IssueRecord]:
    con = sqlite3.connect(db_path)
    try:
        rows = con.execute(
            "SELECT id, title, query_names FROM issues ORDER BY id"
        ).fetchall()
    finally:
        con.close()

    wanted = set(class_names)
    records: list[IssueRecord] = []

    for issue_id, title, query_names in rows:
        try:
            classes = tuple(json.loads(query_names or "[]"))
        except Exception:
            classes = tuple()

        if wanted and not wanted.intersection(classes):
            continue

        records.append(IssueRecord(int(issue_id), title, classes))

    return records


def atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(text, encoding="utf-8")
    temp.replace(path)


def issue_dir(issue_id: int) -> Path:
    return RAW / str(issue_id)


def is_complete(issue_id: int) -> bool:
    d = issue_dir(issue_id)
    return (
        (d / "updates.json").exists()
        and (d / "manifest.json").exists()
    )


def build_headers(cookie: str, xsrf: str, user_agent: str) -> dict[str, str]:
    return {
        "accept": "application/json, text/plain, */*",
        "accept-language": "en-US,en;q=0.9",
        "cache-control": "no-cache",
        "content-type": "application/json",
        "cookie": cookie,
        "origin": BASE_URL,
        "pragma": "no-cache",
        "referer": f"{BASE_URL}/",
        "user-agent": user_agent,
        "x-xsrf-token": xsrf,
    }


async def request_with_retry(
    client: httpx.AsyncClient,
    semaphore: asyncio.Semaphore,
    method: str,
    url: str,
    *,
    content: str | None,
    retries: int,
    delay: float,
    verbose: bool,
    issue_id: int,
    kind: str,
) -> httpx.Response:
    retryable = {408, 425, 429, 500, 502, 503, 504}

    for attempt in range(retries + 1):
        started = time.monotonic()

        if verbose:
            log(
                f"[{issue_id}] {kind}: starting {method} {url} "
                f"(attempt {attempt + 1}/{retries + 1})"
            )

        try:
            async with semaphore:
                response = await client.request(
                    method,
                    url,
                    content=content,
                )

            elapsed = time.monotonic() - started
            log(
                f"[{issue_id}] {kind}: HTTP {response.status_code} "
                f"in {elapsed:.2f}s, {len(response.content)} bytes"
            )

            if response.status_code in {401, 403}:
                preview = response.text[:300].replace("\n", " ")
                raise RuntimeError(
                    f"authentication failed: HTTP {response.status_code}; "
                    f"response={preview!r}"
                )

            if response.status_code in retryable:
                raise httpx.HTTPStatusError(
                    f"retryable status {response.status_code}",
                    request=response.request,
                    response=response,
                )

            response.raise_for_status()

            if delay:
                await asyncio.sleep(delay)

            return response

        except Exception as exc:
            elapsed = time.monotonic() - started
            log(
                f"[{issue_id}] {kind}: attempt failed after {elapsed:.2f}s: "
                f"{type(exc).__name__}: {exc}",
                error=True,
            )

            if isinstance(exc, RuntimeError):
                raise

            if attempt >= retries:
                raise

            retry_after = None
            if isinstance(exc, httpx.HTTPStatusError):
                value = exc.response.headers.get("retry-after")
                if value:
                    try:
                        retry_after = float(value)
                    except ValueError:
                        pass

            backoff = (
                retry_after
                if retry_after is not None
                else min(30.0, 2 ** attempt + random.random())
            )
            log(f"[{issue_id}] {kind}: retrying in {backoff:.1f}s")
            await asyncio.sleep(backoff)

    raise RuntimeError("unreachable")


def write_class_refs(record: IssueRecord) -> None:
    for class_name in record.classes or ("unclassified",):
        directory = BY_CLASS / class_name
        directory.mkdir(parents=True, exist_ok=True)

        atomic_write(
            directory / f"{record.issue_id}.json",
            json.dumps(
                {
                    "id": record.issue_id,
                    "title": record.title,
                    "class": class_name,
                    "raw_directory": str(
                        issue_dir(record.issue_id).relative_to(ROOT)
                    ),
                    "issue_url": (
                        f"https://issues.chromium.org/issues/{record.issue_id}"
                    ),
                },
                indent=2,
                ensure_ascii=False,
            ),
        )


async def fetch_one(
    client: httpx.AsyncClient,
    semaphore: asyncio.Semaphore,
    record: IssueRecord,
    args: argparse.Namespace,
    counters: dict[str, int],
) -> tuple[int, bool, str | None]:
    issue_id = record.issue_id
    directory = issue_dir(issue_id)
    directory.mkdir(parents=True, exist_ok=True)

    issue_path = directory / "issue.json"
    updates_path = directory / "updates.json"
    manifest_path = directory / "manifest.json"

    log(
        f"[{issue_id}] queued; "
        f"issue_exists={issue_path.exists()} "
        f"updates_exists={updates_path.exists()}"
    )

    counters["active"] += 1

    try:
        if args.include_issue_endpoint:
            if args.force or not issue_path.exists():
                response = await request_with_retry(
                    client,
                    semaphore,
                    "GET",
                    f"/action/issues/{issue_id}?currentTrackerId={TRACKER_ID}",
                    content=None,
                    retries=args.retries,
                    delay=args.delay,
                    verbose=args.verbose,
                    issue_id=issue_id,
                    kind="issue",
                )
                atomic_write(issue_path, response.text)
                log(f"[{issue_id}] issue.json written")
            else:
                log(f"[{issue_id}] issue.json already exists; skipping")

        if args.force or not updates_path.exists():
            payload = json.dumps(
                [issue_id, "ASC", args.updates_limit, None, 2],
                separators=(",", ":"),
            )
            response = await request_with_retry(
                client,
                semaphore,
                "POST",
                (
                    f"/action/issues/{issue_id}/updates"
                    f"?currentTrackerId={TRACKER_ID}"
                ),
                content=payload,
                retries=args.retries,
                delay=args.delay,
                verbose=args.verbose,
                issue_id=issue_id,
                kind="updates",
            )
            atomic_write(updates_path, response.text)
            log(f"[{issue_id}] updates.json written")
        else:
            log(f"[{issue_id}] updates.json already exists; skipping")

        atomic_write(
            manifest_path,
            json.dumps(
                {
                    "id": issue_id,
                    "title": record.title,
                    "classes": list(record.classes),
                    "source_url": (
                        f"https://issues.chromium.org/issues/{issue_id}"
                    ),
                    "files": {
                        "updates": "updates.json",
                        **(
                            {"issue": "issue.json"}
                            if args.include_issue_endpoint
                            else {}
                        ),
                    },
                    "fetched_at": int(time.time()),
                    "tracker_id": TRACKER_ID,
                    "updates_request": [
                        issue_id,
                        "ASC",
                        args.updates_limit,
                        None,
                        2,
                    ],
                },
                indent=2,
                ensure_ascii=False,
            ),
        )

        write_class_refs(record)
        counters["completed"] += 1
        return issue_id, True, None

    except Exception as exc:
        counters["failed"] += 1
        return issue_id, False, f"{type(exc).__name__}: {exc}"

    finally:
        counters["active"] -= 1


async def heartbeat(
    counters: dict[str, int],
    total: int,
    interval: float,
    stop_event: asyncio.Event,
) -> None:
    while not stop_event.is_set():
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=interval)
        except asyncio.TimeoutError:
            log(
                "HEARTBEAT "
                f"completed={counters['completed']}/{total} "
                f"failed={counters['failed']} "
                f"active={counters['active']} "
                f"queued={max(0, total - counters['completed'] - counters['failed'] - counters['active'])}"
            )


async def auth_probe(
    client: httpx.AsyncClient,
    timeout: float,
) -> None:
    issue_id = 40057597
    payload = json.dumps(
        [issue_id, "ASC", 5, None, 2],
        separators=(",", ":"),
    )

    log("Running updates-endpoint authentication/API probe...")
    started = time.monotonic()

    response = await client.post(
        f"/action/issues/{issue_id}/updates?currentTrackerId={TRACKER_ID}",
        content=payload,
    )

    elapsed = time.monotonic() - started
    preview = response.text[:300].replace("\n", " ")
    log(
        f"Probe returned HTTP {response.status_code} in {elapsed:.2f}s, "
        f"{len(response.content)} bytes; preview={preview!r}"
    )

    if response.status_code in {401, 403}:
        raise RuntimeError(
            f"Authentication probe failed: HTTP {response.status_code}; "
            f"{preview!r}"
        )

    if response.status_code >= 400:
        raise RuntimeError(
            f"Updates API probe failed: HTTP {response.status_code}; "
            f"{preview!r}"
        )

    log("Updates API probe succeeded.")


async def async_main(args: argparse.Namespace) -> int:
    cookie = os.environ.get(args.cookie_env)
    xsrf = os.environ.get(args.xsrf_env)

    if not cookie:
        log(f"Missing environment variable: {args.cookie_env}", error=True)
        return 2

    if not xsrf:
        log(f"Missing environment variable: {args.xsrf_env}", error=True)
        return 2

    records = load_ids_db(args.db, args.class_name)
    records = list({r.issue_id: r for r in records}.values())

    if args.only_missing:
        records = [r for r in records if not is_complete(r.issue_id)]

    if args.limit is not None:
        records = records[: args.limit]

    if not records:
        log("No issue IDs selected.")
        return 0

    RAW.mkdir(parents=True, exist_ok=True)
    BY_CLASS.mkdir(parents=True, exist_ok=True)

    log(f"Selected issues: {len(records)}")
    log(f"Concurrency: {args.concurrency}")
    log(f"Output: {RAW}")
    log(f"Timeout: connect={args.connect_timeout}s total={args.timeout}s")
    log(f"Cookie length: {len(cookie)} characters")
    log(f"XSRF length: {len(xsrf)} characters")

    headers = build_headers(cookie, xsrf, args.user_agent)
    limits = httpx.Limits(
        max_connections=max(args.concurrency, 1),
        max_keepalive_connections=max(args.concurrency, 1),
    )
    timeout = httpx.Timeout(
        timeout=args.timeout,
        connect=args.connect_timeout,
        read=args.timeout,
        write=args.timeout,
        pool=args.timeout,
    )

    counters = {"completed": 0, "failed": 0, "active": 0}
    stop_event = asyncio.Event()

    async with httpx.AsyncClient(
        base_url=BASE_URL,
        headers=headers,
        timeout=timeout,
        limits=limits,
        follow_redirects=True,
        http2=True,
    ) as client:
        await auth_probe(client, args.timeout)

        heartbeat_task = asyncio.create_task(
            heartbeat(counters, len(records), args.heartbeat, stop_event)
        )

        try:
            semaphore = asyncio.Semaphore(max(args.concurrency, 1))
            tasks = [
                asyncio.create_task(
                    fetch_one(client, semaphore, record, args, counters)
                )
                for record in records
            ]

            finished = 0
            for future in asyncio.as_completed(tasks):
                issue_id, ok, error = await future
                finished += 1

                if ok:
                    log(f"[{finished}/{len(records)}] COMPLETE {issue_id}")
                else:
                    log(
                        f"[{finished}/{len(records)}] ERROR {issue_id}: {error}",
                        error=True,
                    )

        finally:
            stop_event.set()
            await heartbeat_task

    log(
        f"Finished. completed={counters['completed']} "
        f"failed={counters['failed']}"
    )
    return 1 if counters["failed"] else 0


def main() -> int:
    return asyncio.run(async_main(parse_args()))


if __name__ == "__main__":
    raise SystemExit(main())
