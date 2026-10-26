"""Optional MySQL 8 integration tests for the production schema.

These tests create and drop a uniquely named database. They are skipped unless
MYSQL_TEST_ALLOW_CREATE_DROP=YES and the MYSQL_TEST_* connection variables are
explicitly provided. Never point them at an account that may not create/drop a
temporary test database.
"""

import os
import re
import unittest
import uuid
from pathlib import Path

import pymysql


API_ROOT = Path(__file__).resolve().parents[1]
REQUIRED_ENV = (
    os.environ.get("MYSQL_TEST_ALLOW_CREATE_DROP") == "YES"
    and bool(os.environ.get("MYSQL_TEST_HOST"))
    and bool(os.environ.get("MYSQL_TEST_USER"))
)


def split_mysql_script(sql: str):
    """Split scripts that use the mysql client DELIMITER directive."""
    delimiter = ";"
    buffer = []
    for line in sql.splitlines():
        stripped = line.strip()
        if stripped.upper().startswith("DELIMITER "):
            delimiter = stripped.split(maxsplit=1)[1]
            continue
        buffer.append(line)
        statement = "\n".join(buffer).rstrip()
        if statement.endswith(delimiter):
            statement = statement[: -len(delimiter)].strip()
            if statement:
                yield statement
            buffer = []
    trailing = "\n".join(buffer).strip()
    if trailing:
        yield trailing


@unittest.skipUnless(REQUIRED_ENV, "需要显式配置临时 MySQL 8 集成测试环境")
class MySQLProductionSchemaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.database = f"codex_product_schema_{uuid.uuid4().hex[:12]}"
        cls.connection = pymysql.connect(
            host=os.environ["MYSQL_TEST_HOST"],
            port=int(os.environ.get("MYSQL_TEST_PORT", "3306")),
            user=os.environ["MYSQL_TEST_USER"],
            password=os.environ.get("MYSQL_TEST_PASSWORD", ""),
            charset="utf8mb4",
            autocommit=True,
        )
        cls._execute_script(API_ROOT / "schema.sql")
        cls._execute_script(API_ROOT / "import_product_archive.sql")

    @classmethod
    def tearDownClass(cls):
        if not hasattr(cls, "connection"):
            return
        try:
            with cls.connection.cursor() as cursor:
                cursor.execute(f"DROP DATABASE IF EXISTS `{cls.database}`")
        finally:
            cls.connection.close()

    @classmethod
    def _execute_script(cls, path: Path):
        sql = path.read_text(encoding="utf-8")
        sql = re.sub(r"`product_catalog`", f"`{cls.database}`", sql)
        with cls.connection.cursor() as cursor:
            for statement in split_mysql_script(sql):
                cursor.execute(statement)
                while cursor.nextset():
                    pass

    def call(self, procedure: str, batch_id: str):
        with self.connection.cursor() as cursor:
            cursor.callproc(procedure, (batch_id,))
            while cursor.nextset():
                pass

    def test_tables_indexes_and_category_seed(self):
        with self.connection.cursor() as cursor:
            cursor.execute(
                "SELECT table_name FROM information_schema.tables "
                "WHERE table_schema=%s",
                (self.database,),
            )
            tables = {row[0] for row in cursor.fetchall()}
            self.assertTrue({
                "stg_product_archive_import", "product_archive",
                "product_category_dictionary", "product_sync_events",
                "product_change_logs",
            }.issubset(tables))

            cursor.execute(
                "SELECT column_name FROM information_schema.statistics "
                "WHERE table_schema=%s AND table_name='product_archive' "
                "AND index_name='uk_product_brand_no' ORDER BY seq_in_index",
                (self.database,),
            )
            self.assertEqual(["brand", "product_no"], [row[0] for row in cursor.fetchall()])

            cursor.execute(
                "SELECT DISTINCT index_name FROM information_schema.statistics "
                "WHERE table_schema=%s AND table_name='product_archive' "
                "AND index_name LIKE 'idx_product_lookup_%%'",
                (self.database,),
            )
            self.assertEqual({
                "idx_product_lookup_compact", "idx_product_lookup_no_hyphen",
                "idx_product_lookup_reverse", "idx_product_lookup_inner",
            }, {row[0] for row in cursor.fetchall()})

            cursor.execute(f"SELECT COUNT(*) FROM `{self.database}`.`product_category_dictionary`")
            self.assertEqual(14, cursor.fetchone()[0])

    def test_composite_unique_key_allows_same_number_across_brands(self):
        insert_sql = (
            f"INSERT INTO `{self.database}`.`product_archive` "
            "(`category_l1`,`category_l2`,`brand`,`product_no`,`product_no_compact`,"
            "`product_no_no_hyphen`,`product_no_reverse`,`product_no_inner`,`product_name_zh`,`unit`) "
            "VALUES ('零件','其他',%s,'P-UNIQUE-001','P-UNIQUE-001','PUNIQUE001',"
            "'100-EUQINU-P','-UNIQUE-00','测试商品','件')"
        )
        with self.connection.cursor() as cursor:
            cursor.execute(insert_sql, ("品牌甲",))
            cursor.execute(insert_sql, ("品牌乙",))
            with self.assertRaises(pymysql.err.IntegrityError):
                cursor.execute(insert_sql, ("品牌甲",))

    def test_lookup_key_triggers_override_incorrect_internal_values(self):
        with self.connection.cursor() as cursor:
            # Wrong values must still be valid ASCII so charset conversion does
            # not reject the row before the BEFORE INSERT trigger can fix them.
            cursor.execute(
                f"INSERT INTO `{self.database}`.`product_archive` "
                "(`category_l1`,`category_l2`,`brand`,`product_no`,`product_no_compact`,"
                "`product_no_no_hyphen`,`product_no_reverse`,`product_no_inner`,"
                "`product_name_zh`,`unit`) VALUES "
                "('零件','其他','触发器测试','S 108-B','WRONG','WRONG','WRONG','WRONG','测试商品','件')"
            )
            cursor.execute(
                f"SELECT `product_no_compact`,`product_no_no_hyphen`,"
                f"`product_no_reverse`,`product_no_inner` "
                f"FROM `{self.database}`.`product_archive` "
                "WHERE `brand`='触发器测试' AND `product_no`='S 108-B'"
            )
            self.assertEqual(("S108-B", "S108B", "B-801S", "108-"), cursor.fetchone())

    def test_import_promotes_atomically_and_initializes_duplicate_flag_to_zero(self):
        batch_id = "integration-valid"
        insert_sql = (
            f"INSERT INTO `{self.database}`.`stg_product_archive_import` "
            "(`import_batch_id`,`source_row_no`,`raw_category_l1`,`raw_category_l2`,"
            "`raw_brand`,`raw_product_no`,`raw_product_name_zh`,`raw_unit`) "
            "VALUES (%s,%s,'零件','其他',%s,'P-IMPORT-001','导入测试','件')"
        )
        with self.connection.cursor() as cursor:
            cursor.execute(insert_sql, (batch_id, 2, "品牌丙"))
            cursor.execute(insert_sql, (batch_id, 3, "品牌丁"))
        self.call("validate_product_archive_import", batch_id)
        self.call("promote_product_archive_import", batch_id)
        with self.connection.cursor() as cursor:
            cursor.execute(
                f"SELECT COUNT(*), MIN(`is_duplicate_product_no`), "
                f"MAX(`is_duplicate_product_no`) "
                f"FROM `{self.database}`.`product_archive` WHERE `product_no`='P-IMPORT-001'"
            )
            self.assertEqual((2, 0, 0), cursor.fetchone())
            cursor.execute(
                f"SELECT `product_no_compact`,`product_no_no_hyphen`,"
                f"`product_no_reverse`,`product_no_inner` "
                f"FROM `{self.database}`.`product_archive` "
                "WHERE `product_no`='P-IMPORT-001' LIMIT 1"
            )
            self.assertEqual(
                ("P-IMPORT-001", "PIMPORT001", "100-TROPMI-P", "-IMPORT-00"),
                cursor.fetchone(),
            )

    def test_import_does_not_recalculate_preexisting_different_brand(self):
        batch_id = "integration-existing-brand"
        with self.connection.cursor() as cursor:
            cursor.execute(
                f"INSERT INTO `{self.database}`.`product_archive` "
                "(`category_l1`,`category_l2`,`brand`,`product_no`,`product_no_compact`,"
                "`product_no_no_hyphen`,`product_no_reverse`,`product_no_inner`,`product_name_zh`,`unit`,"
                "`is_duplicate_product_no`) "
                "VALUES ('零件','其他','既有品牌','P-IMPORT-EXISTING','P-IMPORT-EXISTING',"
                "'PIMPORTEXISTING','GNITSIXE-TROPMI-P','-IMPORT-EXISTIN','既有商品','件',0)"
            )
            cursor.execute(
                f"INSERT INTO `{self.database}`.`stg_product_archive_import` "
                "(`import_batch_id`,`source_row_no`,`raw_category_l1`,`raw_category_l2`,"
                "`raw_brand`,`raw_product_no`,`raw_product_name_zh`,`raw_unit`) "
                "VALUES (%s,2,'零件','其他','新品牌','P-IMPORT-EXISTING','导入商品','件')",
                (batch_id,),
            )
        self.call("validate_product_archive_import", batch_id)
        self.call("promote_product_archive_import", batch_id)
        with self.connection.cursor() as cursor:
            cursor.execute(
                f"SELECT COUNT(*), MIN(`is_duplicate_product_no`), "
                f"MAX(`is_duplicate_product_no`) "
                f"FROM `{self.database}`.`product_archive` "
                "WHERE `product_no`='P-IMPORT-EXISTING'"
            )
            self.assertEqual((2, 0, 0), cursor.fetchone())

    def test_import_failure_rolls_back_all_new_rows(self):
        batch_id = "integration-preinsert-rollback"
        trigger_name = "trg_import_preinsert_rollback"
        with self.connection.cursor() as cursor:
            cursor.execute(
                f"INSERT INTO `{self.database}`.`product_archive` "
                "(`category_l1`,`category_l2`,`brand`,`product_no`,`product_no_compact`,"
                "`product_no_no_hyphen`,`product_no_reverse`,`product_no_inner`,`product_name_zh`,`unit`,"
                "`is_duplicate_product_no`) "
                "VALUES ('零件','其他','回滚既有品牌','P-IMPORT-ROLLBACK','P-IMPORT-ROLLBACK',"
                "'PIMPORTROLLBACK','KCABLLOR-TROPMI-P','-IMPORT-ROLLBAC','既有商品','件',0)"
            )
            cursor.execute(
                f"INSERT INTO `{self.database}`.`stg_product_archive_import` "
                "(`import_batch_id`,`source_row_no`,`raw_category_l1`,`raw_category_l2`,"
                "`raw_brand`,`raw_product_no`,`raw_product_name_zh`,`raw_unit`) "
                "VALUES (%s,2,'零件','其他','回滚新品牌','P-IMPORT-ROLLBACK','导入商品','件')",
                (batch_id,),
            )
        self.call("validate_product_archive_import", batch_id)

        try:
            with self.connection.cursor() as cursor:
                cursor.execute(
                    f"CREATE TRIGGER `{self.database}`.`{trigger_name}` "
                    f"BEFORE INSERT ON `{self.database}`.`product_archive` "
                    "FOR EACH ROW BEGIN "
                    "IF NEW.`product_no` = 'P-IMPORT-ROLLBACK' THEN "
                    "SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'forced import rollback'; "
                    "END IF; END"
                )
            with self.assertRaises(pymysql.MySQLError):
                self.call("promote_product_archive_import", batch_id)
        finally:
            with self.connection.cursor() as cursor:
                cursor.execute(
                    f"DROP TRIGGER IF EXISTS `{self.database}`.`{trigger_name}`"
                )

        with self.connection.cursor() as cursor:
            cursor.execute(
                f"SELECT COUNT(*), MIN(`is_duplicate_product_no`) "
                f"FROM `{self.database}`.`product_archive` "
                "WHERE `product_no`='P-IMPORT-ROLLBACK'"
            )
            self.assertEqual((1, 0), cursor.fetchone())
            cursor.execute(
                f"SELECT COUNT(*) FROM `{self.database}`.`product_archive` "
                "WHERE `brand`='回滚新品牌' AND `product_no`='P-IMPORT-ROLLBACK'"
            )
            self.assertEqual(0, cursor.fetchone()[0])

    def test_invalid_batch_cannot_reach_formal_table(self):
        batch_id = "integration-invalid"
        with self.connection.cursor() as cursor:
            cursor.execute(
                f"INSERT INTO `{self.database}`.`stg_product_archive_import` "
                "(`import_batch_id`,`source_row_no`,`raw_category_l1`,`raw_category_l2`,"
                "`raw_brand`,`raw_product_no`,`raw_product_name_zh`,`raw_unit`) "
                "VALUES (%s,2,'零件','其他','品牌戊','lowercase-no','错误测试','件')",
                (batch_id,),
            )
        self.call("validate_product_archive_import", batch_id)
        with self.assertRaises(pymysql.MySQLError):
            self.call("promote_product_archive_import", batch_id)
        with self.connection.cursor() as cursor:
            cursor.execute(
                f"SELECT COUNT(*) FROM `{self.database}`.`product_archive` "
                "WHERE `product_no`='lowercase-no'"
            )
            self.assertEqual(0, cursor.fetchone()[0])


if __name__ == "__main__":
    unittest.main()
