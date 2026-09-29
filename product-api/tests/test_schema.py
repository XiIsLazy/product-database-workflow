import re
import unittest
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[2]
API_ROOT = PROJECT_ROOT / "product-api"


def read_sql(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def compact(sql: str) -> str:
    return re.sub(r"\s+", " ", sql).lower()


class ProductionSchemaContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.schema = read_sql(API_ROOT / "schema.sql")
        cls.root_schema = read_sql(PROJECT_ROOT / "商品档案建表_MySQL8.sql")
        cls.schema_compact = compact(cls.schema)
        cls.root_schema_compact = compact(cls.root_schema)

    def test_both_full_schema_files_define_required_tables(self):
        required_tables = {
            "stg_product_archive_import",
            "product_archive",
            "product_category_dictionary",
            "product_sync_events",
            "product_change_logs",
        }
        for sql in (self.schema_compact, self.root_schema_compact):
            for table in required_tables:
                self.assertRegex(sql, rf"create table(?: if not exists)? `{table}`|create table(?: if not exists)? {table}")

    def test_product_archive_uses_internal_key_and_composite_business_key(self):
        for sql in (self.schema_compact, self.root_schema_compact):
            self.assertIn("primary key (`product_id`)", sql)
            self.assertIn("unique key `uk_product_brand_no` (`brand`, `product_no`)", sql)
            self.assertNotRegex(sql, r"unique key `?uk_product_no`? \(`?product_no`?\)")

    def test_product_archive_has_frozen_formal_fields(self):
        required_columns = {
            "product_id", "company_code", "category_l1", "category_l2", "brand",
            "product_no", "product_no_compact", "product_no_no_hyphen",
            "product_no_reverse", "product_no_inner", "replace_no",
            "product_name_en", "product_name_zh",
            "minimum_order_qty", "unit", "equipment_model", "equipment_serial_no",
            "engine_model", "sales_order_no", "engine_serial_no", "origin", "remark",
            "photo_ref", "video_ref", "length_mm", "width_mm", "height_mm",
            "weight_kg", "volume_m3", "hs_code", "initial_inventory_qty",
            "reference_oem_retail_price", "reference_aftermarket_retail_price",
            "price_snapshot_at", "price_source", "is_duplicate_product_no",
            "product_status", "version", "source_form", "source_data_id",
            "last_deliver_id", "created_by", "updated_by", "created_at", "updated_at",
        }
        for sql in (self.schema, self.root_schema):
            for column in required_columns:
                self.assertRegex(sql, rf"(?m)^\s*`?{column}`?\s+")
            self.assertNotRegex(sql, r"(?m)^\s*`?brand_code`?\s+")

    def test_product_no_indexes_and_control_constraints_exist(self):
        for sql in (self.schema_compact, self.root_schema_compact):
            self.assertIn("key `idx_product_no_status` (`product_no`, `product_status`)", sql)
            self.assertIn("key `idx_product_no_brand_status` (`product_no`, `brand`, `product_status`)", sql)
            self.assertIn("key `idx_product_lookup_compact` (`product_no_compact`, `product_status`, `brand`)", sql)
            self.assertIn("key `idx_product_lookup_no_hyphen` (`product_no_no_hyphen`, `product_status`)", sql)
            self.assertIn("key `idx_product_lookup_reverse` (`product_no_reverse`, `product_status`)", sql)
            self.assertIn("key `idx_product_lookup_inner` (`product_no_inner`, `product_status`)", sql)
            self.assertIn("key `idx_product_duplicate` (`is_duplicate_product_no`, `product_no`)", sql)
            self.assertIn("check (`product_status` in ('active', 'inactive'))", sql)
            self.assertIn("check (`is_duplicate_product_no` in (0, 1))", sql)
            self.assertIn("create trigger `trg_product_archive_lookup_keys_bi`", sql)
            self.assertIn("create trigger `trg_product_archive_lookup_keys_bu`", sql)

    def test_category_dictionary_has_all_fourteen_pairs_without_foreign_key(self):
        expected_pairs = {
            ("零件", "发动机零件"), ("零件", "设备零件"), ("零件", "其他"),
            ("设备", "发电机组"), ("设备", "挖掘机"), ("设备", "装载机"),
            ("设备", "矿卡"), ("设备", "推土机"), ("设备", "其他"),
            ("发动机", "船用发动机"), ("发动机", "工程机械发动机"),
            ("发动机", "发电用发动机"), ("发动机", "泵用发动机"),
            ("发动机", "其他"),
        }
        for sql in (self.schema, self.root_schema):
            actual_pairs = set(re.findall(r"\('([^']+)',\s*'([^']+)',\s*1,\s*\d+\)", sql))
            self.assertEqual(expected_pairs, actual_pairs)
            self.assertNotIn("foreign key", compact(sql))

    def test_idempotency_and_change_audit_contract(self):
        for sql in (self.schema_compact, self.root_schema_compact):
            self.assertIn("unique key `uk_sync_deliver_id` (`deliver_id`)", sql)
            self.assertIn("`db_committed_at`", sql)
            self.assertIn("`callback_completed_at`", sql)
            self.assertIn("`before_data` json", sql)
            self.assertIn("`after_data` json", sql)
            self.assertIn("`changed_fields` json", sql)

    def test_staging_keeps_import_trace_but_formal_table_does_not(self):
        for sql in (self.schema_compact, self.root_schema_compact):
            self.assertIn("`import_batch_id`", sql)
            self.assertIn("`source_row_no`", sql)
            self.assertIn("`validation_status`", sql)
            self.assertIn(
                "key `idx_stg_batch_product_no` (`import_batch_id`, `raw_product_no`)",
                sql,
            )
            self.assertIn(
                "key `idx_stg_batch_brand_product_no` (`import_batch_id`, `raw_brand`, `raw_product_no`)",
                sql,
            )
            self.assertNotRegex(sql, r"create table(?: if not exists)? `?product_media`?")


class MigrationAndImportContractTests(unittest.TestCase):
    def test_reference_migration_is_gated_and_preserves_legacy_table(self):
        sql = compact(read_sql(API_ROOT / "migration_002_product_archive_production.sql"))
        self.assertIn("legacy_product_migration_map", sql)
        self.assertIn("signal sqlstate '45000'", sql)
        self.assertNotIn("drop table products", sql)
        self.assertNotIn("rename table products", sql)
        self.assertIn("start transaction", sql)

    def test_import_script_validates_then_promotes_atomically(self):
        sql = compact(read_sql(API_ROOT / "import_product_archive.sql"))
        self.assertIn("signal sqlstate '45000'", sql)
        self.assertIn("start transaction", sql)
        self.assertIn("commit", sql)
        self.assertIn("regexp_like", sql)
        self.assertIn("uk_product_brand_no", compact(read_sql(API_ROOT / "schema.sql")))
        self.assertIn("is_duplicate_product_no", sql)
        self.assertIn("product_category_dictionary", sql)
        self.assertIn("^[0-9a-z *().-]{1,64}$", sql)
        self.assertNotIn("if((select count(*) from `stg_product_archive_import`", sql)

        promote_sql = sql[sql.index("create procedure `promote_product_archive_import`"):]
        insert_position = promote_sql.index("insert into `product_archive`")
        commit_position = promote_sql.index("commit", insert_position)
        self.assertNotIn("tmp_import_product_no_counts", promote_sql)
        self.assertIn("0, 'active', 1, 'dms_initial_import', 'dms_initial_import'", promote_sql)
        self.assertIn("`product_no_compact`", promote_sql)
        self.assertIn("`product_no_no_hyphen`", promote_sql)
        self.assertIn("`product_no_reverse`", promote_sql)
        self.assertIn("`product_no_inner`", promote_sql)
        self.assertNotIn(
            "update `product_archive`",
            promote_sql[:commit_position],
            "临时快速导入不得重算或更新 product_archive 的重复标记",
        )

    def test_pre_migration_import_uses_legacy_columns_and_keeps_safety_checks(self):
        source = read_sql(API_ROOT / "promote_product_archive_import_pre_migration003.sql")
        sql = compact(source)
        self.assertTrue(source.startswith("CREATE PROCEDURE "))
        self.assertTrue(source.rstrip().endswith("END;"))
        self.assertNotIn("delimiter", sql)
        self.assertNotIn("drop procedure", sql)
        self.assertIn("promote_product_archive_import_pre_migration003", sql)
        self.assertIn("start transaction", sql)
        self.assertIn("rollback", sql)
        self.assertIn("commit", sql)
        self.assertIn("`validation_status` <> 'valid'", sql)
        self.assertIn("正式表出现相同品牌和 product no", sql)
        self.assertIn("`v_inserted_count` <> `v_total_count`", sql)
        self.assertIn("`inserted_count`", sql)
        self.assertIn("information_schema`.`columns`", sql)
        insert_sql = sql[sql.index("insert into `product_archive`"):]
        for column in (
            "product_no_compact", "product_no_no_hyphen",
            "product_no_reverse", "product_no_inner",
        ):
            self.assertNotIn(column, insert_sql)
        self.assertIn("nullif(trim(`s`.`raw_reference_oem_retail_price`), '')", insert_sql)
        self.assertNotIn("update `product_archive`", insert_sql)

    def test_lookup_search_key_migration_backfills_and_indexes_existing_rows(self):
        sql = compact(read_sql(API_ROOT / "migration_003_product_lookup_search_keys.sql"))
        for column in (
            "product_no_compact", "product_no_no_hyphen",
            "product_no_reverse", "product_no_inner",
        ):
            self.assertIn(f"`{column}`", sql)
        self.assertIn("update `product_archive`", sql)
        self.assertIn("replace(`product_no`, ' ', '')", sql)
        self.assertIn("reverse(replace(`product_no`, ' ', ''))", sql)
        self.assertIn("analyze table `product_archive`", sql)
        self.assertIn("get_lock('product_catalog.product_lookup_search_keys_v3', 0)", sql)
        self.assertIn("limit p_batch_size", sql)
        self.assertIn("create trigger `trg_product_archive_lookup_keys_bi`", sql)
        self.assertIn("create trigger `trg_product_archive_lookup_keys_bu`", sql)
        self.assertIn("signal sqlstate '45000'", sql)
        self.assertIn("updated_rows_this_run", sql)
        self.assertIn("valid_lookup_trigger_count", sql)
        self.assertLess(
            sql.index("if `v_invalid_rows` <> 0"),
            sql.index("modify column `product_no_compact`"),
            "必须先硬校验，再把检索字段改为NOT NULL",
        )


if __name__ == "__main__":
    unittest.main()
