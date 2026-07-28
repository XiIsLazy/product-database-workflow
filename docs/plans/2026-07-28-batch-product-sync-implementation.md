# Batch Product Sync Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Replace the single-product webhook implementation with tested 1–200 row batch create, rename, reactivate, and soft-deactivate flows for three Jiandaoyun forms.

**Architecture:** Keep one Flask application and two database engines. Product lookup remains row-oriented for Jiandaoyun frontend events, while signed Jiandaoyun webhooks parse a complete child-table array and apply it in one MySQL transaction. Business failures roll back the transaction and are written back to the source Jiandaoyun record; infrastructure failures return 5xx for webhook retry.

**Tech Stack:** Python 3, Flask, SQLAlchemy Core, PyMySQL, Requests, MySQL 8.0, unittest.

---

### Task 1: Add batch payload parsing and validation

**Files:**
- Modify: `product-api/app.py`
- Test: `product-api/tests/test_app.py`

**Step 1: Write failing parser tests**

Add tests for:

- V4-style child-table values wrapped in `{"value": [...]}`;
- direct webhook values;
- extraction of parent data ID, main action, and 1–200 rows;
- empty child table;
- 201 rows;
- duplicate Product No within one batch;
- blank Product No or Product Name;
- create, rename, reactivate, and deactivate row shapes.

Representative test:

```python
def test_parse_create_batch_from_child_table(self):
    data = {
        "_id": "request-1",
        "_widget_items": {
            "value": [
                {
                    "_id": {"value": "row-1"},
                    "_widget_no": {"value": "P001"},
                    "_widget_name": {"value": "商品一"},
                }
            ]
        },
    }
    batch = product_app.parse_batch_payload(
        data,
        "create",
        create_form_mapping(),
    )
    self.assertEqual(batch["rows"][0]["product_no"], "P001")
```

**Step 2: Run tests and verify failure**

Run:

```bash
python -m unittest product-api/tests/test_app.py -v
```

Expected: FAIL because batch parsing functions do not exist.

**Step 3: Implement mapping and parser**

Replace flat `JDY_*_FIELD_MAP` assumptions with form mappings containing:

```json
{
  "subform": "_widget_items",
  "main": {
    "operation": "_widget_operation"
  },
  "row": {
    "product_no": "_widget_no",
    "product_name": "_widget_name",
    "current_product_name": "_widget_current_name",
    "new_product_name": "_widget_new_name",
    "original_updated_at": "_widget_updated_at",
    "original_version": "_widget_version",
    "deactivation_reason": "_widget_reason"
  }
}
```

Implement:

- `load_form_mapping(environment_name)`;
- `extract_widget_value(container, widget_id)`;
- `parse_batch_payload(data, action, mapping)`;
- `validate_batch_rows(action, operation, rows)`;
- row numbers starting at 1;
- maximum 200 rows;
- Product No trimming without changing case or leading zeros;
- duplicate detection by exact Product No.

**Step 4: Run focused tests**

Expected: parser and validation tests PASS.

**Step 5: Commit**

```bash
git add product-api/app.py product-api/tests/test_app.py
git commit -m "feat: parse Jiandaoyun product batches"
```

### Task 2: Split sales and maintenance lookup

**Files:**
- Modify: `product-api/app.py`
- Test: `product-api/tests/test_app.py`

**Step 1: Write failing lookup tests**

Cover:

- `/v1/products/lookup` returns only active products;
- inactive product is reported as not found to sales;
- `/v1/products/maintenance-lookup` returns active and inactive products;
- maintenance response contains `product_no`, `product_name`,
  `product_status`, `updated_at`, and `version`;
- both endpoints require the read Bearer Token;
- missing/oversized Product No returns 400.

**Step 2: Run and verify failure**

Expected: maintenance route is 404 and sales SQL does not filter active.

**Step 3: Implement query scope**

Use a fixed boolean flag, not user-provided SQL:

```python
def fetch_product(connection, product_no, include_inactive, for_update=False):
    status_clause = "" if include_inactive else "AND product_status = 'active'"
```

Add:

```text
POST /v1/products/maintenance-lookup
```

Return empty fields consistently when not found.

**Step 4: Run tests**

Expected: lookup tests PASS.

**Step 5: Commit**

```bash
git add product-api/app.py product-api/tests/test_app.py
git commit -m "feat: add maintenance product lookup"
```

### Task 3: Implement all-or-nothing database operations

**Files:**
- Modify: `product-api/app.py`
- Test: `product-api/tests/test_app.py`

**Step 1: Write failing transaction tests**

Use fake SQLAlchemy connection/result objects or mocked repository functions to
cover:

- create inserts every row only after all Product Nos are confirmed absent;
- create rejects active or inactive existing Product No;
- rename supports active and inactive products;
- rename rejects unchanged or blank new names;
- reactivate requires inactive status;
- deactivate requires active status and a reason;
- rename/reactivate/deactivate require matching version;
- any invalid row raises one `BatchBusinessError` containing row-numbered errors;
- no mutation runs when validation has errors.

**Step 2: Run and verify failure**

Expected: current `process_product_event` only accepts one row.

**Step 3: Implement batch operation functions**

Implement:

- `fetch_products_for_update(connection, product_nos)`;
- `validate_database_state(action, operation, rows, current_products)`;
- `insert_product_rows(connection, rows, metadata)`;
- `rename_product_rows(connection, rows, metadata)`;
- `reactivate_product_rows(connection, rows, metadata)`;
- `deactivate_product_rows(connection, rows, metadata)`;
- `process_batch_event(...)`.

Use one `with write_engine.begin()` block. Fetch rows in a stable sorted
Product No order with `FOR UPDATE` to reduce deadlock risk. Increment `version`
on every rename, reactivate, or deactivate.

Do not interpolate any user-provided column or table names.

**Step 4: Run tests**

Expected: operation tests PASS.

**Step 5: Commit**

```bash
git add product-api/app.py product-api/tests/test_app.py
git commit -m "feat: add transactional product batch operations"
```

### Task 4: Add Jiandaoyun result writeback client

**Files:**
- Modify: `product-api/app.py`
- Modify: `product-api/requirements.txt`
- Test: `product-api/tests/test_app.py`

**Step 1: Write failing client tests**

Mock outbound HTTP and cover:

- `Authorization: Bearer <JDY_API_KEY>`;
- POST to `https://api.jiandaoyun.com/api/v5/app/entry/data/update`;
- request body includes `app_id`, per-form `entry_id`, source `data_id`,
  `data`, and `is_start_trigger: false`;
- status transitions: processing, success, failed;
- success count, first 20 errors, synchronized time, and deliver ID;
- timeout and non-2xx responses raise an infrastructure error without logging
  the API Key.

**Step 2: Add Requests**

Update requirements:

```text
requests>=2.32,<3
```

**Step 3: Implement client**

Implement `update_jdy_sync_result(form_name, data_id, status, ...)` using:

- `JDY_API_KEY`;
- `JDY_APP_ID`;
- per-form entry IDs;
- per-form result-field maps;
- 1.0 second connect timeout and configurable read timeout;
- `is_start_trigger: false`.

Only update main result fields. Do not send the child table back, because the V5
API replaces child-table content unless every child row and child field is
included correctly.

**Step 4: Run tests**

Expected: client tests PASS.

**Step 5: Commit**

```bash
git add product-api/app.py product-api/requirements.txt product-api/tests/test_app.py
git commit -m "feat: write sync results back to Jiandaoyun"
```

### Task 5: Replace webhook routes and response strategy

**Files:**
- Modify: `product-api/app.py`
- Test: `product-api/tests/test_app.py`

**Step 1: Write failing route tests**

Cover:

- signed create, maintain, and deactivate webhook routes;
- only `data_create` executes a batch;
- maintain action allows only `rename` or `reactivate`;
- duplicate successful deliver ID returns 2xx without another mutation;
- business failure calls Jiandaoyun failure writeback and returns 2xx;
- database/network failure returns 503 for retry;
- invalid signature and expired timestamp return 401;
- unknown future webhook events return 2xx without write.

**Step 2: Implement final routes**

Replace old routes with:

```text
POST /v1/webhooks/jdy/products/batch-create
POST /v1/webhooks/jdy/products/batch-maintain
POST /v1/webhooks/jdy/products/batch-deactivate
```

Use separate webhook Secret and mapping environment variables per form.

Keep `X-JDY-DeliverId` as the idempotency key. Store request payload and
before/after arrays in `product_sync_events`.

**Step 3: Run tests**

Expected: all route tests PASS.

**Step 4: Commit**

```bash
git add product-api/app.py product-api/tests/test_app.py
git commit -m "feat: expose batch product webhook routes"
```

### Task 6: Update database schema and deployment configuration

**Files:**
- Modify: `product-api/schema.sql`
- Modify: `product-api/migration_001_product_sync.sql`
- Modify: `product-api/.env.example`
- Modify: `product-api/README.md`

**Step 1: Update schema**

Ensure:

- `product_no` remains the only unique business field;
- `product_name` is not unique;
- `version BIGINT UNSIGNED NOT NULL DEFAULT 1`;
- `product_status` supports active/inactive;
- audit JSON columns can store batch before/after arrays;
- `product_sync_events.product_no` is nullable for batch events;
- no physical-delete endpoint or permission is introduced.

**Step 2: Update environment example**

Document:

- `JDY_API_KEY`, `JDY_APP_ID`;
- three entry IDs;
- three webhook Secrets;
- three form mappings;
- three result-field mappings;
- result-writeback timeout;
- read token and database accounts.

**Step 3: Rewrite deployment guide**

Include:

- exact five route paths;
- three Jiandaoyun form field layouts;
- frontend-event JSONPath mappings;
- data-push configuration;
- API Key minimum application/interface scope;
- migration and rollback order;
- FC trigger authentication sequence;
- business versus infrastructure failure behavior.

**Step 4: Validate docs**

Run:

```bash
rg "/v1/jdy|JDY_CREATE_FIELD_MAP|expected_version" product-api
```

Expected: no stale single-row route or mapping remains.

**Step 5: Commit**

```bash
git add product-api/schema.sql product-api/migration_001_product_sync.sql product-api/.env.example product-api/README.md
git commit -m "docs: configure batch product synchronization"
```

### Task 7: Full verification and security review

**Files:**
- Test: `product-api/tests/test_app.py`

**Step 1: Run syntax and unit tests**

```bash
python -m py_compile product-api/app.py product-api/tests/test_app.py
python -m unittest discover -s product-api/tests -v
pip check
```

Expected: all checks PASS.

**Step 2: Review security controls**

Verify:

- every lookup route requires Bearer authentication;
- every write route verifies Jiandaoyun signature, timestamp, and deliver ID;
- secrets are only read from environment variables;
- SQL values are bound parameters;
- dynamic SQL uses fixed application-owned fragments only;
- request body size is capped;
- API Key is never returned or logged;
- write database account has no DELETE, ALTER, or DROP permission.

**Step 3: Record integration limitation**

Local tests do not connect to the user's RDS or Jiandaoyun tenant. Document the
required staging tests:

- one row and 200 rows for every operation;
- duplicate Product No;
- stale version;
- repeated webhook delivery;
- Jiandaoyun API writeback;
- forced database timeout and webhook retry.

**Step 4: Final commit**

```bash
git add product-api
git commit -m "test: verify batch product synchronization"
```
