import hashlib
import json
import os
import sys
import time
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch


PROJECT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_DIR))
os.environ.setdefault("DB_HOST", "127.0.0.1")
os.environ.setdefault("DB_PORT", "3306")
os.environ.setdefault("DB_NAME", "product_catalog")
os.environ.setdefault("DB_USER", "test")
os.environ.setdefault("DB_PASSWORD", "test")
os.environ.setdefault("READ_API_TOKEN", "read-token")
os.environ.setdefault("JDY_CREATE_SECRET", "create-secret")
os.environ.setdefault("JDY_MAINTAIN_SECRET", "maintain-secret")
os.environ.setdefault(
    "JDY_DEACTIVATE_SECRET", "deactivate-secret"
)

import app as product_app  # noqa: E402


def create_mapping():
    return {
        "subform": "_widget_items",
        "main": {},
        "row": {
            "product_no": "_widget_no",
            "product_name": "_widget_name",
        },
    }


def maintain_mapping():
    return {
        "subform": "_widget_items",
        "main": {"operation": "_widget_operation"},
        "row": {
            "product_no": "_widget_no",
            "current_product_name": "_widget_current_name",
            "new_product_name": "_widget_new_name",
            "original_updated_at": "_widget_updated_at",
            "original_version": "_widget_version",
        },
    }


def deactivate_mapping():
    return {
        "subform": "_widget_items",
        "main": {},
        "row": {
            "product_no": "_widget_no",
            "product_name": "_widget_name",
            "original_updated_at": "_widget_updated_at",
            "original_version": "_widget_version",
            "deactivation_reason": "_widget_reason",
        },
    }


class ProductApiTests(unittest.TestCase):
    def setUp(self):
        self.client = product_app.app.test_client()

    def signed_request(
        self, path, payload, secret, deliver_id="deliver-1"
    ):
        nonce = "nonce-1"
        timestamp = str(int(time.time()))
        signature = hashlib.sha1(
            f"{nonce}:{payload}:{secret}:{timestamp}".encode()
        ).hexdigest()
        return self.client.post(
            f"{path}?nonce={nonce}&timestamp={timestamp}",
            data=payload.encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "X-JDY-Signature": signature,
                "X-JDY-DeliverId": deliver_id,
            },
        )

    def test_parse_create_batch_from_wrapped_subform(self):
        data = {
            "_id": "request-1",
            "_widget_items": {
                "value": [
                    {
                        "_id": {"value": "row-1"},
                        "_widget_no": {"value": "0001"},
                        "_widget_name": {"value": "商品一"},
                    }
                ]
            },
        }
        batch = product_app.parse_batch_payload(
            data, "create", create_mapping()
        )
        self.assertEqual(batch["source_data_id"], "request-1")
        self.assertEqual(batch["rows"][0]["product_no"], "0001")
        self.assertEqual(batch["rows"][0]["product_name"], "商品一")

    def test_parse_maintain_rename_batch(self):
        data = {
            "_id": "request-2",
            "_widget_operation": "修改商品名称",
            "_widget_items": [
                {
                    "_widget_no": "P001",
                    "_widget_current_name": "旧名称",
                    "_widget_new_name": "新名称",
                    "_widget_updated_at": "2026-07-28T08:00:00",
                    "_widget_version": 3,
                }
            ],
        }
        batch = product_app.parse_batch_payload(
            data, "maintain", maintain_mapping()
        )
        self.assertEqual(batch["operation"], "rename")
        self.assertEqual(
            batch["rows"][0]["original_version"], 3
        )

    def test_parse_deactivate_requires_reason(self):
        data = {
            "_id": "request-3",
            "_widget_items": [
                {
                    "_widget_no": "P001",
                    "_widget_version": 1,
                    "_widget_reason": "",
                }
            ],
        }
        with self.assertRaises(product_app.BatchBusinessError) as ctx:
            product_app.parse_batch_payload(
                data, "deactivate", deactivate_mapping()
            )
        self.assertIn("停用原因不能为空", ctx.exception.errors[0])

    def test_batch_rejects_more_than_200_rows(self):
        data = {
            "_id": "request-4",
            "_widget_items": [
                {
                    "_widget_no": f"P{i:03}",
                    "_widget_name": "商品",
                }
                for i in range(201)
            ],
        }
        with self.assertRaises(product_app.BatchBusinessError) as ctx:
            product_app.parse_batch_payload(
                data, "create", create_mapping()
            )
        self.assertIn("最多允许200行", ctx.exception.errors[0])

    def test_batch_rejects_duplicate_product_no(self):
        data = {
            "_id": "request-5",
            "_widget_items": [
                {"_widget_no": "P001", "_widget_name": "A"},
                {"_widget_no": "P001", "_widget_name": "B"},
            ],
        }
        with self.assertRaises(product_app.BatchBusinessError) as ctx:
            product_app.parse_batch_payload(
                data, "create", create_mapping()
            )
        self.assertIn("第2行", ctx.exception.errors[0])

    def test_database_validation_create_rejects_inactive_existing(self):
        batch = {
            "action": "create",
            "operation": "create",
            "rows": [{"row_no": 1, "product_no": "P001"}],
        }
        errors = product_app.validate_database_state(
            batch,
            {
                "P001": {
                    "product_status": "inactive",
                    "version": 2,
                    "product_name": "旧商品",
                }
            },
        )
        self.assertIn("已存在且已停用", errors[0])

    def test_database_validation_rename_checks_version_and_name(self):
        batch = {
            "action": "maintain",
            "operation": "rename",
            "rows": [
                {
                    "row_no": 1,
                    "product_no": "P001",
                    "new_product_name": "旧名称",
                    "original_version": 2,
                },
                {
                    "row_no": 2,
                    "product_no": "P002",
                    "new_product_name": "新名称",
                    "original_version": 1,
                },
            ],
        }
        errors = product_app.validate_database_state(
            batch,
            {
                "P001": {
                    "product_status": "active",
                    "version": 2,
                    "product_name": "旧名称",
                },
                "P002": {
                    "product_status": "active",
                    "version": 2,
                    "product_name": "名称",
                },
            },
        )
        self.assertEqual(len(errors), 2)
        self.assertIn("名称相同", errors[0])
        self.assertIn("重新查询", errors[1])

    def test_database_validation_status_rules(self):
        reactivate = {
            "action": "maintain",
            "operation": "reactivate",
            "rows": [
                {
                    "row_no": 1,
                    "product_no": "P001",
                    "original_version": 1,
                }
            ],
        }
        deactivate = {
            "action": "deactivate",
            "operation": "deactivate",
            "rows": [
                {
                    "row_no": 1,
                    "product_no": "P002",
                    "original_version": 1,
                }
            ],
        }
        current = {
            "P001": {
                "product_status": "active",
                "version": 1,
                "product_name": "A",
            },
            "P002": {
                "product_status": "inactive",
                "version": 1,
                "product_name": "B",
            },
        }
        self.assertIn(
            "不是停用状态",
            product_app.validate_database_state(
                reactivate, current
            )[0],
        )
        self.assertIn(
            "已经停用",
            product_app.validate_database_state(
                deactivate, current
            )[0],
        )

    def test_lookup_requires_token(self):
        response = self.client.post(
            "/v1/products/lookup",
            json={"product_no": "P001"},
        )
        self.assertEqual(response.status_code, 401)

    def test_lookup_preflight_is_allowed(self):
        response = self.client.options(
            "/v1/products/maintenance-lookup"
        )
        self.assertEqual(response.status_code, 204)

    def test_sales_and_maintenance_use_different_scope(self):
        with patch.object(
            product_app, "fetch_product", return_value=None
        ) as fetch, patch.object(
            product_app.read_engine,
            "connect",
        ) as connect:
            connect.return_value.__enter__.return_value = (
                MagicMock()
            )
            headers = {
                "Authorization": "Bearer read-token"
            }
            self.client.post(
                "/v1/products/lookup",
                json={"product_no": "P001"},
                headers=headers,
            )
            self.assertFalse(fetch.call_args.args[2])
            self.client.post(
                "/v1/products/maintenance-lookup",
                json={"product_no": "P001"},
                headers=headers,
            )
            self.assertTrue(fetch.call_args.args[2])

    def test_invalid_webhook_signature_is_rejected(self):
        timestamp = str(int(time.time()))
        response = self.client.post(
            "/v1/webhooks/jdy/products/batch-create"
            f"?nonce=x&timestamp={timestamp}",
            data='{"op":"data_create","data":{}}',
            headers={
                "X-JDY-Signature": "bad",
                "X-JDY-DeliverId": "d",
                "Content-Type": "application/json",
            },
        )
        self.assertEqual(response.status_code, 401)

    def test_signed_create_route_dispatches_batch(self):
        os.environ["JDY_CREATE_FORM_MAP"] = json.dumps(
            create_mapping()
        )
        payload = json.dumps(
            {
                "op": "data_create",
                "data": {
                    "_id": "request-1",
                    "_widget_items": [
                        {
                            "_widget_no": "P001",
                            "_widget_name": "商品",
                        }
                    ],
                },
            },
            ensure_ascii=False,
            separators=(",", ":"),
        )
        with patch.object(
            product_app,
            "process_batch_event",
            return_value={
                "success": True,
                "duplicate": False,
                "count": 1,
                "errors": [],
            },
        ), patch.object(
            product_app, "update_jdy_sync_result"
        ):
            response = self.signed_request(
                "/v1/webhooks/jdy/products/batch-create",
                payload,
                "create-secret",
            )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(
            response.get_json()["business_success"]
        )

    def test_jdy_result_writeback_updates_only_main_fields(self):
        os.environ["JDY_API_KEY"] = "api-key"
        os.environ["JDY_APP_ID"] = "app-id"
        os.environ["JDY_CREATE_ENTRY_ID"] = "entry-id"
        os.environ["JDY_CREATE_RESULT_FIELD_MAP"] = json.dumps(
            {
                "sync_status": "_widget_status",
                "success_count": "_widget_count",
                "error_detail": "_widget_error",
                "synced_at": "_widget_time",
                "deliver_id": "_widget_deliver_id",
            }
        )
        with patch.object(
            product_app.requests, "post"
        ) as post:
            post.return_value.raise_for_status.return_value = None
            product_app.update_jdy_sync_result(
                "create",
                "data-id",
                "同步失败",
                0,
                ["第2行：Product No已存在"],
                "deliver-id",
                total_count=200,
            )

        request_json = post.call_args.kwargs["json"]
        self.assertEqual(
            request_json["data_id"], "data-id"
        )
        self.assertFalse(request_json["is_start_trigger"])
        self.assertNotIn("_widget_items", request_json["data"])
        error_value = request_json["data"][
            "_widget_error"
        ]["value"]
        self.assertIn("本批次共200行", error_value)
        self.assertEqual(
            post.call_args.kwargs["headers"]["Authorization"],
            "Bearer api-key",
        )

    def test_jdy_result_writeback_failure_is_retryable(self):
        os.environ["JDY_API_KEY"] = "api-key"
        os.environ["JDY_APP_ID"] = "app-id"
        os.environ["JDY_CREATE_ENTRY_ID"] = "entry-id"
        os.environ["JDY_CREATE_RESULT_FIELD_MAP"] = json.dumps(
            {
                "sync_status": "_widget_status",
                "success_count": "_widget_count",
                "error_detail": "_widget_error",
                "synced_at": "_widget_time",
                "deliver_id": "_widget_deliver_id",
            }
        )
        with patch.object(
            product_app.requests, "post"
        ) as post:
            post.side_effect = (
                product_app.requests.RequestException("timeout")
            )
            with self.assertRaises(
                product_app.InfrastructureError
            ):
                product_app.update_jdy_sync_result(
                    "create",
                    "data-id",
                    "同步成功",
                    1,
                    [],
                    "deliver-id",
                    total_count=1,
                )

    def test_business_failure_returns_200_for_jdy(self):
        os.environ["JDY_CREATE_FORM_MAP"] = json.dumps(
            create_mapping()
        )
        payload = json.dumps(
            {
                "op": "data_create",
                "data": {
                    "_id": "request-failed",
                    "_widget_items": [
                        {
                            "_widget_no": "P001",
                            "_widget_name": "商品",
                        }
                    ],
                },
            },
            ensure_ascii=False,
            separators=(",", ":"),
        )
        with patch.object(
            product_app,
            "process_batch_event",
            return_value={
                "success": False,
                "duplicate": False,
                "count": 0,
                "errors": ["第1行：Product No已存在"],
            },
        ), patch.object(
            product_app, "update_jdy_sync_result"
        ):
            response = self.signed_request(
                "/v1/webhooks/jdy/products/batch-create",
                payload,
                "create-secret",
            )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(
            response.get_json()["business_success"]
        )

    def test_maintain_and_deactivate_routes_dispatch(self):
        cases = [
            {
                "path": (
                    "/v1/webhooks/jdy/products/"
                    "batch-maintain"
                ),
                "secret": "maintain-secret",
                "mapping_env": "JDY_MAINTAIN_FORM_MAP",
                "mapping": maintain_mapping(),
                "data": {
                    "_id": "maintain-request",
                    "_widget_operation": "恢复启用商品",
                    "_widget_items": [
                        {
                            "_widget_no": "P001",
                            "_widget_version": 2,
                        }
                    ],
                },
                "operation": "reactivate",
            },
            {
                "path": (
                    "/v1/webhooks/jdy/products/"
                    "batch-deactivate"
                ),
                "secret": "deactivate-secret",
                "mapping_env": "JDY_DEACTIVATE_FORM_MAP",
                "mapping": deactivate_mapping(),
                "data": {
                    "_id": "deactivate-request",
                    "_widget_items": [
                        {
                            "_widget_no": "P002",
                            "_widget_version": 4,
                            "_widget_reason": "停售",
                        }
                    ],
                },
                "operation": "deactivate",
            },
        ]
        for case in cases:
            with self.subTest(path=case["path"]):
                os.environ[case["mapping_env"]] = json.dumps(
                    case["mapping"]
                )
                payload = json.dumps(
                    {
                        "op": "data_create",
                        "data": case["data"],
                    },
                    ensure_ascii=False,
                    separators=(",", ":"),
                )
                with patch.object(
                    product_app,
                    "process_batch_event",
                    return_value={
                        "success": True,
                        "duplicate": False,
                        "count": 1,
                        "errors": [],
                    },
                ) as process, patch.object(
                    product_app, "update_jdy_sync_result"
                ):
                    response = self.signed_request(
                        case["path"],
                        payload,
                        case["secret"],
                        deliver_id=case["operation"],
                    )
                self.assertEqual(response.status_code, 200)
                batch = process.call_args.args[0]
                self.assertEqual(
                    batch["operation"], case["operation"]
                )

    def test_unknown_webhook_event_is_ignored(self):
        payload = json.dumps(
            {"op": "data_update", "data": {}},
            separators=(",", ":"),
        )
        with patch.object(
            product_app, "process_batch_event"
        ) as process:
            response = self.signed_request(
                "/v1/webhooks/jdy/products/batch-create",
                payload,
                "create-secret",
            )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.get_json()["ignored"])
        process.assert_not_called()

    def test_database_failure_returns_503_for_retry(self):
        os.environ["JDY_CREATE_FORM_MAP"] = json.dumps(
            create_mapping()
        )
        payload = json.dumps(
            {
                "op": "data_create",
                "data": {
                    "_id": "request-error",
                    "_widget_items": [
                        {
                            "_widget_no": "P001",
                            "_widget_name": "商品",
                        }
                    ],
                },
            },
            ensure_ascii=False,
            separators=(",", ":"),
        )
        with patch.object(
            product_app,
            "process_batch_event",
            side_effect=product_app.InfrastructureError(
                "temporary"
            ),
        ):
            response = self.signed_request(
                "/v1/webhooks/jdy/products/batch-create",
                payload,
                "create-secret",
            )
        self.assertEqual(response.status_code, 503)


if __name__ == "__main__":
    unittest.main()
