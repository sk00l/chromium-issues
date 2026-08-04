#!/usr/bin/env python3
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import re
import sqlite3
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable
from urllib.parse import quote

from playwright.async_api import async_playwright, Page, Response

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
RAW = DATA / "raw"
DB = DATA / "issues.db"
PROFILE = DATA / "chrome-profile"

DATA.mkdir(exist_ok=True)
RAW.mkdir(parents=True, exist_ok=True)
PROFILE.mkdir(parents=True, exist_ok=True)

# Every built-in query is:
#   1. title-scoped for relevance
#   2. restricted to type:vulnerability
#   3. restricted to status:fixed
#
# This keeps the initial corpus small and high-signal.
DEFAULT_QUERIES = [
    (
        "origin-and-site-boundaries",
        """
        (
          title:"cross-origin"
          OR title:"same-origin"
          OR title:"cross-site"
          OR title:"same-site"
          OR title:"origin check"
          OR title:"origin validation"
          OR title:"origin spoof"
          OR title:"origin leak"
        )
        type:vulnerability
        status:fixed
        """,
    ),
    (
        "cors-and-redirects",
        """
        (
          title:CORS
          OR title:preflight
          OR title:"cross-origin redirect"
          OR title:"redirect origin"
          OR title:"redirect bypass"
          OR title:"redirect leak"
          OR title:"Access-Control-Allow-Origin"
        )
        type:vulnerability
        status:fixed
        """,
    ),
    (
        "fetch-metadata",
        """
        (
          title:"Sec-Fetch-Site"
          OR title:"Sec-Fetch-Mode"
          OR title:"Sec-Fetch-Dest"
          OR title:"Sec-Fetch-User"
          OR title:"Fetch Metadata"
          OR title:"request initiator"
        )
        type:vulnerability
        status:fixed
        """,
    ),
    (
        "service-workers",
        """
        (
          title:"service worker"
          OR title:ServiceWorker
          OR title:FetchEvent
          OR title:respondWith
          OR title:"navigation preload"
        )
        type:vulnerability
        status:fixed
        """,
    ),
    (
        "navigation-and-frame-trees",
        """
        (
          title:navigation
          OR title:"frame tree"
          OR title:RenderFrameHost
          OR title:NavigationRequest
          OR title:opener
          OR title:"frame desynchronization"
        )
        type:vulnerability
        status:fixed
        """,
    ),
    (
        "iframes-and-sandboxing",
        """
        (
          title:iframe
          OR title:sandboxed
          OR title:"sandbox bypass"
          OR title:"sandbox escape"
          OR title:"fenced frame"
          OR title:FencedFrame
        )
        type:vulnerability
        status:fixed
        """,
    ),
    (
        "csp-and-trusted-types",
        """
        (
          title:CSP
          OR title:"Content Security Policy"
          OR title:"Trusted Types"
          OR title:sanitizer
          OR title:setHTML
          OR title:"script policy"
        )
        type:vulnerability
        status:fixed
        """,
    ),
    (
        "url-schemes",
        """
        (
          title:"blob:"
          OR title:"data:"
          OR title:"filesystem:"
          OR title:"javascript:"
          OR title:"chrome:"
          OR title:"view-source:"
          OR title:"URL scheme"
        )
        type:vulnerability
        status:fixed
        """,
    ),
    (
        "cookies-and-storage",
        """
        (
          title:cookie
          OR title:SameSite
          OR title:CHIPS
          OR title:partitioned
          OR title:StorageAccess
          OR title:"storage access"
          OR title:localStorage
          OR title:IndexedDB
        )
        type:vulnerability
        status:fixed
        """,
    ),
    (
        "permissions-and-user-activation",
        """
        (
          title:"permission bypass"
          OR title:"permission spoof"
          OR title:"missing permission"
          OR title:"user activation"
          OR title:user-activation
          OR title:"transient activation"
          OR title:PermissionController
        )
        type:vulnerability
        status:fixed
        """,
    ),
    (
        "uxss",
        """
        (
          title:UXSS
          OR title:"universal cross-site scripting"
          OR title:"cross-site scripting"
        )
        type:vulnerability
        status:fixed
        """,
    ),
    (
        "ui-spoofing",
        """
        (
          title:"UI spoofing"
          OR title:"URL spoofing"
          OR title:"address bar"
          OR title:omnibox
          OR title:"fullscreen spoof"
          OR title:"dialog spoof"
          OR title:"content spoofing"
        )
        type:vulnerability
        status:fixed
        """,
    ),
    (
        "extensions-and-webui",
        """
        (
          title:extension
          OR title:"chrome-extension"
          OR title:WebUI
          OR title:"chrome://"
          OR title:DNR
          OR title:EventRouter
        )
        type:vulnerability
        status:fixed
        """,
    ),
    (
        "mojo-and-ipc",
        """
        (
          title:Mojo
          OR title:IPC
          OR title:"interface broker"
          OR title:"mojo interface"
          OR title:"IPC validation"
          OR title:"message validation"
        )
        type:vulnerability
        status:fixed
        """,
    ),
    (
        "site-isolation",
        """
        (
          title:"site isolation"
          OR title:CORB
          OR title:COOP
          OR title:COEP
          OR title:OOPIF
          OR title:"process lock"
          OR title:"renderer process"
        )
        type:vulnerability
        status:fixed
        """,
    ),
    (
        "memory-safety",
        """
        (
          title:"use after free"
          OR title:UAF
          OR title:"out of bounds"
          OR title:OOB
          OR title:"type confusion"
          OR title:"heap buffer overflow"
          OR title:"heap-buffer-overflow"
          OR title:"stack buffer overflow"
        )
        type:vulnerability
        status:fixed
        """,
    ),
    (
        "gpu-angle-and-dawn",
        """
        (
          title:GPU
          OR title:ANGLE
          OR title:Dawn
          OR title:WebGL
          OR title:WebGPU
          OR title:Vulkan
          OR title:Metal
          OR title:D3D11
        )
        type:vulnerability
        status:fixed
        """,
    ),
    (
        "webrtc-and-media",
        """
        (
          title:WebRTC
          OR title:MediaStream
          OR title:getUserMedia
          OR title:camera
          OR title:microphone
          OR title:"media capture"
          OR title:"audio capture"
          OR title:"video capture"
        )
        type:vulnerability
        status:fixed
        """,
    ),
    (
        "webauthn-and-credentials",
        """
        (
          title:WebAuthn
          OR title:credential
          OR title:passkey
          OR title:password
          OR title:autofill
          OR title:authenticator
        )
        type:vulnerability
        status:fixed
        """,
    ),
    (
        "android-and-webview",
        """
        (
          title:Android
          OR title:WebView
          OR title:CustomTabs
          OR title:"custom tab"
          OR title:intent
          OR title:JNI
        )
        type:vulnerability
        status:fixed
        """,
    ),
    (
        "downloads-and-filesystem-access",
        """
        (
          title:download
          OR title:FileSystemAccess
          OR title:"file system"
          OR title:"file access"
          OR title:"filesystem access"
          OR title:"save file"
        )
        type:vulnerability
        status:fixed
        """,
    ),
    (
        "network-protocols",
        """
        (
          title:HTTP2
          OR title:"HTTP/2"
          OR title:HTTP3
          OR title:"HTTP/3"
          OR title:QUIC
          OR title:DNS
          OR title:proxy
          OR title:WebSocket
          OR title:WebTransport
          OR title:"cache poisoning"
        )
        type:vulnerability
        status:fixed
        """,
    ),
    (
        "races-and-state-machines",
        """
        (
          title:race
          OR title:TOCTOU
          OR title:reentrancy
          OR title:"state machine"
          OR title:"stale state"
          OR title:desynchronization
        )
        type:vulnerability
        status:fixed
        """,
    ),
    (
        "privacy-and-information-leaks",
        """
        (
          title:"information leak"
          OR title:"data leak"
          OR title:disclosure
          OR title:privacy
          OR title:fingerprinting
          OR title:"cross-origin leak"
          OR title:"history leak"
          OR title:"password leak"
        )
        type:vulnerability
        status:fixed
        """,
    ),
]

ISSUE_ID_RE = re.compile(r"(?<!\d)(\d{7,10})(?!\d)")


def normalize_query(query: str) -> str:
    return " ".join(query.split())


def connect_db() -> sqlite3.Connection:
    con = sqlite3.connect(DB)
    con.execute("PRAGMA journal_mode=WAL")
    con.executescript(
        """
        CREATE TABLE IF NOT EXISTS issues (
          id INTEGER PRIMARY KEY,
          title TEXT,
          issue_type TEXT,
          priority TEXT,
          status TEXT,
          modified TEXT,
          query_names TEXT DEFAULT '[]',
          page_text TEXT,
          labels TEXT DEFAULT '[]',
          fetched_at INTEGER,
          source_url TEXT
        );

        CREATE TABLE IF NOT EXISTS raw_responses (
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          issue_id INTEGER,
          endpoint TEXT NOT NULL,
          path TEXT NOT NULL,
          sha256 TEXT NOT NULL,
          fetched_at INTEGER NOT NULL
        );

        CREATE VIRTUAL TABLE IF NOT EXISTS issue_fts USING fts5(
          issue_id UNINDEXED,
          title,
          page_text,
          tokenize='porter unicode61'
        );
        """
    )
    return con


def safe_slug(value: str) -> str:
    return re.sub(r"[^a-zA-Z0-9._-]+", "-", value).strip("-")[:100] or "item"


def store_raw(
    con: sqlite3.Connection,
    issue_id: int | None,
    endpoint: str,
    body: str,
) -> Path:
    digest = hashlib.sha256(body.encode("utf-8", "replace")).hexdigest()
    namespace = str(issue_id) if issue_id else "search"
    directory = RAW / safe_slug(namespace)
    directory.mkdir(parents=True, exist_ok=True)
    filename = f"{int(time.time() * 1000)}-{safe_slug(endpoint)}-{digest[:12]}.txt"
    path = directory / filename
    path.write_text(body, encoding="utf-8")

    con.execute(
        """
        INSERT INTO raw_responses(issue_id,endpoint,path,sha256,fetched_at)
        VALUES(?,?,?,?,?)
        """,
        (
            issue_id,
            endpoint,
            str(path.relative_to(ROOT)),
            digest,
            int(time.time()),
        ),
    )
    con.commit()
    return path


def walk_values(value: Any) -> Iterable[Any]:
    yield value
    if isinstance(value, list):
        for item in value:
            yield from walk_values(item)
    elif isinstance(value, dict):
        for key, item in value.items():
            yield key
            yield from walk_values(item)


def candidate_issue_ids(value: Any) -> set[int]:
    ids: set[int] = set()

    for item in walk_values(value):
        if isinstance(item, int) and 10_000_000 <= item <= 9_999_999_999:
            ids.add(item)
        elif isinstance(item, str):
            for match in ISSUE_ID_RE.finditer(item):
                issue_id = int(match.group(1))
                if 10_000_000 <= issue_id <= 9_999_999_999:
                    ids.add(issue_id)

    return ids


async def wait_for_search_rows(page: Page, timeout_ms: int = 20_000) -> None:
    try:
        await page.wait_for_selector(
            """
            tr[data-row-id],
            a.row-issue-title[href^="issues/"],
            a.row-issue-id[href^="issues/"]
            """,
            timeout=timeout_ms,
        )
    except Exception:
        pass


async def dom_rows(page: Page) -> list[dict[str, Any]]:
    return await page.evaluate(
        r"""
        () => {
          const rows = [];

          for (const tr of document.querySelectorAll('tr[data-row-id]')) {
            const titleAnchor =
              tr.querySelector('a.row-issue-title[href^="issues/"]');

            const idAnchor =
              tr.querySelector('a.row-issue-id[href^="issues/"]');

            const id = Number(
              tr.getAttribute('data-row-id') ||
              (idAnchor?.textContent || '').trim()
            );

            if (!Number.isFinite(id)) {
              continue;
            }

            rows.push({
              id,
              title:
                titleAnchor?.getAttribute('title') ||
                titleAnchor?.textContent?.trim() ||
                null,
              href:
                titleAnchor?.getAttribute('href') ||
                idAnchor?.getAttribute('href') ||
                `issues/${id}`,
              issue_type:
                tr.querySelector('[data-stable-cell="type"]')
                  ?.textContent?.trim() || null,
              priority:
                tr.querySelector('.priority-cell')
                  ?.textContent?.trim() || null,
              status:
                tr.querySelector('[data-stable-cell="status"]')
                  ?.textContent?.trim() || null,
              modified:
                tr.querySelector('time')
                  ?.getAttribute('datetime') || null,
              aria_label:
                tr.getAttribute('aria-label') || null,
              raw_text:
                tr.innerText || null
            });
          }

          return rows;
        }
        """
    )


@dataclass
class Captured:
    url: str
    status: int
    text: str
    json_value: Any | None


async def capture_response(
    response: Response,
    captured: list[Captured],
) -> None:
    if "/action/" not in response.url:
        return

    try:
        text = await response.text()
    except Exception:
        return

    json_value = None
    try:
        json_value = json.loads(text)
    except Exception:
        pass

    captured.append(
        Captured(
            url=response.url,
            status=response.status,
            text=text,
            json_value=json_value,
        )
    )


async def discover_query(
    page: Page,
    con: sqlite3.Connection,
    name: str,
    query: str,
    max_pages: int,
) -> list[dict[str, Any]]:
    query = normalize_query(query)
    search_url = (
        "https://issues.chromium.org/issues?q="
        + quote(query, safe="")
    )

    captured: list[Captured] = []

    async def listener(response: Response) -> None:
        await capture_response(response, captured)

    page.on("response", listener)

    try:
        await page.goto(
            search_url,
            wait_until="domcontentloaded",
            timeout=60_000,
        )
        await wait_for_search_rows(page)

        all_rows: dict[int, dict[str, Any]] = {}

        for page_number in range(max_pages):
            for _ in range(10):
                for row in await dom_rows(page):
                    all_rows[row["id"]] = row

                await page.evaluate(
                    """
                    () => {
                      const scrollers = [...document.querySelectorAll('*')]
                        .filter(element => {
                          const style = getComputedStyle(element);
                          return /(auto|scroll)/.test(style.overflowY) &&
                            element.scrollHeight >
                              element.clientHeight + 100;
                        });

                      const target = scrollers
                        .sort((a, b) => b.scrollHeight - a.scrollHeight)[0];

                      if (target) {
                        target.scrollTop = Math.min(
                          target.scrollHeight,
                          target.scrollTop +
                            Math.max(600, target.clientHeight)
                        );
                      } else {
                        window.scrollBy(0, 1000);
                      }
                    }
                    """
                )
                await page.wait_for_timeout(250)

            for item in list(captured):
                endpoint = (
                    item.url.split("/action/", 1)[-1]
                    .split("?", 1)[0]
                )

                store_raw(
                    con,
                    None,
                    f"{name}-{endpoint}",
                    item.text,
                )

                if item.json_value is not None:
                    for issue_id in candidate_issue_ids(
                        item.json_value
                    ):
                        all_rows.setdefault(
                            issue_id,
                            {
                                "id": issue_id,
                                "title": None,
                                "href": f"issues/{issue_id}",
                                "issue_type": None,
                                "priority": None,
                                "status": None,
                                "modified": None,
                                "aria_label": None,
                                "raw_text": None,
                            },
                        )

            captured.clear()

            if page_number + 1 >= max_pages:
                break

            next_button = None
            selectors = [
                'button[aria-label*="Next page" i]',
                'button[aria-label="Next"]',
                (
                    'button:has('
                    'mat-icon[data-mat-icon-name*="chevron-right"]'
                    ')'
                ),
                (
                    'button:has('
                    'mat-icon[data-mat-icon-name*="navigate-next"]'
                    ')'
                ),
            ]

            for selector in selectors:
                locator = page.locator(selector).first

                if not await locator.count():
                    continue

                try:
                    if (
                        await locator.is_visible()
                        and await locator.is_enabled()
                    ):
                        next_button = locator
                        break
                except Exception:
                    pass

            if next_button is None:
                break

            previous_ids = set(all_rows)
            await next_button.click()
            await page.wait_for_timeout(1_200)
            await wait_for_search_rows(page, timeout_ms=10_000)

            next_rows = await dom_rows(page)
            if not next_rows:
                break

            if {
                row["id"] for row in next_rows
            }.issubset(previous_ids):
                break

        for row in all_rows.values():
            existing = con.execute(
                "SELECT query_names FROM issues WHERE id=?",
                (row["id"],),
            ).fetchone()

            names = (
                set(json.loads(existing[0]))
                if existing and existing[0]
                else set()
            )
            names.add(name)

            con.execute(
                """
                INSERT INTO issues(
                  id,title,issue_type,priority,status,modified,
                  query_names,source_url
                )
                VALUES(?,?,?,?,?,?,?,?)
                ON CONFLICT(id) DO UPDATE SET
                  title=COALESCE(excluded.title,issues.title),
                  issue_type=COALESCE(
                    excluded.issue_type,
                    issues.issue_type
                  ),
                  priority=COALESCE(
                    excluded.priority,
                    issues.priority
                  ),
                  status=COALESCE(
                    excluded.status,
                    issues.status
                  ),
                  modified=COALESCE(
                    excluded.modified,
                    issues.modified
                  ),
                  query_names=excluded.query_names,
                  source_url=excluded.source_url
                """,
                (
                    row["id"],
                    row.get("title"),
                    row.get("issue_type"),
                    row.get("priority"),
                    row.get("status"),
                    row.get("modified"),
                    json.dumps(sorted(names)),
                    (
                        "https://issues.chromium.org/issues/"
                        f"{row['id']}"
                    ),
                ),
            )

        con.commit()
        return list(all_rows.values())

    finally:
        page.remove_listener("response", listener)


async def fetch_issue(
    page: Page,
    con: sqlite3.Connection,
    issue_id: int,
    delay: float,
) -> None:
    issue_url = (
        f"https://issues.chromium.org/issues/{issue_id}"
    )
    captured: list[Captured] = []

    async def listener(response: Response) -> None:
        await capture_response(response, captured)

    page.on("response", listener)

    try:
        await page.goto(
            issue_url,
            wait_until="domcontentloaded",
            timeout=60_000,
        )
        await page.wait_for_timeout(1_200)

        for _ in range(8):
            await page.mouse.wheel(0, 1_600)
            await page.wait_for_timeout(250)

        page_text = await page.locator("body").inner_text(
            timeout=10_000
        )
        title = await page.title()

        for item in captured:
            endpoint = (
                item.url.split("/action/", 1)[-1]
                .split("?", 1)[0]
            )
            store_raw(
                con,
                issue_id,
                endpoint,
                item.text,
            )

        con.execute(
            """
            UPDATE issues
            SET title=COALESCE(NULLIF(?,''),title),
                page_text=?,
                fetched_at=?,
                source_url=?
            WHERE id=?
            """,
            (
                title,
                page_text,
                int(time.time()),
                issue_url,
                issue_id,
            ),
        )

        con.execute(
            "DELETE FROM issue_fts WHERE issue_id=?",
            (issue_id,),
        )
        con.execute(
            """
            INSERT INTO issue_fts(issue_id,title,page_text)
            VALUES(?,?,?)
            """,
            (issue_id, title, page_text),
        )
        con.commit()

    finally:
        page.remove_listener("response", listener)

    await asyncio.sleep(delay)


def print_queries() -> None:
    for index, (name, query) in enumerate(
        DEFAULT_QUERIES,
        start=1,
    ):
        print(f"{index:02d}. {name}")
        print(f"    {normalize_query(query)}")
        print()


async def main() -> None:
    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--query",
        action="append",
        help=(
            "Custom complete query. The collector does not "
            "automatically add type or status filters."
        ),
    )
    parser.add_argument(
        "--query-limit",
        type=int,
        default=None,
    )
    parser.add_argument(
        "--issue-limit",
        type=int,
        default=None,
    )
    parser.add_argument(
        "--max-pages",
        type=int,
        default=20,
    )
    parser.add_argument(
        "--max-scrolls",
        type=int,
        default=None,
        help=(
            "Deprecated compatibility alias for --max-pages."
        ),
    )
    parser.add_argument(
        "--delay",
        type=float,
        default=1.0,
    )
    parser.add_argument(
        "--discover-only",
        action="store_true",
    )
    parser.add_argument(
        "--headless",
        action="store_true",
    )
    parser.add_argument(
        "--list-queries",
        action="store_true",
    )
    parser.add_argument(
        "--chrome-path",
        default=os.environ.get(
            "CHROME_PATH",
            "/usr/bin/google-chrome",
        ),
    )

    args = parser.parse_args()

    if args.list_queries:
        print_queries()
        return

    if args.max_scrolls is not None:
        print(
            "[compat] --max-scrolls is deprecated; "
            "treating it as --max-pages"
        )
        args.max_pages = args.max_scrolls

    if args.query:
        queries = [
            (f"custom-{index}", query)
            for index, query in enumerate(
                args.query,
                start=1,
            )
        ]
    else:
        queries = DEFAULT_QUERIES

    if args.query_limit is not None:
        queries = queries[: args.query_limit]

    con = connect_db()

    async with async_playwright() as playwright:
        context = (
            await playwright.chromium.launch_persistent_context(
                str(PROFILE),
                executable_path=args.chrome_path,
                headless=args.headless,
                viewport={
                    "width": 1440,
                    "height": 1000,
                },
                args=[
                    "--no-first-run",
                    "--no-default-browser-check",
                ],
            )
        )

        page = (
            context.pages[0]
            if context.pages
            else await context.new_page()
        )

        await page.goto(
            "https://issues.chromium.org/issues",
            wait_until="domcontentloaded",
        )

        if not args.headless:
            print()
            print(
                "Chrome opened. Log in to "
                "issues.chromium.org if needed."
            )
            print(
                "When the issue search page is visible, "
                "return here and press Enter."
            )
            print()
            await asyncio.to_thread(input)

        discovered: set[int] = set()

        for name, query in queries:
            normalized = normalize_query(query)
            print(f"[query] {name}: {normalized}")

            rows = await discover_query(
                page=page,
                con=con,
                name=name,
                query=normalized,
                max_pages=args.max_pages,
            )

            before = len(discovered)
            discovered.update(
                row["id"] for row in rows
            )

            print(
                f"  +{len(discovered) - before} new issue IDs; "
                f"query returned {len(rows)}; "
                f"total {len(discovered)}"
            )

        if args.discover_only:
            await context.close()
            print(f"Done. Database: {DB}")
            return

        issue_ids = sorted(discovered)

        if args.issue_limit is not None:
            issue_ids = issue_ids[: args.issue_limit]

        for index, issue_id in enumerate(
            issue_ids,
            start=1,
        ):
            print(
                f"[issue {index}/{len(issue_ids)}] "
                f"{issue_id}"
            )

            try:
                await fetch_issue(
                    page=page,
                    con=con,
                    issue_id=issue_id,
                    delay=args.delay,
                )
            except Exception as exc:
                print(
                    f"  ERROR: {exc}",
                    file=sys.stderr,
                )

        await context.close()

    print(f"Done. Database: {DB}")


if __name__ == "__main__":
    asyncio.run(main())
