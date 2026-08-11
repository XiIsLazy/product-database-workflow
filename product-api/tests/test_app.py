import hashlib
import json
import os
import sys
import tempfile
import time
import unittest
from decimal import Decimal
from pathlib import Path
from unittest.mock import MagicMock, patch


PROJECT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_DIR))
os.environ.setdefault("DB_HOST", "127.0.0.1")
os.environ.setdefault("DB_PORT", "3306")
os.environ.setdefault("DB_NAME", "product_catalog")
for role in ("READ", "WRITE", "DELETE"):
    os.environ.setdefault(f"{role}_DB_USER", f"{role.lower()}-user")
    os.environ.setdefault(f"{role}_DB_PASSWORD", "test-password")
os.environ.setdefault("READ_API_TOKEN", "read-token-with-at-least-32-characters")
for prefix in ("CREATE", "UPDATE", "STATUS", "LOW_FREQUENCY", "DELETE"):
    os.environ.setdefault(f"JDY_{prefix}_SECRET", f"{prefix.lower()}-secret")

import app as product_app  # noqa: E402


def create_row(product_no="P001", brand="小松"):
    return {
        "product_no": product_no,
        "category_l1": "零件",
        "category_l2": "其他",
        "brand": brand,
        "product_name_zh": "测试商品",
        "unit": "件",
    }


def current_product(product_id=1, product_no="P001", brand="小松", version=1, status="active"):
    result = {column: None for column in product_app.PRODUCT_COLUMNS}
    result.update({
        "product_id": product_id, "product_no": product_no, "brand": brand,
        "category_l1": "零件", "category_l2": "其他", "product_name_zh": "测试商品",
        "unit": "件", "version": version, "product_status": status,
        "is_duplicate_product_no": 0,
    })
    return result


class ProductApiTests(unittest.TestCase):
    def setUp(self):
        self.client = product_app.app.test_client()

    def signed_request(self, path, form_name, data, deliver_id="deliver-1"):
        payload = json.dumps({"op": "data_create", "data": data}, ensure_ascii=False, separators=(",", ":"))
        timestamp, nonce = str(int(time.time())), "nonce-1"
        secret = os.environ[f"{product_app.FORM_PREFIX[form_name]}_SECRET"]
        signature = hashlib.sha1(f"{nonce}:{payload}:{secret}:{timestamp}".encode()).hexdigest()
        return self.client.post(
            f"{path}?nonce={nonce}&timestamp={timestamp}", data=payload,
            headers={"Content-Type": "application/json", "X-JDY-Signature": signature,
                     "X-JDY-DeliverId": deliver_id},
        )

    def test_product_no_preserves_leading_zero_and_rejects_lowercase(self):
        self.assertEqual("0001/A", product_app.normalize_product_no("0001/A"))
        with self.assertRaises(ValueError):
            product_app.normalize_product_no("abc-1")

    def test_create_allows_same_number_for_different_brands(self):
        data = {"_id": "x", "items": [create_row(brand="小松"), create_row(brand="山推")]}
        batch = product_app.parse_batch_payload(data, "create", product_app.default_mapping("create"))
        self.assertEqual(2, len(batch["rows"]))

    def test_create_rejects_duplicate_brand_and_number_in_batch(self):
        data = {"_id": "x", "items": [create_row(), create_row()]}
        with self.assertRaises(product_app.BatchBusinessError) as ctx:
            product_app.parse_batch_payload(data, "create", product_app.default_mapping("create"))
        self.assertIn("第2行", ctx.exception.errors[0])

    def test_batch_rejects_more_than_200_rows(self):
        data = {"items": [create_row(f"P{i:03}") for i in range(201)]}
        with self.assertRaises(product_app.BatchBusinessError):
            product_app.parse_batch_payload(data, "create", product_app.default_mapping("create"))

    def test_update_requires_product_id_version_and_full_required_fields(self):
        row = create_row()
        row.update({"product_id": 8, "version": 3})
        batch = product_app.parse_batch_payload({"_id": "test-update", "items": [row]}, "update", product_app.default_mapping("update"))
        self.assertEqual(8, batch["rows"][0]["product_id"])
        self.assertEqual("测试商品", batch["rows"][0]["product_name_zh"])

    def test_low_frequency_normalizes_numbers_and_date(self):
        row = {"product_id": 8, "version": 3, "product_no": "P001",
               "weight_kg": "12.5", "price_snapshot_at": "2026-08-10"}
        batch = product_app.parse_batch_payload({"_id": "test-low-frequency", "items": [row]}, "low_frequency",
                                                product_app.default_mapping("low_frequency"))
        self.assertEqual(Decimal("12.5"), batch["rows"][0]["weight_kg"])
        self.assertEqual("2026-08-10", batch["rows"][0]["price_snapshot_at"].isoformat())

    def test_status_requires_reason(self):
        data = {"operation": "停用商品", "operation_reason": "",
                "items": [{"product_id": 1, "version": 1, "product_no": "P001"}]}
        with self.assertRaises(product_app.BatchBusinessError):
            product_app.parse_batch_payload(data, "status", product_app.default_mapping("status"))

    def test_delete_requires_exact_confirmation_and_checkbox(self):
        row = {"product_id": 1, "version": 1, "product_no": "P001"}
        data = {"_id": "test-delete", "delete_reason": "错误测试数据", "confirm_text": "确认永久删除",
                "risk_confirm": True, "items": [row]}
        batch = product_app.parse_batch_payload(data, "delete", product_app.default_mapping("delete"))
        self.assertEqual("错误测试数据", batch["operation_reason"])
        data["confirm_text"] = "删除"
        with self.assertRaises(product_app.BatchBusinessError):
            product_app.parse_batch_payload(data, "delete", product_app.default_mapping("delete"))

    def test_batch_requires_source_data_id(self):
        with self.assertRaisesRegex(product_app.BatchBusinessError, "申请单数据ID不能为空"):
            product_app.parse_batch_payload(
                {"items": [create_row()]}, "create", product_app.default_mapping("create")
            )

    def test_form_mapping_rejects_blank_or_duplicate_widget_ids(self):
        mapping = product_app.default_mapping("status")
        mapping["main"]["operation_reason"] = ""
        with patch.dict(os.environ, {"JDY_STATUS_FORM_MAP": json.dumps(mapping)}):
            with self.assertRaises(product_app.ConfigurationError):
                product_app.load_form_mapping("status")

    def test_form_and_result_mappings_can_load_from_file(self):
        form = product_app.default_mapping("status")
        result = {
            "sync_status": "status", "success_count": "count", "error_detail": "error",
            "synced_at": "time", "deliver_id": "deliver",
        }
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "mappings.json"
            path.write_text(json.dumps({"status": {"form": form, "result": result}}), encoding="utf-8")
            environment = {
                "JDY_MAPPING_FILE": str(path),
                "JDY_STATUS_FORM_MAP": "",
                "JDY_STATUS_RESULT_FIELD_MAP": "",
            }
            with patch.dict(os.environ, environment):
                self.assertEqual(form, product_app.load_form_mapping("status"))
                self.assertEqual(result, product_app.result_field_mapping("status"))

    def test_example_mapping_file_covers_all_forms(self):
        environment = {"JDY_MAPPING_FILE": str(PROJECT_DIR / "jdy_form_mappings.example.json")}
        for prefix in product_app.FORM_PREFIX.values():
            environment[f"{prefix}_FORM_MAP"] = ""
            environment[f"{prefix}_RESULT_FIELD_MAP"] = ""
        with patch.dict(os.environ, environment):
            for form_name in product_app.FORM_PREFIX:
                self.assertIsInstance(product_app.load_form_mapping(form_name), dict)
                self.assertIsInstance(product_app.result_field_mapping(form_name), dict)
        mapping = product_app.default_mapping("status")
        mapping["main"]["operation_reason"] = mapping["main"]["operation"]
        with patch.dict(os.environ, {"JDY_STATUS_FORM_MAP": json.dumps(mapping)}):
            with self.assertRaises(product_app.ConfigurationError):
                product_app.load_form_mapping("status")

    def test_database_validation_create_checks_composite_key(self):
        batch = {"action": "create", "operation": "create", "rows": [
            {"row_no": 1, **create_row(brand="小松")}, {"row_no": 2, **create_row(brand="山推")}
        ]}
        errors = product_app.validate_database_state(batch, [current_product(brand="小松")])
        self.assertEqual(1, len(errors))
        self.assertIn("第1行", errors[0])

    def test_database_validation_version_and_product_number(self):
        batch = {"action": "low_frequency", "operation": "low_frequency", "rows": [
            {"row_no": 1, "product_id": 1, "product_no": "P999", "version": 1}
        ]}
        self.assertIn("不一致", product_app.validate_database_state(batch, [current_product()])[0])
        batch["rows"][0].update({"product_no": "P001", "version": 2})
        self.assertIn("重新查询", product_app.validate_database_state(batch, [current_product()])[0])

    def test_status_state_rules(self):
        batch = {"action": "status", "operation": "deactivate", "rows": [
            {"row_no": 1, "product_id": 1, "product_no": "P001", "version": 1}
        ]}
        self.assertTrue(product_app.validate_database_state(batch, [current_product(status="inactive")]))
        batch["operation"] = "reactivate"
        self.assertFalse(product_app.validate_database_state(batch, [current_product(status="inactive")]))

    def test_lookup_payload_zero_one_and_many(self):
        zero = product_app.lookup_payload([], "P001", False)
        self.assertEqual(0, zero["match_count"])
        one = product_app.lookup_payload([current_product()], "P001", False)
        self.assertEqual("小松", one["data"]["brand"])
        many = product_app.lookup_payload([current_product(), current_product(2, brand="山推")], "P001", False)
        self.assertTrue(many["requires_brand"])
        self.assertEqual(2, len(many["candidates"]))
        self.assertEqual({}, many["data"])

    def test_sales_route_returns_multiple_brand_candidates(self):
        with patch.object(product_app, "lookup_rows", return_value=[current_product(), current_product(2, brand="山推")]):
            response = self.client.post("/v1/products/lookup", json={"product_no": "P001"},
                                        headers={"Authorization": "Bearer read-token-with-at-least-32-characters"})
        body = response.get_json()
        self.assertEqual(2, body["match_count"])
        self.assertTrue(body["requires_brand"])

    def test_lookup_brand_returns_exact_single_result(self):
        with patch.object(product_app, "lookup_rows", return_value=[current_product(2, brand="山推")]) as lookup:
            response = self.client.post("/v1/products/lookup", json={"product_no": "P001", "brand": "山推"},
                                        headers={"Authorization": "Bearer read-token-with-at-least-32-characters"})
        self.assertEqual("山推", response.get_json()["data"]["brand"])
        lookup.assert_called_once_with("P001", "山推", False)

    def test_maintenance_returns_full_record(self):
        row = current_product()
        row["photo_ref"] = "object-key"
        with patch.object(product_app, "lookup_rows", return_value=[row]):
            response = self.client.post("/v1/products/maintenance-lookup", json={"product_no": "P001"},
                                        headers={"Authorization": "Bearer read-token-with-at-least-32-characters"})
        self.assertEqual("object-key", response.get_json()["data"]["photo_ref"])

    def test_lookup_requires_token_and_allows_preflight(self):
        self.assertEqual(401, self.client.post("/v1/products/lookup", json={"product_no": "P001"}).status_code)
        self.assertEqual(204, self.client.options("/v1/products/lookup").status_code)

    def test_health_only_reports_rds(self):
        connection = MagicMock()
        context = MagicMock()
        context.__enter__.return_value = connection
        with patch.object(product_app.read_engine, "connect", return_value=context):
            response = self.client.get(
                "/health",
                headers={"Authorization": "Bearer read-token-with-at-least-32-characters"},
            )
        self.assertEqual(200, response.status_code)
        self.assertEqual({"success": True, "message": "", "database": "connected"}, response.get_json())

    def test_lookup_queries_rds(self):
        connection = MagicMock()
        context = MagicMock()
        context.__enter__.return_value = connection
        with patch.object(product_app, "fetch_lookup_rows", return_value=[current_product()]) as fetch, \
             patch.object(product_app.read_engine, "connect", return_value=context):
            rows = product_app.lookup_rows("P001", None, False)
        self.assertEqual("P001", rows[0]["product_no"])
        fetch.assert_called_once_with(connection, "P001", None, False)

    def test_product_sql_uses_formal_table(self):
        sql = str(product_app.product_select_statement(False))
        self.assertIn("product_archive", sql)
        self.assertNotIn("FROM products", sql)
        self.assertIn("product_status = 'active'", sql)

    def test_brand_lookup_is_filtered_in_rds(self):
        sql = str(product_app.product_select_statement(False, by_brand=True))
        self.assertIn("brand = :brand", sql)
        self.assertIn("product_no = :product_no", sql)

    def test_existing_event_returns_original_result(self):
        row = {"status": "success", "success_count": 1,
               "result_payload": json.dumps({"success": True, "count": 1, "errors": []}),
               "callback_completed_at": "2026-08-10"}
        result = product_app.event_result(row)
        self.assertTrue(result["duplicate"])
        self.assertTrue(result["callback_completed"])

    def test_processing_event_is_retryable(self):
        with self.assertRaises(product_app.InfrastructureError):
            product_app.event_result({"status": "processing"})

    def test_writeback_only_contains_main_result_fields(self):
        os.environ.update({
            "JDY_API_KEY": "api-key", "JDY_APP_ID": "app-id", "JDY_CREATE_ENTRY_ID": "entry-id",
            "JDY_CREATE_RESULT_FIELD_MAP": json.dumps({
                "sync_status": "status", "success_count": "count", "error_detail": "error",
                "synced_at": "time", "deliver_id": "deliver"
            }),
        })
        result = {"success": True, "count": 1, "errors": []}
        with patch.object(product_app.requests, "post") as post:
            post.return_value.raise_for_status.return_value = None
            product_app.update_jdy_sync_result("create", "data-id", result, "deliver-id", 1)
        payload = post.call_args.kwargs["json"]
        self.assertFalse(payload["is_start_trigger"])
        self.assertEqual({"status", "count", "error", "time", "deliver"}, set(payload["data"]))

    def test_result_mapping_rejects_duplicate_widget_ids(self):
        mapping = {
            "sync_status": "same", "success_count": "same", "error_detail": "error",
            "synced_at": "time", "deliver_id": "deliver",
        }
        with patch.dict(os.environ, {"JDY_CREATE_RESULT_FIELD_MAP": json.dumps(mapping)}):
            with self.assertRaises(product_app.ConfigurationError):
                product_app.result_field_mapping("create")

    def test_all_five_signed_routes_dispatch(self):
        cases = [
            ("create", "/v1/webhooks/jdy/products/batch-create", {"_id": "1", "items": [create_row()]}),
            ("update", "/v1/webhooks/jdy/products/batch-update", {"_id": "2", "items": [{**create_row(), "product_id": 1, "version": 1}]}),
            ("status", "/v1/webhooks/jdy/products/batch-status", {"_id": "3", "operation": "停用商品", "operation_reason": "停售", "items": [{"product_id": 1, "version": 1, "product_no": "P001"}]}),
            ("low_frequency", "/v1/webhooks/jdy/products/batch-low-frequency", {"_id": "4", "items": [{"product_id": 1, "version": 1, "product_no": "P001"}]}),
            ("delete", "/v1/webhooks/jdy/products/batch-delete", {"_id": "5", "delete_reason": "测试数据", "confirm_text": "确认永久删除", "risk_confirm": True, "items": [{"product_id": 1, "version": 1, "product_no": "P001"}]}),
        ]
        result = {"success": True, "duplicate": False, "callback_completed": False,
                  "count": 1, "errors": [], "data": []}
        with patch.object(product_app, "process_batch_event", return_value=result), \
             patch.object(product_app, "update_jdy_sync_result"), \
             patch.object(product_app, "mark_callback_completed"):
            for index, (form, path, data) in enumerate(cases):
                response = self.signed_request(path, form, data, f"deliver-{index}")
                self.assertEqual(200, response.status_code, form)
                self.assertTrue(response.get_json()["business_success"], form)

    def test_duplicate_completed_event_skips_callback(self):
        result = {"success": True, "duplicate": True, "callback_completed": True,
                  "count": 1, "errors": [], "data": []}
        data = {"_id": "1", "items": [create_row()]}
        with patch.object(product_app, "process_batch_event", return_value=result), \
             patch.object(product_app, "update_jdy_sync_result") as callback:
            response = self.signed_request("/v1/webhooks/jdy/products/batch-create", "create", data)
        self.assertEqual(200, response.status_code)
        callback.assert_not_called()

    def test_business_validation_failure_is_written_back_and_returns_2xx(self):
        data = {"_id": "bad-application", "items": [create_row(brand="")]}
        with patch.object(product_app, "update_jdy_sync_result") as callback, \
             patch.object(product_app, "process_batch_event") as process:
            response = self.signed_request(
                "/v1/webhooks/jdy/products/batch-create", "create", data, "deliver-invalid"
            )
        self.assertEqual(200, response.status_code)
        self.assertFalse(response.get_json()["business_success"])
        process.assert_not_called()
        result = callback.call_args.args[2]
        self.assertFalse(result["success"])
        self.assertEqual(0, result["count"])

    def test_bad_webhook_signature_is_rejected(self):
        response = self.client.post(
            f"/v1/webhooks/jdy/products/batch-create?nonce=x&timestamp={int(time.time())}",
            data="{}", headers={"X-JDY-Signature": "bad", "X-JDY-DeliverId": "d"},
        )
        self.assertEqual(401, response.status_code)


if __name__ == "__main__":
    unittest.main()
