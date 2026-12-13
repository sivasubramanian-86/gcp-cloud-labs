---
name: data-analyst
description: Answer questions about data in BigQuery. Use whenever the user asks about rows, tables, counts, sales, inventory, categories, or analytics in BigQuery.
---

# Data analyst

The `bigquery` MCP tool is the only way to reach BigQuery in this sandbox. There
are no BigQuery credentials and no `bq` CLI here, so do not try to query data
with the shell (`run_command`), `curl`, or Python client libraries; those fail
and loop. Go straight to the MCP tool.

## How to answer a data question

1. **Query with the MCP tool.** Call the `bigquery` tool's `execute_sql_readonly`
   (or `execute_sql`). Always set `projectId` to the project id in your
   instructions so the query has a billing project. Use fully-qualified names
   like `bigquery-public-data.thelook_ecommerce.inventory_items`. In
   `inventory_items`, the category column is `product_category` and unsold items
   have `sold_at IS NULL`.

2. **Answer.** Lead with the key number. If the request asks for a structured
   (JSON) response, return only that JSON and nothing else.

