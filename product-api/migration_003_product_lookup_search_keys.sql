-- 为既有 product_archive 一键增加销售查询内部检索值、自动维护触发器和索引。
-- 适用：已经按旧 schema.sql 建表的企业 RDS MySQL 8.0。
-- 不适用：企业空库应直接执行新版 schema.sql。
--
-- 正式执行硬前置：
-- 1. 已创建执行前 RDS 手动备份，并记录备份时间；
-- 2. production 仍指向旧 FC 版本，迁移完成前不上传或切换新版 FC；
-- 3. 在低使用量窗口执行，确认 RDS CPU、IOPS、可用空间和连接数正常；
-- 4. 执行账号具有 SELECT、UPDATE、ALTER、INDEX、TRIGGER、CREATE ROUTINE、EXECUTE 权限；
-- 5. DMS 目标库已人工确认是 product_catalog，禁止在名称相似的测试库或其他业务库执行。
--
-- 特性：
-- - 整份脚本可一次执行；重复执行不会重复添加字段或索引；
-- - 按 product_id 每批 10000 行独立提交，避免单个百万行 UPDATE 长事务；
-- - 永久触发器覆盖迁移期间及以后所有新增/修改，兼容旧 FC 和新版 FC；
-- - 校验失败使用 SIGNAL 中止，不会继续设置 NOT NULL 或创建索引；
-- - DDL 不具备事务回滚能力；发生错误时停止操作并保留现场，不要直接删字段，必要时用RDS备份恢复。

USE `product_catalog`;
SET NAMES utf8mb4;
SET SESSION `innodb_lock_wait_timeout` = 30;
SET SESSION `lock_wait_timeout` = 30;

-- 可按正式库负载调小；不建议大于20000。
SET @lookup_migration_batch_size = 10000;

-- 第一阶段：只补齐缺失字段。字段先允许NULL，保证旧FC在回填期间仍可写入。
DROP PROCEDURE IF EXISTS `ensure_product_lookup_search_columns`;
DELIMITER $$
CREATE PROCEDURE `ensure_product_lookup_search_columns`()
BEGIN
    DECLARE `v_lock_acquired` INT DEFAULT 0;
    DECLARE `v_column_ddl` TEXT DEFAULT 'ALTER TABLE `product_archive` ';
    DECLARE `v_separator` VARCHAR(2) DEFAULT '';
    DECLARE EXIT HANDLER FOR SQLEXCEPTION
    BEGIN
        DO RELEASE_LOCK('product_catalog.product_lookup_search_keys_v3');
        RESIGNAL;
    END;

    SELECT GET_LOCK('product_catalog.product_lookup_search_keys_v3', 0)
      INTO `v_lock_acquired`;
    IF `v_lock_acquired` <> 1 THEN
        SIGNAL SQLSTATE '45000'
          SET MESSAGE_TEXT = '迁移已停止：另一个检索字段迁移正在执行';
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM `information_schema`.`columns`
        WHERE `table_schema` = DATABASE()
          AND `table_name` = 'product_archive'
          AND `column_name` = 'product_no_compact'
    ) THEN
        SET `v_column_ddl` = CONCAT(`v_column_ddl`, `v_separator`,
          'ADD COLUMN `product_no_compact` VARCHAR(64) CHARACTER SET ascii COLLATE ascii_bin NULL COMMENT ''内部检索：去除全部空格'' AFTER `product_no`');
        SET `v_separator` = ', ';
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM `information_schema`.`columns`
        WHERE `table_schema` = DATABASE()
          AND `table_name` = 'product_archive'
          AND `column_name` = 'product_no_no_hyphen'
    ) THEN
        SET `v_column_ddl` = CONCAT(`v_column_ddl`, `v_separator`,
          'ADD COLUMN `product_no_no_hyphen` VARCHAR(64) CHARACTER SET ascii COLLATE ascii_bin NULL COMMENT ''内部检索：去空格和连字符'' AFTER `product_no_compact`');
        SET `v_separator` = ', ';
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM `information_schema`.`columns`
        WHERE `table_schema` = DATABASE()
          AND `table_name` = 'product_archive'
          AND `column_name` = 'product_no_reverse'
    ) THEN
        SET `v_column_ddl` = CONCAT(`v_column_ddl`, `v_separator`,
          'ADD COLUMN `product_no_reverse` VARCHAR(64) CHARACTER SET ascii COLLATE ascii_bin NULL COMMENT ''内部检索：去空格后倒序'' AFTER `product_no_no_hyphen`');
        SET `v_separator` = ', ';
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM `information_schema`.`columns`
        WHERE `table_schema` = DATABASE()
          AND `table_name` = 'product_archive'
          AND `column_name` = 'product_no_inner'
    ) THEN
        SET `v_column_ddl` = CONCAT(`v_column_ddl`, `v_separator`,
          'ADD COLUMN `product_no_inner` VARCHAR(64) CHARACTER SET ascii COLLATE ascii_bin NULL COMMENT ''内部检索：去空格后删除首尾字符'' AFTER `product_no_reverse`');
        SET `v_separator` = ', ';
    END IF;

    IF `v_separator` <> '' THEN
        SET @product_lookup_column_ddl = `v_column_ddl`;
        PREPARE product_lookup_column_statement FROM @product_lookup_column_ddl;
        EXECUTE product_lookup_column_statement;
        DEALLOCATE PREPARE product_lookup_column_statement;
    END IF;

    DO RELEASE_LOCK('product_catalog.product_lookup_search_keys_v3');
END$$
DELIMITER ;

CALL `ensure_product_lookup_search_columns`();
DROP PROCEDURE `ensure_product_lookup_search_columns`;

-- 第二阶段：永久维护检索值。旧FC未传这些字段时，触发器仍会自动补齐。
DROP TRIGGER IF EXISTS `trg_product_archive_lookup_keys_bi`;
DROP TRIGGER IF EXISTS `trg_product_archive_lookup_keys_bu`;
DELIMITER $$
CREATE TRIGGER `trg_product_archive_lookup_keys_bi`
BEFORE INSERT ON `product_archive`
FOR EACH ROW
BEGIN
    DECLARE `v_compact` VARCHAR(64);
    SET `v_compact` = REPLACE(NEW.`product_no`, ' ', '');
    SET NEW.`product_no_compact` = `v_compact`;
    SET NEW.`product_no_no_hyphen` = REPLACE(`v_compact`, '-', '');
    SET NEW.`product_no_reverse` = REVERSE(`v_compact`);
    SET NEW.`product_no_inner` = CASE
      WHEN CHAR_LENGTH(`v_compact`) >= 2
      THEN SUBSTRING(`v_compact`, 2, CHAR_LENGTH(`v_compact`) - 2)
      ELSE ''
    END;
END$$

CREATE TRIGGER `trg_product_archive_lookup_keys_bu`
BEFORE UPDATE ON `product_archive`
FOR EACH ROW
BEGIN
    DECLARE `v_compact` VARCHAR(64);
    SET `v_compact` = REPLACE(NEW.`product_no`, ' ', '');
    SET NEW.`product_no_compact` = `v_compact`;
    SET NEW.`product_no_no_hyphen` = REPLACE(`v_compact`, '-', '');
    SET NEW.`product_no_reverse` = REVERSE(`v_compact`);
    SET NEW.`product_no_inner` = CASE
      WHEN CHAR_LENGTH(`v_compact`) >= 2
      THEN SUBSTRING(`v_compact`, 2, CHAR_LENGTH(`v_compact`) - 2)
      ELSE ''
    END;
END$$
DELIMITER ;

-- 第三阶段：小批量回填、硬校验、非空约束和索引。
DROP PROCEDURE IF EXISTS `migrate_product_lookup_search_keys`;
DELIMITER $$
CREATE PROCEDURE `migrate_product_lookup_search_keys`(IN `p_batch_size` INT UNSIGNED)
BEGIN
    DECLARE `v_lock_acquired` INT DEFAULT 0;
    DECLARE `v_last_product_id` BIGINT UNSIGNED DEFAULT 0;
    DECLARE `v_batch_end_product_id` BIGINT UNSIGNED DEFAULT NULL;
    DECLARE `v_updated_rows` BIGINT UNSIGNED DEFAULT 0;
    DECLARE `v_invalid_rows` BIGINT UNSIGNED DEFAULT 0;
    DECLARE `v_nullable_columns` INT DEFAULT 0;
    DECLARE `v_index_columns` VARCHAR(255) DEFAULT NULL;
    DECLARE `v_index_ddl` TEXT DEFAULT 'ALTER TABLE `product_archive` ';
    DECLARE `v_separator` VARCHAR(2) DEFAULT '';
    DECLARE `v_valid_index_count` INT DEFAULT 0;
    DECLARE `v_valid_trigger_count` INT DEFAULT 0;
    DECLARE `v_error_message` VARCHAR(128) DEFAULT '';

    DECLARE EXIT HANDLER FOR SQLEXCEPTION
    BEGIN
        ROLLBACK;
        DO RELEASE_LOCK('product_catalog.product_lookup_search_keys_v3');
        RESIGNAL;
    END;

    IF `p_batch_size` IS NULL OR `p_batch_size` < 1000 OR `p_batch_size` > 20000 THEN
        SIGNAL SQLSTATE '45000'
          SET MESSAGE_TEXT = '迁移已停止：批大小必须在1000到20000之间';
    END IF;

    SELECT GET_LOCK('product_catalog.product_lookup_search_keys_v3', 0)
      INTO `v_lock_acquired`;
    IF `v_lock_acquired` <> 1 THEN
        SIGNAL SQLSTATE '45000'
          SET MESSAGE_TEXT = '迁移已停止：另一个检索字段迁移正在执行';
    END IF;

    backfill_loop: LOOP
        SET `v_batch_end_product_id` = NULL;
        SELECT MAX(`batch_rows`.`product_id`)
          INTO `v_batch_end_product_id`
        FROM (
            SELECT `product_id`
            FROM `product_archive`
            WHERE `product_id` > `v_last_product_id`
            ORDER BY `product_id`
            LIMIT p_batch_size
        ) AS `batch_rows`;

        IF `v_batch_end_product_id` IS NULL THEN
            LEAVE backfill_loop;
        END IF;

        START TRANSACTION;
        UPDATE `product_archive`
        SET `product_no_compact` = REPLACE(`product_no`, ' ', ''),
            `product_no_no_hyphen` = REPLACE(REPLACE(`product_no`, ' ', ''), '-', ''),
            `product_no_reverse` = REVERSE(REPLACE(`product_no`, ' ', '')),
            `product_no_inner` = CASE
              WHEN CHAR_LENGTH(REPLACE(`product_no`, ' ', '')) >= 2
              THEN SUBSTRING(
                  REPLACE(`product_no`, ' ', ''), 2,
                  CHAR_LENGTH(REPLACE(`product_no`, ' ', '')) - 2
              )
              ELSE ''
            END
        WHERE `product_id` > `v_last_product_id`
          AND `product_id` <= `v_batch_end_product_id`
          AND NOT (
              `product_no_compact` <=> REPLACE(`product_no`, ' ', '')
              AND `product_no_no_hyphen` <=> REPLACE(REPLACE(`product_no`, ' ', ''), '-', '')
              AND `product_no_reverse` <=> REVERSE(REPLACE(`product_no`, ' ', ''))
              AND `product_no_inner` <=> CASE
                WHEN CHAR_LENGTH(REPLACE(`product_no`, ' ', '')) >= 2
                THEN SUBSTRING(
                    REPLACE(`product_no`, ' ', ''), 2,
                    CHAR_LENGTH(REPLACE(`product_no`, ' ', '')) - 2
                )
                ELSE ''
              END
          );
        SET `v_updated_rows` = `v_updated_rows` + ROW_COUNT();
        COMMIT;

        SET `v_last_product_id` = `v_batch_end_product_id`;
        DO SLEEP(0.02);
    END LOOP;

    SELECT COUNT(*)
      INTO `v_invalid_rows`
    FROM `product_archive`
    WHERE `product_no_compact` IS NULL
       OR `product_no_compact` = ''
       OR NOT (`product_no_compact` <=> REPLACE(`product_no`, ' ', ''))
       OR NOT (`product_no_no_hyphen` <=> REPLACE(REPLACE(`product_no`, ' ', ''), '-', ''))
       OR NOT (`product_no_reverse` <=> REVERSE(REPLACE(`product_no`, ' ', '')))
       OR NOT (`product_no_inner` <=> CASE
            WHEN CHAR_LENGTH(REPLACE(`product_no`, ' ', '')) >= 2
            THEN SUBSTRING(
                REPLACE(`product_no`, ' ', ''), 2,
                CHAR_LENGTH(REPLACE(`product_no`, ' ', '')) - 2
            )
            ELSE ''
          END);

    IF `v_invalid_rows` <> 0 THEN
        SET `v_error_message` = CONCAT(
            '迁移已停止：仍有', `v_invalid_rows`, '行检索值为空或不一致'
        );
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = `v_error_message`;
    END IF;

    SELECT COUNT(*)
      INTO `v_nullable_columns`
    FROM `information_schema`.`columns`
    WHERE `table_schema` = DATABASE()
      AND `table_name` = 'product_archive'
      AND `column_name` IN (
          'product_no_compact', 'product_no_no_hyphen',
          'product_no_reverse', 'product_no_inner'
      )
      AND `is_nullable` = 'YES';

    IF `v_nullable_columns` > 0 THEN
        ALTER TABLE `product_archive`
            MODIFY COLUMN `product_no_compact`
              VARCHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL
              COMMENT '内部检索：去除全部空格',
            MODIFY COLUMN `product_no_no_hyphen`
              VARCHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL
              COMMENT '内部检索：去空格和连字符',
            MODIFY COLUMN `product_no_reverse`
              VARCHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL
              COMMENT '内部检索：去空格后倒序',
            MODIFY COLUMN `product_no_inner`
              VARCHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL
              COMMENT '内部检索：去空格后删除首尾字符';
    END IF;

    -- 已有同名但定义错误的索引也会在同一次ALTER TABLE中重建。
    SELECT GROUP_CONCAT(`column_name` ORDER BY `seq_in_index` SEPARATOR ',')
      INTO `v_index_columns`
    FROM `information_schema`.`statistics`
    WHERE `table_schema` = DATABASE()
      AND `table_name` = 'product_archive'
      AND `index_name` = 'idx_product_lookup_compact';
    IF `v_index_columns` IS NULL THEN
        SET `v_index_ddl` = CONCAT(`v_index_ddl`, `v_separator`,
            'ADD KEY `idx_product_lookup_compact` (`product_no_compact`,`product_status`,`brand`)');
        SET `v_separator` = ', ';
    ELSEIF `v_index_columns` <> 'product_no_compact,product_status,brand' THEN
        SET `v_index_ddl` = CONCAT(`v_index_ddl`, `v_separator`,
            'DROP INDEX `idx_product_lookup_compact`, ADD KEY `idx_product_lookup_compact` (`product_no_compact`,`product_status`,`brand`)');
        SET `v_separator` = ', ';
    END IF;

    SET `v_index_columns` = NULL;
    SELECT GROUP_CONCAT(`column_name` ORDER BY `seq_in_index` SEPARATOR ',')
      INTO `v_index_columns`
    FROM `information_schema`.`statistics`
    WHERE `table_schema` = DATABASE()
      AND `table_name` = 'product_archive'
      AND `index_name` = 'idx_product_lookup_no_hyphen';
    IF `v_index_columns` IS NULL THEN
        SET `v_index_ddl` = CONCAT(`v_index_ddl`, `v_separator`,
            'ADD KEY `idx_product_lookup_no_hyphen` (`product_no_no_hyphen`,`product_status`)');
        SET `v_separator` = ', ';
    ELSEIF `v_index_columns` <> 'product_no_no_hyphen,product_status' THEN
        SET `v_index_ddl` = CONCAT(`v_index_ddl`, `v_separator`,
            'DROP INDEX `idx_product_lookup_no_hyphen`, ADD KEY `idx_product_lookup_no_hyphen` (`product_no_no_hyphen`,`product_status`)');
        SET `v_separator` = ', ';
    END IF;

    SET `v_index_columns` = NULL;
    SELECT GROUP_CONCAT(`column_name` ORDER BY `seq_in_index` SEPARATOR ',')
      INTO `v_index_columns`
    FROM `information_schema`.`statistics`
    WHERE `table_schema` = DATABASE()
      AND `table_name` = 'product_archive'
      AND `index_name` = 'idx_product_lookup_reverse';
    IF `v_index_columns` IS NULL THEN
        SET `v_index_ddl` = CONCAT(`v_index_ddl`, `v_separator`,
            'ADD KEY `idx_product_lookup_reverse` (`product_no_reverse`,`product_status`)');
        SET `v_separator` = ', ';
    ELSEIF `v_index_columns` <> 'product_no_reverse,product_status' THEN
        SET `v_index_ddl` = CONCAT(`v_index_ddl`, `v_separator`,
            'DROP INDEX `idx_product_lookup_reverse`, ADD KEY `idx_product_lookup_reverse` (`product_no_reverse`,`product_status`)');
        SET `v_separator` = ', ';
    END IF;

    SET `v_index_columns` = NULL;
    SELECT GROUP_CONCAT(`column_name` ORDER BY `seq_in_index` SEPARATOR ',')
      INTO `v_index_columns`
    FROM `information_schema`.`statistics`
    WHERE `table_schema` = DATABASE()
      AND `table_name` = 'product_archive'
      AND `index_name` = 'idx_product_lookup_inner';
    IF `v_index_columns` IS NULL THEN
        SET `v_index_ddl` = CONCAT(`v_index_ddl`, `v_separator`,
            'ADD KEY `idx_product_lookup_inner` (`product_no_inner`,`product_status`)');
        SET `v_separator` = ', ';
    ELSEIF `v_index_columns` <> 'product_no_inner,product_status' THEN
        SET `v_index_ddl` = CONCAT(`v_index_ddl`, `v_separator`,
            'DROP INDEX `idx_product_lookup_inner`, ADD KEY `idx_product_lookup_inner` (`product_no_inner`,`product_status`)');
        SET `v_separator` = ', ';
    END IF;

    IF `v_separator` <> '' THEN
        SET @product_lookup_index_ddl = `v_index_ddl`;
        PREPARE product_lookup_index_statement FROM @product_lookup_index_ddl;
        EXECUTE product_lookup_index_statement;
        DEALLOCATE PREPARE product_lookup_index_statement;
    END IF;

    SELECT COUNT(*)
      INTO `v_valid_index_count`
    FROM (
        SELECT `index_name`,
               GROUP_CONCAT(`column_name` ORDER BY `seq_in_index` SEPARATOR ',') AS `columns`
        FROM `information_schema`.`statistics`
        WHERE `table_schema` = DATABASE()
          AND `table_name` = 'product_archive'
          AND `index_name` IN (
              'idx_product_lookup_compact', 'idx_product_lookup_no_hyphen',
              'idx_product_lookup_reverse', 'idx_product_lookup_inner'
          )
        GROUP BY `index_name`
        HAVING (`index_name` = 'idx_product_lookup_compact'
                AND `columns` = 'product_no_compact,product_status,brand')
            OR (`index_name` = 'idx_product_lookup_no_hyphen'
                AND `columns` = 'product_no_no_hyphen,product_status')
            OR (`index_name` = 'idx_product_lookup_reverse'
                AND `columns` = 'product_no_reverse,product_status')
            OR (`index_name` = 'idx_product_lookup_inner'
                AND `columns` = 'product_no_inner,product_status')
    ) AS `valid_indexes`;

    IF `v_valid_index_count` <> 4 THEN
        SIGNAL SQLSTATE '45000'
          SET MESSAGE_TEXT = '迁移已停止：四个检索索引未全部按预期创建';
    END IF;

    SELECT COUNT(*)
      INTO `v_valid_trigger_count`
    FROM `information_schema`.`triggers`
    WHERE `trigger_schema` = DATABASE()
      AND `event_object_table` = 'product_archive'
      AND (
          (`trigger_name` = 'trg_product_archive_lookup_keys_bi'
           AND `action_timing` = 'BEFORE' AND `event_manipulation` = 'INSERT')
          OR
          (`trigger_name` = 'trg_product_archive_lookup_keys_bu'
           AND `action_timing` = 'BEFORE' AND `event_manipulation` = 'UPDATE')
      );

    IF `v_valid_trigger_count` <> 2 THEN
        SIGNAL SQLSTATE '45000'
          SET MESSAGE_TEXT = '迁移已停止：两个检索值维护触发器未全部按预期创建';
    END IF;

    ANALYZE TABLE `product_archive`;
    DO RELEASE_LOCK('product_catalog.product_lookup_search_keys_v3');

    SELECT 'SUCCESS' AS `migration_status`,
           `v_updated_rows` AS `updated_rows_this_run`,
           (SELECT COUNT(*) FROM `product_archive`) AS `product_row_count`,
           `v_valid_index_count` AS `valid_lookup_index_count`,
           `v_valid_trigger_count` AS `valid_lookup_trigger_count`,
           'product_no_compact, product_no_no_hyphen, product_no_reverse, product_no_inner'
             AS `lookup_columns`;
END$$
DELIMITER ;

CALL `migrate_product_lookup_search_keys`(@lookup_migration_batch_size);
DROP PROCEDURE `migrate_product_lookup_search_keys`;

-- 成功时，上方过程返回 migration_status=SUCCESS、valid_lookup_index_count=4、
-- valid_lookup_trigger_count=2，且下方五项异常统计全部为0。
SELECT
    SUM(`product_no_compact` IS NULL OR `product_no_compact` = '') AS `invalid_compact_count`,
    SUM(NOT (`product_no_compact` <=> REPLACE(`product_no`, ' ', ''))) AS `compact_mismatch_count`,
    SUM(NOT (`product_no_no_hyphen` <=> REPLACE(REPLACE(`product_no`, ' ', ''), '-', ''))) AS `no_hyphen_mismatch_count`,
    SUM(NOT (`product_no_reverse` <=> REVERSE(REPLACE(`product_no`, ' ', '')))) AS `reverse_mismatch_count`,
    SUM(NOT (`product_no_inner` <=> CASE
        WHEN CHAR_LENGTH(REPLACE(`product_no`, ' ', '')) >= 2
        THEN SUBSTRING(REPLACE(`product_no`, ' ', ''), 2,
                       CHAR_LENGTH(REPLACE(`product_no`, ' ', '')) - 2)
        ELSE ''
    END)) AS `inner_mismatch_count`
FROM `product_archive`;

SELECT `index_name`, GROUP_CONCAT(`column_name` ORDER BY `seq_in_index`) AS `columns`
FROM `information_schema`.`statistics`
WHERE `table_schema` = DATABASE()
  AND `table_name` = 'product_archive'
  AND `index_name` LIKE 'idx_product_lookup_%'
GROUP BY `index_name`
ORDER BY `index_name`;

SELECT `trigger_name`, `action_timing`, `event_manipulation`
FROM `information_schema`.`triggers`
WHERE `trigger_schema` = DATABASE()
  AND `event_object_table` = 'product_archive'
  AND `trigger_name` IN (
      'trg_product_archive_lookup_keys_bi',
      'trg_product_archive_lookup_keys_bu'
  )
ORDER BY `trigger_name`;
