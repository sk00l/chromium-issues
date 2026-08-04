# Chromium Issue Research DB v4

A local Chromium issue-research corpus builder.

## Query policy

Every built-in class is:

- title-scoped;
- `type:vulnerability`;
- `status:fixed`.

Filters are embedded directly in each query and are not appended elsewhere.

## Install

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
export CHROME_PATH=/usr/bin/google-chrome
```

## Show all built-in queries

```bash
python collector.py --list-queries
```

or:

```bash
python list_queries.py
```

## Test the first class only

```bash
python collector.py   --query-limit 1   --discover-only   --max-pages 2
```

## Fetch ten reports from the first class

```bash
python collector.py   --query-limit 1   --issue-limit 10   --max-pages 2   --delay 1.5
```

## Discover across all classes

```bash
python collector.py   --discover-only   --max-pages 3
```

## Fetch across all classes

```bash
python collector.py   --max-pages 3   --delay 1.5
```

## Custom query

Custom queries are used exactly as supplied. Add your own filters:

```bash
python collector.py   --query 'title:"cross-origin" type:vulnerability status:fixed'   --discover-only
```

## Database and raw files

```text
data/issues.db
data/raw/search/
data/raw/<issue-id>/
```

The dashboard and Codex exporter from earlier versions remain compatible.
