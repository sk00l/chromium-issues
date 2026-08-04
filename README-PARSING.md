# Parsing `updates.json` and building the research UI

This layer assumes the direct fetcher has already created:

```text
data/direct-raw/<issue-id>/updates.json
```

It does not contact Chromium Issue Tracker.

## What the parser extracts

The response is a JSON-encoded protobuf array with the XSSI prefix `)]}'`.
The parser normalizes:

- issue ID and title;
- type, priority, severity and status;
- reporter and assignee;
- initial description;
- chronological comments;
- field changes with old/new values;
- timestamps, comment numbers and links;
- research-class membership from the earlier `data/issues.db` discovery database.

Unknown positional fields remain in each parsed update's `raw` property. The original API response is also retained unchanged.

## Parse a small sample

```bash
python3 parse_all_updates.py --limit 10 --force --verbose
```

## Parse all fetched issues

```bash
python3 parse_all_updates.py --verbose
```

The command is resumable. Omit `--force` to skip issues that already have parsed JSON and Markdown.

## Outputs

```text
data/
├── parsed.db
├── parsed/<issue-id>/issue.json
└── codex/
    ├── issues/<issue-id>-<title>.md
    └── classes/<research-class>/<issue-id>.md
```

`parsed.db` contains normalized `issues` and `updates` tables plus an FTS5 index.

The canonical Codex files are under `data/codex/issues/`. Class folders contain lightweight references so one report is not duplicated when it matched multiple discovery queries.

## Run the web application

```bash
python3 server_parsed.py
```

Open:

```text
http://127.0.0.1:8787
```

The interface provides:

- Chromium-style issue table;
- title/description/ID search;
- research-class and priority filters;
- issue metadata;
- description and chronological timeline;
- field-change rendering;
- links to parsed JSON, Codex Markdown and the raw API response.

## Validate counts

```bash
sqlite3 data/parsed.db 'select count(*) from issues;'
find data/codex/issues -name '*.md' | wc -l
find data/parsed -name issue.json | wc -l
```
