"""Optional end-to-end transaction tests against an isolated MySQL 8 database."""

import os
import re
import unittest
import uuid
from pathlib import Path

import pymysql
from sqlalchemy import URL, create_engine, text

os.environ.setdefault("DB_HOST", "127.0.0.1")
os.environ.setdefault("DB_NAME", "product_catalog")
for role in ("READ", "WRITE", "DELETE"):
    os.environ.setdefault(f"{role}_DB_USER", "test-user")
    os.environ.setdefault(f"{role}_DB_PASSWORD", "test-password")

import app as product_app
from test_schema_mysql import split_mysql_script


API_ROOT = Path(__file__).resolve().parents[1]
ENABLED = (
    os.environ.get("MYSQL_TEST_ALLOW_CREATE_DROP") == "YES"
    and bool(os.environ.get("MYSQL_TEST_HOST"))
    and bool(os.environ.get("MYSQL_TEST_USER"))
)


def create_batch(rows):
    return {"source_data_id": "mysql-integration", "action": "create",
            "operation": "create", "operation_reason": "", "rows": rows}


def create_row(row_no, brand, product_no="TX-001"):
    return {"row_no": row_no, "product_no": product_no, "category_l1": "零件",
            "category_l2": "其他", "brand": brand, "replace_no": None,
            "product_name_en": None, "product_name_zh": f"{brand}测试商品",
            "minimum_order_qty": None, "unit": "件", "equipment_model": None,
            "equipment_serial_no": None, "engine_model": None, "sales_order_no": None,
            "engine_serial_no": None, "origin": None, "remark": None}


@unittest.skipUnless(ENABLED, "需要显式配置临时 MySQL 8 集成测试环境")
class MySQLApplicationTransactionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.database = f"codex_product_app_{uuid.uuid4().hex[:12]}"
        cls.admin = pymysql.connect(
            host=os.environ["MYSQL_TEST_HOST"], port=int(os.getenv("MYSQL_TEST_PORT", "3306")),
            user=os.environ["MYSQL_TEST_USER"], password=os.getenv("MYSQL_TEST_PASSWORD", ""),
            charset="utf8mb4", autocommit=True,
        )
        sql = (API_ROOT / "schema.sql").read_text(encoding="utf-8")
        sql = re.sub(r"`product_catalog`", f"`{cls.database}`", sql)
        with cls.admin.cursor() as cursor:
            for statement in split_mysql_script(sql):
                cursor.execute(statement)
                while cursor.nextset():
                    pass
        url = URL.create(
            "mysql+pymysql", username=os.environ["MYSQL_TEST_USER"],
            password=os.getenv("MYSQL_TEST_PASSWORD", ""), host=os.environ["MYSQL_TEST_HOST"],
            port=int(os.getenv("MYSQL_TEST_PORT", "3306")), database=cls.database,
        )
        cls.engine = create_engine(url, pool_pre_ping=True)
        cls.old_write, cls.old_delete = product_app.write_engine, product_app.delete_engine
        product_app.write_engine = cls.engine
        product_app.delete_engine = cls.engine

    @classmethod
    def tearDownClass(cls):
        if not hasattr(cls, "admin"):
            return
        product_app.write_engine, product_app.delete_engine = cls.old_write, cls.old_delete
        cls.engine.dispose()
        try:
            with cls.admin.cursor() as cursor:
                cursor.execute(f"DROP DATABASE IF EXISTS `{cls.database}`")
        finally:
            cls.admin.close()

    def setUp(self):
        with self.engine.begin() as connection:
            connection.execute(text("DELETE FROM product_change_logs"))
            connection.execute(text("DELETE FROM product_sync_events"))
            connection.execute(text("DELETE FROM product_archive"))

    def seed_two_brands(self, deliver_id):
        batch = create_batch([create_row(1, "品牌甲"), create_row(2, "品牌乙")])
        result = product_app.process_batch_event(batch, deliver_id, "tester", {"seed": True})
        self.assertTrue(result["success"])

    def test_create_duplicate_flags_audit_and_idempotent_replay(self):
        batch = create_batch([create_row(1, "品牌甲"), create_row(2, "品牌乙")])
        first = product_app.process_batch_event(batch, "tx-create", "tester", {"payload": 1})
        replay = product_app.process_batch_event(batch, "tx-create", "tester", {"payload": 1})
        self.assertTrue(first["success"])
        self.assertTrue(replay["duplicate"])
        with self.engine.connect() as connection:
            rows = connection.execute(text(
                "SELECT is_duplicate_product_no,version FROM product_archive "
                "WHERE product_no='TX-001' ORDER BY brand"
            )).all()
            self.assertEqual([(1, 1), (1, 1)], [tuple(row) for row in rows])
            self.assertGreaterEqual(connection.execute(text(
                "SELECT COUNT(*) FROM product_change_logs WHERE deliver_id='tx-create'"
            )).scalar_one(), 2)

    def test_one_invalid_row_rolls_back_whole_business_batch(self):
        self.seed_two_brands("seed-invalid-batch")
        batch = create_batch([create_row(1, "品牌甲"), create_row(2, "品牌丙", "TX-NEW")])
        result = product_app.process_batch_event(batch, "tx-failed", "tester", {"payload": 2})
        self.assertFalse(result["success"])
        with self.engine.connect() as connection:
            self.assertEqual(0, connection.execute(text(
                "SELECT COUNT(*) FROM product_archive WHERE product_no='TX-NEW'"
            )).scalar_one())
            self.assertEqual("failed", connection.execute(text(
                "SELECT status FROM product_sync_events WHERE deliver_id='tx-failed'"
            )).scalar_one())

    def test_update_status_and_permanent_delete_preserve_audit(self):
        self.seed_two_brands("seed-update-delete")
        with self.engine.connect() as connection:
            current = dict(connection.execute(text(
                "SELECT * FROM product_archive WHERE brand='品牌甲' AND product_no='TX-001'"
            )).mappings().one())
        update_row = create_row(1, "品牌甲")
        update_row.update({"product_id": current["product_id"], "version": current["version"],
                           "product_name_zh": "更新后的名称"})
        update_batch = {"source_data_id": "u", "action": "update", "operation": "update",
                        "operation_reason": "", "rows": [update_row]}
        updated = product_app.process_batch_event(update_batch, "tx-update", "tester", {})
        self.assertTrue(updated["success"])
        status_batch = {"source_data_id": "s", "action": "status", "operation": "deactivate",
                        "operation_reason": "停售", "rows": [{"row_no": 1,
                        "product_id": current["product_id"], "product_no": "TX-001", "version": 2}]}
        self.assertTrue(product_app.process_batch_event(status_batch, "tx-status", "tester", {})["success"])
        delete_batch = {"source_data_id": "d", "action": "delete", "operation": "delete",
                        "operation_reason": "删除测试数据", "rows": [{"row_no": 1,
                        "product_id": current["product_id"], "product_no": "TX-001", "version": 3}]}
        self.assertTrue(product_app.process_batch_event(delete_batch, "tx-delete", "tester", {})["success"])
        with self.engine.connect() as connection:
            self.assertEqual(0, connection.execute(text(
                "SELECT COUNT(*) FROM product_archive WHERE product_id=:id"
            ), {"id": current["product_id"]}).scalar_one())
            before_json = connection.execute(text(
                "SELECT before_data FROM product_change_logs "
                "WHERE deliver_id='tx-delete' AND action='delete'"
            )).scalar_one()
            self.assertIn("更新后的名称", str(before_json))


if __name__ == "__main__":
    unittest.main()
