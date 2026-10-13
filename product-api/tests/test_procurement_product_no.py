"""Product No rules shared by development and the pre-migration003 delivery."""

import importlib.util
import os
from pathlib import Path
import unittest
from unittest.mock import patch

import test_app as fixtures


SNAPSHOT_PATH = Path(__file__).resolve().parents[2] / "02-当前版本/FC代码/app.py"
spec = importlib.util.spec_from_file_location("procurement_delivery_app", SNAPSHOT_PATH)
delivery_app = importlib.util.module_from_spec(spec)
spec.loader.exec_module(delivery_app)
MODULES = (fixtures.product_app, delivery_app)
ALLOWED = ("ISC8.3-285", "000123", "NTA855-D(M)", "0001-A * B")
FORBIDDEN = ("ISC8/3-285", "ISC8_3-285", "isc8.3-285", "ISC８.3-285",
             "ISC8．3-285", "ISC8（3）", "零件1", "ISC8\n3", "ISC8\t3")


class ProcurementProductNoTests(unittest.TestCase):
    def headers(self):
        return {"Authorization": "Bearer " + os.environ["READ_API_TOKEN"]}

    def test_notice_examples_are_preserved_as_text(self):
        for module in MODULES:
            for number in ALLOWED:
                with self.subTest(module=module.__name__, number=number):
                    self.assertEqual(number, module.normalize_product_no(number))
            self.assertEqual("ISC8.3-285", module.normalize_product_no(" ISC8.3-285 "))

    def test_forbidden_characters_and_length_are_rejected(self):
        for module in MODULES:
            for number in FORBIDDEN + ("", "A" * 65):
                with self.subTest(module=module.__name__, number=number):
                    with self.assertRaises(ValueError):
                        module.normalize_product_no(number)
            self.assertEqual("A" * 64, module.normalize_product_no("A" * 64))

    def test_all_five_maintenance_forms_accept_dot_and_parentheses(self):
        for module in MODULES:
            for form in ("create", "update", "status", "low_frequency", "delete"):
                for number in ("ISC8.3-285", "NTA855-D(M)"):
                    with self.subTest(module=module.__name__, form=form, number=number):
                        row = fixtures.create_row(number)
                        row.update(product_id=8, version=3)
                        data = {"_id": "notice-regression", "items": [row],
                                "operation": "停用商品", "operation_reason": "测试原因",
                                "delete_reason": "测试原因", "confirm_text": "确认永久删除"}
                        batch = module.parse_batch_payload(data, form, module.default_mapping(form))
                        self.assertEqual(number, batch["rows"][0]["product_no"])

    def test_invalid_row_still_rejects_whole_maintenance_batch(self):
        for module in MODULES:
            for form in ("create", "update", "status", "low_frequency", "delete"):
                with self.subTest(module=module.__name__, form=form):
                    good = fixtures.create_row("ISC8.3-285")
                    good.update(product_id=8, version=3)
                    bad = fixtures.create_row("ISC8/3-285")
                    bad.update(product_id=9, version=3)
                    data = {"_id": "notice-invalid-row", "items": [good, bad], "operation": "停用商品",
                            "operation_reason": "测试原因", "delete_reason": "测试原因",
                            "confirm_text": "确认永久删除"}
                    with self.assertRaises(module.BatchBusinessError) as error:
                        module.parse_batch_payload(data, form, module.default_mapping(form))
                    self.assertEqual(1, len(error.exception.errors))
                    self.assertIn("第2行", error.exception.errors[0])

    def test_create_check_and_queries_accept_reported_number(self):
        number = "ISC8.3-285"
        for module in MODULES:
            client = module.app.test_client()
            lookup_name = "business_key_lookup_rows" if hasattr(module, "business_key_lookup_rows") else "lookup_rows"
            with self.subTest(module=module.__name__, route="create-check"):
                with patch.object(module, lookup_name, return_value=[]) as lookup:
                    result = client.post("/v1/products/create-check",
                                         json={"product_no": number, "brand": "康明斯"},
                                         headers=self.headers()).get_json()
                self.assertTrue(result["success"])
                self.assertEqual(0, result["create_validation"])
                self.assertEqual(number, lookup.call_args.args[0])
            for route in ("lookup", "maintenance-lookup"):
                with self.subTest(module=module.__name__, route=route):
                    with patch.object(module, "lookup_rows", return_value=[fixtures.current_product(product_no=number)]):
                        result = client.post("/v1/products/" + route,
                                             json={"product_no": number}, headers=self.headers()).get_json()
                    self.assertTrue(result["found"])
                    self.assertEqual(number, result["data"]["product_no"])
            with patch.object(module, "batch_lookup_rows", return_value=[fixtures.current_product(product_no=number)]):
                result = client.post("/v1/products/batch-lookup",
                                     json={"product_nos": [number]}, headers=self.headers()).get_json()
            self.assertEqual(0, result["rows"][0]["query_validation"])

    def test_format_hints_include_new_notice_characters(self):
        for module in MODULES:
            client = module.app.test_client()
            for route in ("create-check", "lookup", "maintenance-lookup"):
                with self.subTest(module=module.__name__, route=route):
                    result = client.post("/v1/products/" + route,
                                         json={"product_no": "ISC8/3-285", "brand": "康明斯"},
                                         headers=self.headers()).get_json()
                    self.assertIn("()", result["query_hint"])
                    self.assertIn(".", result["query_hint"])
            with patch.object(module, "batch_lookup_rows", return_value=[]) as lookup:
                result = client.post("/v1/products/batch-lookup",
                                     json={"product_nos": ["ISC8/3-285"]}, headers=self.headers()).get_json()
            lookup.assert_called_once_with([])
            self.assertIn("()", result["rows"][0]["query_hint"])
            self.assertIn(".", result["rows"][0]["query_hint"])
