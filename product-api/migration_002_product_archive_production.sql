-- migration_002：旧测试表 products 到正式表 product_archive 的受控迁移参考
--
-- 重要：企业正式 RDS 是空库时不要执行本文件，直接执行 schema.sql。
-- 本文件仅用于需要保留旧测试数据的环境。它不会删除或改名 products，便于回退。
-- 前置条件：
--   1. 已创建备份；
--   2. 已执行新版 schema.sql，product_archive 必须为空；
--   3. 旧 products 表结构与 migration_001_product_sync.sql 完成后的结构一致；
--   4. 人工填写 legacy_product_migration_map 中的品牌、分类和单位。

USE `product_catalog`;

CREATE TABLE IF NOT EXISTS `legacy_product_migration_map` (
    `legacy_product_id` BIGINT UNSIGNED NOT NULL,
    `brand`             VARCHAR(64) NULL COMMENT '必须人工确认，不允许推断',
    `category_l1`       VARCHAR(32) NULL,
    `category_l2`       VARCHAR(64) NULL,
    `unit`              VARCHAR(32) NULL,
    `migration_note`    VARCHAR(500) NULL,
    `updated_at`        DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6)
                                  ON UPDATE CURRENT_TIMESTAMP(6),
    PRIMARY KEY (`legacy_product_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci
  COMMENT='旧测试商品迁移人工映射；迁移验收后可归档';

-- 生成待补充映射模板；重复执行不会覆盖人工填写结果。
INSERT INTO `legacy_product_migration_map` (`legacy_product_id`)
SELECT `p`.`product_id`
FROM `products` AS `p`
LEFT JOIN `legacy_product_migration_map` AS `m`
  ON `m`.`legacy_product_id` = `p`.`product_id`
WHERE `m`.`legacy_product_id` IS NULL;

-- 先查询并人工补齐以下结果；任何一列为空都会阻止正式迁移。
SELECT `m`.*
FROM `legacy_product_migration_map` AS `m`
WHERE NULLIF(TRIM(`m`.`brand`), '') IS NULL
   OR NULLIF(TRIM(`m`.`category_l1`), '') IS NULL
   OR NULLIF(TRIM(`m`.`category_l2`), '') IS NULL
   OR NULLIF(TRIM(`m`.`unit`), '') IS NULL
ORDER BY `m`.`legacy_product_id`;

DROP PROCEDURE IF EXISTS `migrate_legacy_products_to_archive`;
DELIMITER $$
CREATE PROCEDURE `migrate_legacy_products_to_archive`()
BEGIN
    DECLARE `v_legacy_count` BIGINT UNSIGNED DEFAULT 0;
    DECLARE `v_archive_count` BIGINT UNSIGNED DEFAULT 0;
    DECLARE `v_invalid_count` BIGINT UNSIGNED DEFAULT 0;
    DECLARE `v_inserted_count` BIGINT UNSIGNED DEFAULT 0;

    DECLARE EXIT HANDLER FOR SQLEXCEPTION
    BEGIN
        ROLLBACK;
        RESIGNAL;
    END;

    START TRANSACTION;

    SELECT COUNT(*) INTO `v_archive_count` FROM `product_archive`;
    IF `v_archive_count` <> 0 THEN
        SIGNAL SQLSTATE '45000'
          SET MESSAGE_TEXT = '迁移已停止：product_archive 必须为空';
    END IF;

    SELECT COUNT(*) INTO `v_legacy_count` FROM `products`;
    IF `v_legacy_count` = 0 THEN
        SIGNAL SQLSTATE '45000'
          SET MESSAGE_TEXT = '迁移已停止：旧 products 表没有数据';
    END IF;

    SELECT COUNT(*) INTO `v_invalid_count`
    FROM `products` AS `p`
    LEFT JOIN `legacy_product_migration_map` AS `m`
      ON `m`.`legacy_product_id` = `p`.`product_id`
    WHERE `m`.`legacy_product_id` IS NULL
       OR NULLIF(TRIM(`m`.`brand`), '') IS NULL
       OR NULLIF(TRIM(`m`.`category_l1`), '') IS NULL
       OR NULLIF(TRIM(`m`.`category_l2`), '') IS NULL
       OR NULLIF(TRIM(`m`.`unit`), '') IS NULL
       OR NULLIF(TRIM(`p`.`product_no`), '') IS NULL
       OR NOT REGEXP_LIKE(TRIM(`p`.`product_no`), '^[0-9A-Z *-]{1,64}$', 'c')
       OR NULLIF(TRIM(`p`.`product_name`), '') IS NULL
       OR `p`.`product_status` NOT IN ('active', 'inactive');

    IF `v_invalid_count` <> 0 THEN
        SIGNAL SQLSTATE '45000'
          SET MESSAGE_TEXT = '迁移已停止：映射或旧商品字段仍有无效记录';
    END IF;

    SELECT COUNT(*) INTO `v_invalid_count`
    FROM (
        SELECT `m`.`brand`, `p`.`product_no`, COUNT(*) AS `row_count`
        FROM `products` AS `p`
        JOIN `legacy_product_migration_map` AS `m`
          ON `m`.`legacy_product_id` = `p`.`product_id`
        GROUP BY `m`.`brand`, `p`.`product_no`
        HAVING COUNT(*) > 1
    ) AS `duplicate_business_keys`;

    IF `v_invalid_count` <> 0 THEN
        SIGNAL SQLSTATE '45000'
          SET MESSAGE_TEXT = '迁移已停止：映射后存在重复的品牌和 Product No';
    END IF;

    INSERT INTO `product_archive` (
        `product_id`, `category_l1`, `category_l2`, `brand`, `product_no`,
        `product_no_compact`, `product_no_no_hyphen`, `product_no_reverse`, `product_no_inner`,
        `product_name_zh`, `unit`, `product_status`, `version`, `source_form`,
        `source_data_id`, `last_deliver_id`, `created_by`, `updated_by`,
        `created_at`, `updated_at`, `is_duplicate_product_no`
    )
    SELECT
        `p`.`product_id`, TRIM(`m`.`category_l1`), TRIM(`m`.`category_l2`),
        TRIM(`m`.`brand`), TRIM(`p`.`product_no`),
        REPLACE(TRIM(`p`.`product_no`), ' ', ''),
        REPLACE(REPLACE(TRIM(`p`.`product_no`), ' ', ''), '-', ''),
        REVERSE(REPLACE(TRIM(`p`.`product_no`), ' ', '')),
        CASE
          WHEN CHAR_LENGTH(REPLACE(TRIM(`p`.`product_no`), ' ', '')) >= 2
          THEN SUBSTRING(REPLACE(TRIM(`p`.`product_no`), ' ', ''), 2,
                         CHAR_LENGTH(REPLACE(TRIM(`p`.`product_no`), ' ', '')) - 2)
          ELSE ''
        END,
        TRIM(`p`.`product_name`),
        TRIM(`m`.`unit`), `p`.`product_status`, GREATEST(`p`.`version`, 1),
        `p`.`source_form`, `p`.`source_data_id`, `p`.`last_deliver_id`,
        'migration_002', COALESCE(`p`.`updated_by`, 'migration_002'),
        `p`.`created_at`, `p`.`updated_at`, 0
    FROM `products` AS `p`
    JOIN `legacy_product_migration_map` AS `m`
      ON `m`.`legacy_product_id` = `p`.`product_id`
    ORDER BY `p`.`product_id`;

    SET `v_inserted_count` = ROW_COUNT();
    IF `v_inserted_count` <> `v_legacy_count` THEN
        SIGNAL SQLSTATE '45000'
          SET MESSAGE_TEXT = '迁移已停止：写入数量与旧表数量不一致';
    END IF;

    UPDATE `product_archive` AS `p`
    JOIN (
        SELECT `product_no`, COUNT(*) AS `match_count`
        FROM `product_archive`
        GROUP BY `product_no`
    ) AS `c` ON `c`.`product_no` = `p`.`product_no`
    SET `p`.`is_duplicate_product_no` = (`c`.`match_count` > 1);

    COMMIT;
END$$
DELIMITER ;

-- 人工补齐映射并确认备份后，显式执行：
-- CALL `migrate_legacy_products_to_archive`();

-- 验收：两表数量应一致，且以下异常数均为 0。
SELECT
    (SELECT COUNT(*) FROM `products`) AS `legacy_count`,
    (SELECT COUNT(*) FROM `product_archive`) AS `archive_count`;

SELECT COUNT(*) AS `duplicate_business_key_count`
FROM (
    SELECT `brand`, `product_no`
    FROM `product_archive`
    GROUP BY `brand`, `product_no`
    HAVING COUNT(*) > 1
) AS `d`;

-- 回退：FC 未切换前无需处理；FC 已切换时先恢复旧 FC 版本，使其继续读取 products。
-- 本脚本不会删除、改名或更新 products。确认长期稳定后再由 DBA 单独归档旧表。
