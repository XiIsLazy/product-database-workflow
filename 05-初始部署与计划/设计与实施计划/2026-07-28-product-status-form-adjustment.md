# Product Status Form Adjustment Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Replace the current “rename plus reactivate” and “deactivate only” forms with a rename-only form and one status-maintenance form that supports both deactivation and reactivation.

**Architecture:** Keep one Flask application, the existing lookup endpoints, database transaction model, version checks, audit table, and Jiandaoyun result writeback. Rename and status maintenance receive separate signed webhooks and separate environment-variable mappings. A status request selects one parent-level operation, so one batch cannot mix deactivation and reactivation.

**Tech Stack:** Python 3, Flask, SQLAlchemy Core, PyMySQL, Requests, MySQL 8.0, unittest.

---

### Task 1: Define the new form payloads in tests

**Files:**
- Modify: `product-api/tests/test_app.py`

**Steps:**

1. Replace maintain/deactivate fixtures with rename/status fixtures.
2. Verify rename has no parent operation field.
3. Verify status accepts `停用商品` and `恢复启用商品`.
4. Verify a reason is required only for deactivation.
5. Run the tests and confirm they fail against the old parser.

### Task 2: Update parsing, validation, and mutations

**Files:**
- Modify: `product-api/app.py`

**Steps:**

1. Replace default `maintain` and `deactivate` mappings with `rename` and `status`.
2. Make rename operation fixed to `rename`.
3. Parse the parent operation only for status maintenance.
4. Apply status and version validation for both state transitions.
5. Record `rename_form` or `status_form` as the mutation source.
6. Run parser and database validation tests.

### Task 3: Replace webhook routes and configuration

**Files:**
- Modify: `product-api/app.py`
- Modify: `product-api/.env.example`
- Modify: `product-api/tests/test_app.py`

**Steps:**

1. Expose `/v1/webhooks/jdy/products/batch-rename`.
2. Expose `/v1/webhooks/jdy/products/batch-status`.
3. Replace `JDY_MAINTAIN_*` and `JDY_DEACTIVATE_*` with `JDY_RENAME_*` and `JDY_STATUS_*`.
4. Test signed rename and status requests.
5. Run the complete test suite.

### Task 4: Update user documentation and deployment package

**Files:**
- Modify: `product-api/README.md`
- Modify: `05-初始部署与计划/设计与实施计划/2026-07-27-product-sync-design.md`
- Regenerate: `product-api/product-api.zip`

**Steps:**

1. Document the three forms as create, rename, and status maintenance.
2. Document status-specific fields and conditional reason validation.
3. Update paths, environment variables, acceptance checks, and serial-number prefixes.
4. Run syntax, unit-test, and documentation checks.
5. Regenerate and inspect the FC source package.
