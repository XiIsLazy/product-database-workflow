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
        self.assertEqual("0001-A * B", product_app.normalize_product_no("0001-A * B"))
        self.assertEqual("NTA855-D(M)", product_app.normalize_product_no("NTA855-D(M)"))
        self.assertEqual("B3.9CMII64G", product_app.normalize_product_no("B3.9CMII64G"))
        with self.assertRaises(ValueError):
            product_app.normalize_product_no("abc-1")
        for invalid in ("ABC/1", "ABC_1"):
            with self.assertRaises(ValueError):
                product_app.normalize_product_no(invalid)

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

    def test_low_frequency_accepts_jdy_iso_datetime_for_price_snapshot_date(self):
        row = {"product_id": 8, "version": 3, "product_no": "P001",
               "price_snapshot_at": "2026-08-10T00:00:00.000Z"}
        batch = product_app.parse_batch_payload(
            {"_id": "test-low-frequency-iso", "items": [row]},
            "low_frequency", product_app.default_mapping("low_frequency"),
        )
        self.assertEqual("2026-08-10", batch["rows"][0]["price_snapshot_at"].isoformat())

    def test_status_requires_reason(self):
        data = {"operation": "停用商品", "operation_reason": "",
                "items": [{"product_id": 1, "version": 1, "product_no": "P001"}]}
        with self.assertRaises(product_app.BatchBusinessError):
            product_app.parse_batch_payload(data, "status", product_app.default_mapping("status"))

    def test_delete_requires_exact_confirmation(self):
        row = {"product_id": 1, "version": 1, "product_no": "P001"}
        data = {"_id": "test-delete", "delete_reason": "错误测试数据", "confirm_text": "确认永久删除",
                "items": [row]}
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
        self.assertEqual(1, zero["query_validation"])
        self.assertEqual("未找到该商品", zero["query_hint"])
        wrong_brand = product_app.lookup_payload([], "P001", False, "错误品牌")
        self.assertEqual(1, wrong_brand["query_validation"])
        self.assertEqual("品牌错误，请点击零件号，再重新选择候选品牌", wrong_brand["query_hint"])
        one = product_app.lookup_payload([current_product()], "P001", False)
        self.assertEqual("小松", one["data"]["brand"])
        self.assertEqual(0, one["query_validation"])
        self.assertEqual("查询成功，已锁定商品", one["query_hint"])
        many = product_app.lookup_payload([current_product(), current_product(2, brand="山推")], "P001", False)
        self.assertTrue(many["requires_brand"])
        self.assertEqual(1, many["query_validation"])
        self.assertEqual(2, len(many["candidates"]))
        self.assertEqual("小松", many["data"]["brand"])
        self.assertEqual(1, many["data"]["product_id"])
        self.assertEqual("同件号候选品牌：小松、山推", many["query_hint"])

    def test_batch_lookup_accepts_parallel_arrays_and_rows(self):
        arrays = product_app.parse_batch_lookup_request({
            "product_nos": ["P001", "P002"], "brands": [None, "山推"],
        })
        self.assertEqual([
            {"product_no": "P001", "brand": None},
            {"product_no": "P002", "brand": "山推"},
        ], arrays)
        rows = product_app.parse_batch_lookup_request({
            "rows": [{"product_no": "P003", "brand": "小松"}],
        })
        self.assertEqual([{"product_no": "P003", "brand": "小松"}], rows)

    def test_batch_lookup_rejects_misaligned_or_oversized_arrays(self):
        with self.assertRaisesRegex(ValueError, "行数必须一致"):
            product_app.parse_batch_lookup_request({
                "product_nos": ["P001", "P002"], "brands": [None],
            })
        with self.assertRaisesRegex(ValueError, "一次最多"):
            product_app.parse_batch_lookup_request({
                "product_nos": [f"P{i:03}" for i in range(201)],
            })

    def test_batch_lookup_results_preserve_order_and_never_autofill_many(self):
        request_rows = product_app.normalize_batch_lookup_rows([
            {"product_no": "P002", "brand": None},
            {"product_no": "P001", "brand": None},
            {"product_no": "P002", "brand": "山推"},
            {"product_no": "P999", "brand": None},
        ])
        database_rows = [
            current_product(1, "P001", "小松"),
            current_product(2, "P002", "小松"),
            current_product(3, "P002", "山推"),
        ]
        results = product_app.batch_lookup_result_rows(request_rows, database_rows)
        self.assertEqual(["P002", "P001", "P002", "P999"],
                         [row["query_product_no"] for row in results])
        self.assertEqual(2, results[0]["match_count"])
        self.assertTrue(results[0]["requires_brand"])
        self.assertIsNone(results[0]["product_id"])
        self.assertEqual(0, results[1]["query_validation"])
        self.assertEqual(1, results[1]["product_id"])
        self.assertEqual(0, results[2]["query_validation"])
        self.assertEqual(3, results[2]["product_id"])
        self.assertEqual("未找到该商品", results[3]["query_hint"])

    def test_batch_lookup_route_returns_equal_length_rows_in_input_order(self):
        database_rows = [
            current_product(1, "P001", "小松"),
            current_product(2, "P002", "小松"),
        ]
        with patch.object(product_app, "batch_lookup_rows", return_value=database_rows) as lookup:
            response = self.client.post(
                "/v1/products/batch-lookup",
                json={"product_nos": ["P002", "P001", "P002"]},
                headers={"Authorization": "Bearer read-token-with-at-least-32-characters"},
            )
        body = response.get_json()
        self.assertEqual(200, response.status_code)
        self.assertEqual(3, body["row_count"])
        self.assertEqual(["P002", "P001", "P002"],
                         [row["query_product_no"] for row in body["rows"]])
        lookup.assert_called_once_with(["P002", "P001", "P002"])

    def test_batch_lookup_invalid_row_is_displayable_and_skips_database_value(self):
        with patch.object(product_app, "batch_lookup_rows", return_value=[]) as lookup:
            response = self.client.post(
                "/v1/products/batch-lookup",
                json={"product_nos": ["abc-1", ""]},
                headers={"Authorization": "Bearer read-token-with-at-least-32-characters"},
            )
        body = response.get_json()
        self.assertEqual(200, response.status_code)
        self.assertEqual(2, body["pending_count"])
        self.assertIn("格式错误", body["rows"][0]["query_hint"])
        self.assertEqual("Product No不能为空", body["rows"][1]["query_hint"])
        lookup.assert_called_once_with([])

    def test_batch_lookup_requires_token_and_allows_preflight(self):
        self.assertEqual(401, self.client.post(
            "/v1/products/batch-lookup", json={"product_nos": ["P001"]},
        ).status_code)
        self.assertEqual(204, self.client.options("/v1/products/batch-lookup").status_code)

    def test_lookup_normalization_removes_all_whitespace(self):
        self.assertEqual(("B3.9 (M)", "B3.9(M)"),
                         product_app.normalize_lookup_product_no("B3.9 (M)"))
        raw, compact = product_app.normalize_lookup_product_no("S \t 108\u3000B-20")
        self.assertEqual("S \t 108\u3000B-20", raw)
        self.assertEqual("S108B-20", compact)
        self.assertEqual({
            "product_no_compact": "S108B-20",
            "product_no_no_hyphen": "S108B20",
            "product_no_reverse": "02-B801S",
            "product_no_inner": "108B-2",
        }, product_app.product_no_search_values(raw))

    def test_sales_space_only_difference_is_exact_and_skips_approximate_lookup(self):
        with patch.object(product_app, "lookup_rows", return_value=[current_product(product_no="S108B-20")]) as lookup, \
             patch.object(product_app, "approximate_lookup_rows") as approximate:
            response = self.client.post(
                "/v1/products/lookup", json={"product_no": "S   108 B-20"},
                headers={"Authorization": "Bearer read-token-with-at-least-32-characters"},
            )
        body = response.get_json()
        self.assertEqual(0, body["query_validation"])
        self.assertEqual("S108B-20", body["data"]["product_no"])
        self.assertEqual("S   108 B-20", body["product_no"])
        lookup.assert_called_once_with("S108B-20", None, False, None)
        approximate.assert_not_called()

    def test_approximate_payload_groups_brands_and_never_autofills(self):
        rows = [
            {**current_product(product_no="4974326X"), "match_priority": 3},
            {**current_product(2, brand="山推", product_no="4974326X"), "match_priority": 3},
            {**current_product(3, product_no="4974326FS"), "match_priority": 5},
        ]
        result = product_app.approximate_lookup_payload(rows, "4974326")
        self.assertFalse(result["found"])
        self.assertTrue(all(value is None for value in result["data"].values()))
        self.assertEqual(0, result["match_count"])
        self.assertEqual(2, result["approximate_candidate_count"])
        self.assertEqual("小松、山推", result["approximate_candidates"][0]["brand"])
        self.assertIn("4974326X｜小松、山推", result["approximate_candidates_text"])
        self.assertIn("正式零件号后缀多1位", result["approximate_candidates_text"])

    def test_sales_returns_approximate_candidates_only_after_exact_miss(self):
        approximate_row = {**current_product(product_no="4974326X"), "match_priority": 3}
        with patch.object(product_app, "lookup_rows", return_value=[]), \
             patch.object(product_app, "approximate_lookup_rows", return_value=[approximate_row]) as approximate:
            response = self.client.post(
                "/v1/products/lookup", json={"product_no": "4974326"},
                headers={"Authorization": "Bearer read-token-with-at-least-32-characters"},
            )
        body = response.get_json()
        self.assertEqual(1, body["approximate_candidate_count"])
        self.assertTrue(all(value is None for value in body["data"].values()))
        self.assertEqual(1, body["query_validation"])
        approximate.assert_called_once_with("4974326")

    def test_brand_query_does_not_enter_approximate_lookup(self):
        with patch.object(product_app, "lookup_rows", return_value=[]), \
             patch.object(product_app, "approximate_lookup_rows") as approximate:
            self.client.post(
                "/v1/products/lookup", json={"product_no": "4974326", "brand": "小松"},
                headers={"Authorization": "Bearer read-token-with-at-least-32-characters"},
            )
        approximate.assert_not_called()

    def test_sales_route_returns_multiple_brand_candidates(self):
        with patch.object(product_app, "lookup_rows", return_value=[current_product(), current_product(2, brand="山推")]):
            response = self.client.post("/v1/products/lookup", json={"product_no": "P001"},
                                        headers={"Authorization": "Bearer read-token-with-at-least-32-characters"})
        body = response.get_json()
        self.assertEqual(2, body["match_count"])
        self.assertEqual(1, body["query_validation"])
        self.assertTrue(body["requires_brand"])
        self.assertEqual("小松", body["data"]["brand"])

    def test_lookup_brand_returns_exact_single_result(self):
        with patch.object(product_app, "lookup_rows", return_value=[current_product(2, brand="山推")]) as lookup:
            response = self.client.post("/v1/products/lookup", json={"product_no": "P001", "brand": "山推"},
                                        headers={"Authorization": "Bearer read-token-with-at-least-32-characters"})
        body = response.get_json()
        self.assertEqual("山推", body["data"]["brand"])
        self.assertEqual(0, body["query_validation"])
        lookup.assert_called_once_with("P001", "山推", False, None)

    def test_lookup_wrong_brand_returns_specific_hint(self):
        with patch.object(product_app, "lookup_rows", return_value=[]):
            response = self.client.post(
                "/v1/products/maintenance-lookup",
                json={"product_no": "P001", "brand": "错误品牌"},
                headers={"Authorization": "Bearer read-token-with-at-least-32-characters"},
            )
        body = response.get_json()
        self.assertEqual(0, body["match_count"])
        self.assertEqual(1, body["query_validation"])
        self.assertEqual("品牌错误，请点击零件号，再重新选择候选品牌", body["query_hint"])

    def test_create_check_allows_missing_composite_key(self):
        with patch.object(product_app, "business_key_lookup_rows", return_value=[]) as lookup:
            response = self.client.post(
                "/v1/products/create-check",
                json={"product_no": "P001", "brand": "新品牌"},
                headers={"Authorization": "Bearer read-token-with-at-least-32-characters"},
            )
        body = response.get_json()
        self.assertEqual(200, response.status_code)
        self.assertTrue(body["success"])
        self.assertFalse(body["exists"])
        self.assertEqual(0, body["match_count"])
        self.assertEqual(0, body["create_validation"])
        self.assertEqual("P001", body["checked_product_no"])
        self.assertEqual("新品牌", body["checked_brand"])
        self.assertEqual("该Product No与品牌组合不存在，可以新增", body["query_hint"])
        lookup.assert_called_once_with("P001", "新品牌")

    def test_create_check_rejects_existing_composite_key_in_any_status(self):
        with patch.object(product_app, "business_key_lookup_rows",
                          return_value=[current_product(status="inactive")]) as lookup:
            response = self.client.post(
                "/v1/products/create-check",
                json={"product_no": "P001", "brand": "小松"},
                headers={"Authorization": "Bearer read-token-with-at-least-32-characters"},
            )
        body = response.get_json()
        self.assertTrue(body["exists"])
        self.assertEqual(1, body["match_count"])
        self.assertEqual(1, body["create_validation"])
        self.assertEqual("该Product No与品牌组合已存在，不允许重复新增", body["query_hint"])
        lookup.assert_called_once_with("P001", "小松")

    def test_create_check_incomplete_or_invalid_input_is_displayable(self):
        headers = {"Authorization": "Bearer read-token-with-at-least-32-characters"}
        incomplete = self.client.post(
            "/v1/products/create-check", json={"product_no": "P001", "brand": ""},
            headers=headers,
        ).get_json()
        invalid = self.client.post(
            "/v1/products/create-check", json={"product_no": "p001", "brand": "小松"},
            headers=headers,
        ).get_json()
        self.assertEqual(-1, incomplete["match_count"])
        self.assertEqual(1, incomplete["create_validation"])
        self.assertEqual("请填写Product No并选择品牌后查重", incomplete["query_hint"])
        self.assertEqual(-1, invalid["match_count"])
        self.assertEqual(1, invalid["create_validation"])
        self.assertEqual("Product No格式错误，只能使用数字、大写字母、-、空格、*、()或.",
                         invalid["query_hint"])

    def test_status_lookup_filters_by_operation(self):
        with patch.object(product_app, "lookup_rows", return_value=[current_product()]) as lookup:
            response = self.client.post(
                "/v1/products/maintenance-lookup",
                json={"product_no": "P001", "operation": "停用商品"},
                headers={"Authorization": "Bearer read-token-with-at-least-32-characters"},
            )
        self.assertEqual("active", response.get_json()["data"]["product_status"])
        lookup.assert_called_once_with("P001", None, True, "active")

        with patch.object(product_app, "lookup_rows", return_value=[current_product(status="inactive")]) as lookup:
            response = self.client.post(
                "/v1/products/maintenance-lookup",
                json={"product_no": "P001", "operation": "启用商品"},
                headers={"Authorization": "Bearer read-token-with-at-least-32-characters"},
            )
        self.assertEqual("inactive", response.get_json()["data"]["product_status"])
        lookup.assert_called_once_with("P001", None, True, "inactive")

    def test_status_lookup_accepts_legacy_reactivate_operation(self):
        with patch.object(product_app, "lookup_rows", return_value=[current_product(status="inactive")]) as lookup:
            response = self.client.post(
                "/v1/products/maintenance-lookup",
                json={"product_no": "P001", "operation": "恢复启用商品"},
                headers={"Authorization": "Bearer read-token-with-at-least-32-characters"},
            )
        self.assertEqual(200, response.status_code)
        self.assertEqual("inactive", response.get_json()["data"]["product_status"])
        lookup.assert_called_once_with("P001", None, True, "inactive")

    def test_status_lookup_wrong_current_state_returns_specific_hint(self):
        with patch.object(product_app, "lookup_rows", return_value=[]):
            deactivate = self.client.post(
                "/v1/products/maintenance-lookup",
                json={"product_no": "P001", "operation": "停用商品"},
                headers={"Authorization": "Bearer read-token-with-at-least-32-characters"},
            ).get_json()
            reactivate = self.client.post(
                "/v1/products/maintenance-lookup",
                json={"product_no": "P001", "operation": "启用商品"},
                headers={"Authorization": "Bearer read-token-with-at-least-32-characters"},
            ).get_json()
        self.assertEqual("停用商品操作只能查询当前状态为“已启用”的商品", deactivate["query_hint"])
        self.assertEqual("启用商品操作只能查询当前状态为“已停用”的商品", reactivate["query_hint"])

    def test_status_lookup_prioritizes_operation_hint_over_brand_hint(self):
        with patch.object(product_app, "lookup_rows", return_value=[]):
            body = self.client.post(
                "/v1/products/maintenance-lookup",
                json={"product_no": "P001", "brand": "测试品牌", "operation": "停用商品"},
                headers={"Authorization": "Bearer read-token-with-at-least-32-characters"},
            ).get_json()
        self.assertEqual("停用商品操作只能查询当前状态为“已启用”的商品", body["query_hint"])

    def test_status_lookup_rejects_invalid_operation_as_displayable_result(self):
        response = self.client.post(
            "/v1/products/maintenance-lookup",
            json={"product_no": "P001", "operation": "修改商品"},
            headers={"Authorization": "Bearer read-token-with-at-least-32-characters"},
        )
        body = response.get_json()
        self.assertEqual(200, response.status_code)
        self.assertFalse(body["success"])
        self.assertEqual("操作类型必须是停用商品或启用商品", body["query_hint"])

    def test_lookup_invalid_product_no_returns_query_hint(self):
        response = self.client.post(
            "/v1/products/maintenance-lookup",
            json={"product_no": "azaa"},
            headers={"Authorization": "Bearer read-token-with-at-least-32-characters"},
        )
        body = response.get_json()
        self.assertEqual(200, response.status_code)
        self.assertFalse(body["success"])
        self.assertEqual(0, body["match_count"])
        self.assertEqual(1, body["query_validation"])
        self.assertEqual("Product No格式错误，只能使用数字、大写字母、-、空格、*、()或.", body["query_hint"])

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
        fetch.assert_called_once_with(connection, "P001", None, False, None)

    def test_product_sql_uses_formal_table(self):
        sql = str(product_app.product_select_statement(False))
        self.assertIn("product_archive", sql)
        self.assertNotIn("FROM products", sql)
        self.assertIn("product_no_compact = :product_no", sql)
        self.assertIn("product_status = 'active'", sql)

    def test_batch_lookup_sql_is_exact_and_pre_migration003_compatible(self):
        sql = str(product_app.batch_product_select_statement())
        self.assertIn("product_no IN", sql)
        self.assertIn("product_status = 'active'", sql)
        self.assertNotIn("product_no_compact", sql)
        self.assertNotIn("product_no_no_hyphen", sql)
        self.assertNotIn("product_no_reverse", sql)
        self.assertNotIn("product_no_inner", sql)

    def test_brand_lookup_is_filtered_in_rds(self):
        sql = str(product_app.product_select_statement(False, by_brand=True))
        self.assertIn("brand = :brand", sql)
        self.assertIn("product_no_compact = :product_no", sql)

    def test_approximate_lookup_uses_bounded_indexable_searches(self):
        sql = str(product_app.approximate_product_select_statement())
        self.assertIn("product_no_no_hyphen=:query_no_hyphen", sql)
        self.assertIn("product_no_compact LIKE :query_prefix", sql)
        self.assertIn("product_no_reverse LIKE :query_reverse_prefix", sql)
        self.assertIn("product_no_inner=:query_compact", sql)
        self.assertIn("BETWEEN :query_length+1 AND :query_length+2", sql)
        self.assertIn("LIMIT 3", sql)

    def test_status_lookup_sql_filters_expected_status(self):
        sql = str(product_app.product_select_statement(True, expected_status="active"))
        self.assertIn("product_status = :expected_status", sql)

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
            ("delete", "/v1/webhooks/jdy/products/batch-delete", {"_id": "5", "delete_reason": "测试数据", "confirm_text": "确认永久删除", "items": [{"product_id": 1, "version": 1, "product_no": "P001"}]}),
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
