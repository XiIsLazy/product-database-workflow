-- DMS 暂存数据校验与原子转正式表脚本（MySQL 8.0.16+）
--
-- 使用顺序：
--   1. 执行 schema.sql；
--   2. 生成唯一批次号，将 CSV 导入 stg_product_archive_import；
--   3. CALL validate_product_archive_import('批次号')；
--   4. 检查 INVALID 明细和汇总；修正后再次校验；
--   5. CALL promote_product_archive_import('批次号')。
-- 正式表不保留文件名、Sheet、批次号或原始行号。

USE `product_catalog`;

DROP PROCEDURE IF EXISTS `validate_product_archive_import`;
DELIMITER $$
CREATE PROCEDURE `validate_product_archive_import`(IN `p_batch_id` VARCHAR(64))
BEGIN
    IF NULLIF(TRIM(`p_batch_id`), '') IS NULL THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '导入批次号不能为空';
    END IF;

    UPDATE `stg_product_archive_import`
    SET `validation_status` = 'PENDING',
        `validation_message` = NULL
    WHERE `import_batch_id` = `p_batch_id`;

    UPDATE `stg_product_archive_import`
    SET `validation_message` = CONCAT_WS('; ',
        IF(NULLIF(TRIM(`raw_category_l1`), '') IS NULL, '一级分类不能为空', NULL),
        IF(NULLIF(TRIM(`raw_category_l2`), '') IS NULL, '二级分类不能为空', NULL),
        IF(NULLIF(TRIM(`raw_brand`), '') IS NULL, '品牌不能为空', NULL),
        IF(NULLIF(TRIM(`raw_product_no`), '') IS NULL, 'Product No 不能为空', NULL),
        IF(NULLIF(TRIM(`raw_product_name_zh`), '') IS NULL, '商品中文名不能为空', NULL),
        IF(NULLIF(TRIM(`raw_unit`), '') IS NULL, '单位不能为空', NULL),
        IF(NULLIF(TRIM(`raw_category_l1`), '') IS NOT NULL AND
           NULLIF(TRIM(`raw_category_l2`), '') IS NOT NULL AND
           NOT EXISTS (
               SELECT 1 FROM `product_category_dictionary` AS `d`
               WHERE `d`.`category_l1` = TRIM(`raw_category_l1`)
                 AND `d`.`category_l2` = TRIM(`raw_category_l2`)
                 AND `d`.`is_active` = 1
           ), '一级、二级分类不在启用字典中', NULL),
        IF(NULLIF(TRIM(`raw_product_no`), '') IS NOT NULL AND
           NOT REGEXP_LIKE(TRIM(`raw_product_no`), '^[0-9A-Z *().-]{1,64}$', 'c'),
           'Product No 格式不符合 ^[0-9A-Z *().-]{1,64}$', NULL),
        IF(CHAR_LENGTH(TRIM(COALESCE(`raw_brand`, ''))) > 64, '品牌超过64字符', NULL),
        IF(CHAR_LENGTH(TRIM(COALESCE(`raw_company_code`, ''))) > 32, '公司编码超过32字符', NULL),
        IF(CHAR_LENGTH(TRIM(COALESCE(`raw_category_l1`, ''))) > 32, '一级分类超过32字符', NULL),
        IF(CHAR_LENGTH(TRIM(COALESCE(`raw_category_l2`, ''))) > 64, '二级分类超过64字符', NULL),
        IF(CHAR_LENGTH(TRIM(COALESCE(`raw_replace_no`, ''))) > 128, 'Replace No超过128字符', NULL),
        IF(CHAR_LENGTH(TRIM(COALESCE(`raw_product_name_zh`, ''))) > 500, '商品中文名超过500字符', NULL),
        IF(CHAR_LENGTH(TRIM(COALESCE(`raw_product_name_en`, ''))) > 500, '商品英文名超过500字符', NULL),
        IF(CHAR_LENGTH(TRIM(COALESCE(`raw_unit`, ''))) > 32, '单位超过32字符', NULL),
        IF(CHAR_LENGTH(TRIM(COALESCE(`raw_equipment_model`, ''))) > 255, '应用设备型号超过255字符', NULL),
        IF(CHAR_LENGTH(TRIM(COALESCE(`raw_equipment_serial_no`, ''))) > 255, '设备机号超过255字符', NULL),
        IF(CHAR_LENGTH(TRIM(COALESCE(`raw_engine_model`, ''))) > 255, '应用发动机型号超过255字符', NULL),
        IF(CHAR_LENGTH(TRIM(COALESCE(`raw_sales_order_no`, ''))) > 255, '订单号超过255字符', NULL),
        IF(CHAR_LENGTH(TRIM(COALESCE(`raw_engine_serial_no`, ''))) > 255, '发动机机号超过255字符', NULL),
        IF(CHAR_LENGTH(TRIM(COALESCE(`raw_origin`, ''))) > 128, '产地超过128字符', NULL),
        IF(CHAR_LENGTH(TRIM(COALESCE(`raw_photo_ref`, ''))) > 2048, '照片引用超过2048字符', NULL),
        IF(CHAR_LENGTH(TRIM(COALESCE(`raw_video_ref`, ''))) > 2048, '视频引用超过2048字符', NULL),
        IF(CHAR_LENGTH(TRIM(COALESCE(`raw_hs_code`, ''))) > 64, 'HSCODE超过64字符', NULL),
        IF(CHAR_LENGTH(TRIM(COALESCE(`raw_price_source`, ''))) > 255, '价格来源超过255字符', NULL),
        IF(NULLIF(TRIM(`raw_minimum_order_qty`), '') IS NOT NULL AND
           (NOT REGEXP_LIKE(TRIM(`raw_minimum_order_qty`), '^[0-9]{1,14}([.][0-9]{1,4})?$') OR
            CAST(TRIM(`raw_minimum_order_qty`) AS DECIMAL(18,4)) <= 0), '最小起订量必须大于0', NULL),
        IF(NULLIF(TRIM(`raw_length_mm`), '') IS NOT NULL AND
           NOT REGEXP_LIKE(TRIM(`raw_length_mm`), '^[0-9]{1,14}([.][0-9]{1,4})?$'), '长度必须是非负数且最多4位小数', NULL),
        IF(NULLIF(TRIM(`raw_width_mm`), '') IS NOT NULL AND
           NOT REGEXP_LIKE(TRIM(`raw_width_mm`), '^[0-9]{1,14}([.][0-9]{1,4})?$'), '宽度必须是非负数且最多4位小数', NULL),
        IF(NULLIF(TRIM(`raw_height_mm`), '') IS NOT NULL AND
           NOT REGEXP_LIKE(TRIM(`raw_height_mm`), '^[0-9]{1,14}([.][0-9]{1,4})?$'), '高度必须是非负数且最多4位小数', NULL),
        IF(NULLIF(TRIM(`raw_weight_kg`), '') IS NOT NULL AND
           NOT REGEXP_LIKE(TRIM(`raw_weight_kg`), '^[0-9]{1,13}([.][0-9]{1,5})?$'), '重量必须是非负数且最多5位小数', NULL),
        IF(NULLIF(TRIM(`raw_volume_m3`), '') IS NOT NULL AND
           NOT REGEXP_LIKE(TRIM(`raw_volume_m3`), '^[0-9]{1,12}([.][0-9]{1,6})?$'), '体积必须是非负数且最多6位小数', NULL),
        IF(NULLIF(TRIM(`raw_initial_inventory_qty`), '') IS NOT NULL AND
           NOT REGEXP_LIKE(TRIM(`raw_initial_inventory_qty`), '^[0-9]{1,14}([.][0-9]{1,4})?$'), '初始库存必须是非负数且最多4位小数', NULL),
        IF(NULLIF(TRIM(`raw_reference_oem_retail_price`), '') IS NOT NULL AND
           NOT REGEXP_LIKE(TRIM(`raw_reference_oem_retail_price`), '^[0-9]{1,16}([.][0-9]{1,4})?$'), '原厂参考价必须是非负数且最多4位小数', NULL),
        IF(NULLIF(TRIM(`raw_reference_aftermarket_retail_price`), '') IS NOT NULL AND
           NOT REGEXP_LIKE(TRIM(`raw_reference_aftermarket_retail_price`), '^[0-9]{1,16}([.][0-9]{1,4})?$'), '副厂参考价必须是非负数且最多4位小数', NULL),
        IF(NULLIF(TRIM(`raw_price_snapshot_at`), '') IS NOT NULL AND
           (NOT REGEXP_LIKE(TRIM(`raw_price_snapshot_at`), '^[0-9]{4}-[0-9]{2}-[0-9]{2}$') OR
            STR_TO_DATE(TRIM(`raw_price_snapshot_at`), '%Y-%m-%d') IS NULL), '价格快照日期必须为YYYY-MM-DD', NULL)
    )
    WHERE `import_batch_id` = `p_batch_id`;

    UPDATE `stg_product_archive_import` AS `s`
    JOIN (
        SELECT TRIM(`raw_brand`) AS `brand`,
               CAST(TRIM(`raw_product_no`) AS BINARY) AS `product_no_binary`
        FROM `stg_product_archive_import`
        WHERE `import_batch_id` = `p_batch_id`
          AND NULLIF(TRIM(`raw_brand`), '') IS NOT NULL
          AND NULLIF(TRIM(`raw_product_no`), '') IS NOT NULL
        GROUP BY TRIM(`raw_brand`), CAST(TRIM(`raw_product_no`) AS BINARY)
        HAVING COUNT(*) > 1
    ) AS `d`
      ON `d`.`brand` = TRIM(`s`.`raw_brand`)
     AND `d`.`product_no_binary` = CAST(TRIM(`s`.`raw_product_no`) AS BINARY)
    SET `s`.`validation_message` = CONCAT_WS('; ', NULLIF(`s`.`validation_message`, ''),
                                             '批次内品牌和 Product No 重复')
    WHERE `s`.`import_batch_id` = `p_batch_id`;

    UPDATE `stg_product_archive_import` AS `s`
    JOIN `product_archive` AS `p`
      ON `p`.`brand` = TRIM(`s`.`raw_brand`)
     AND `p`.`product_no` = TRIM(`s`.`raw_product_no`)
    SET `s`.`validation_message` = CONCAT_WS('; ', NULLIF(`s`.`validation_message`, ''),
                                             '正式表已存在相同品牌和 Product No')
    WHERE `s`.`import_batch_id` = `p_batch_id`;

    UPDATE `stg_product_archive_import`
    SET `validation_status` = IF(NULLIF(`validation_message`, '') IS NULL, 'VALID', 'INVALID')
    WHERE `import_batch_id` = `p_batch_id`;

    SELECT `validation_status`, COUNT(*) AS `row_count`
    FROM `stg_product_archive_import`
    WHERE `import_batch_id` = `p_batch_id`
    GROUP BY `validation_status`
    ORDER BY `validation_status`;
END$$
DELIMITER ;

DROP PROCEDURE IF EXISTS `promote_product_archive_import`;
DELIMITER $$
CREATE PROCEDURE `promote_product_archive_import`(IN `p_batch_id` VARCHAR(64))
BEGIN
    DECLARE `v_total_count` BIGINT UNSIGNED DEFAULT 0;
    DECLARE `v_invalid_count` BIGINT UNSIGNED DEFAULT 0;
    DECLARE `v_inserted_count` BIGINT UNSIGNED DEFAULT 0;

    DECLARE EXIT HANDLER FOR SQLEXCEPTION
    BEGIN
        ROLLBACK;
        RESIGNAL;
    END;

    IF NULLIF(TRIM(`p_batch_id`), '') IS NULL THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '导入批次号不能为空';
    END IF;

    START TRANSACTION;

    -- 无意义更新用于锁定本批次暂存行，防止校验后被并发修改。
    UPDATE `stg_product_archive_import`
    SET `validation_status` = `validation_status`
    WHERE `import_batch_id` = `p_batch_id`;

    SELECT COUNT(*),
           SUM(`validation_status` <> 'VALID')
      INTO `v_total_count`, `v_invalid_count`
    FROM `stg_product_archive_import`
    WHERE `import_batch_id` = `p_batch_id`;

    IF `v_total_count` = 0 THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '转正式表已停止：批次不存在或没有数据';
    END IF;
    IF COALESCE(`v_invalid_count`, 0) <> 0 THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '转正式表已停止：批次包含未校验或无效记录';
    END IF;

    IF EXISTS (
        SELECT 1
        FROM `stg_product_archive_import` AS `s`
        JOIN `product_archive` AS `p`
          ON `p`.`brand` = TRIM(`s`.`raw_brand`)
         AND `p`.`product_no` = TRIM(`s`.`raw_product_no`)
        WHERE `s`.`import_batch_id` = `p_batch_id`
    ) THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '转正式表已停止：正式表出现相同品牌和 Product No';
    END IF;

    -- 首次大批量导入采用临时快速方案：该字段不参与当前业务判断，统一写入0。
    -- 不在导入事务中聚合 Product No，也不重算既有记录；日常业务写入仍按件号重算。
    INSERT INTO `product_archive` (
        `company_code`, `category_l1`, `category_l2`, `brand`, `product_no`,
        `product_no_compact`, `product_no_no_hyphen`, `product_no_reverse`, `product_no_inner`,
        `replace_no`,
        `product_name_en`, `product_name_zh`, `minimum_order_qty`, `unit`, `equipment_model`,
        `equipment_serial_no`, `engine_model`, `sales_order_no`, `engine_serial_no`, `origin`,
        `remark`, `photo_ref`, `video_ref`, `length_mm`, `width_mm`, `height_mm`, `weight_kg`,
        `volume_m3`, `hs_code`, `initial_inventory_qty`, `reference_oem_retail_price`,
        `reference_aftermarket_retail_price`, `price_snapshot_at`, `price_source`,
        `is_duplicate_product_no`, `product_status`, `version`, `created_by`, `updated_by`
    )
    SELECT
        NULLIF(TRIM(`s`.`raw_company_code`), ''), TRIM(`s`.`raw_category_l1`),
        TRIM(`s`.`raw_category_l2`), TRIM(`s`.`raw_brand`), TRIM(`s`.`raw_product_no`),
        REPLACE(TRIM(`s`.`raw_product_no`), ' ', ''),
        REPLACE(REPLACE(TRIM(`s`.`raw_product_no`), ' ', ''), '-', ''),
        REVERSE(REPLACE(TRIM(`s`.`raw_product_no`), ' ', '')),
        CASE
          WHEN CHAR_LENGTH(REPLACE(TRIM(`s`.`raw_product_no`), ' ', '')) >= 2
          THEN SUBSTRING(
              REPLACE(TRIM(`s`.`raw_product_no`), ' ', ''), 2,
              CHAR_LENGTH(REPLACE(TRIM(`s`.`raw_product_no`), ' ', '')) - 2
          )
          ELSE ''
        END,
        NULLIF(TRIM(`s`.`raw_replace_no`), ''), NULLIF(TRIM(`s`.`raw_product_name_en`), ''),
        TRIM(`s`.`raw_product_name_zh`),
        CAST(NULLIF(TRIM(`s`.`raw_minimum_order_qty`), '') AS DECIMAL(18,4)), TRIM(`s`.`raw_unit`),
        NULLIF(TRIM(`s`.`raw_equipment_model`), ''), NULLIF(TRIM(`s`.`raw_equipment_serial_no`), ''),
        NULLIF(TRIM(`s`.`raw_engine_model`), ''), NULLIF(TRIM(`s`.`raw_sales_order_no`), ''),
        NULLIF(TRIM(`s`.`raw_engine_serial_no`), ''), NULLIF(TRIM(`s`.`raw_origin`), ''),
        NULLIF(TRIM(`s`.`raw_remark`), ''), NULLIF(TRIM(`s`.`raw_photo_ref`), ''),
        NULLIF(TRIM(`s`.`raw_video_ref`), ''),
        CAST(NULLIF(TRIM(`s`.`raw_length_mm`), '') AS DECIMAL(18,4)),
        CAST(NULLIF(TRIM(`s`.`raw_width_mm`), '') AS DECIMAL(18,4)),
        CAST(NULLIF(TRIM(`s`.`raw_height_mm`), '') AS DECIMAL(18,4)),
        CAST(NULLIF(TRIM(`s`.`raw_weight_kg`), '') AS DECIMAL(18,5)),
        CAST(NULLIF(TRIM(`s`.`raw_volume_m3`), '') AS DECIMAL(18,6)),
        NULLIF(TRIM(`s`.`raw_hs_code`), ''),
        CAST(NULLIF(TRIM(`s`.`raw_initial_inventory_qty`), '') AS DECIMAL(18,4)),
        CAST(NULLIF(TRIM(`s`.`raw_reference_oem_retail_price`), '') AS DECIMAL(20,4)),
        CAST(NULLIF(TRIM(`s`.`raw_reference_aftermarket_retail_price`), '') AS DECIMAL(20,4)),
        STR_TO_DATE(NULLIF(TRIM(`s`.`raw_price_snapshot_at`), ''), '%Y-%m-%d'),
        NULLIF(TRIM(`s`.`raw_price_source`), ''),
        0,
        'active', 1, 'dms_initial_import', 'dms_initial_import'
    FROM `stg_product_archive_import` AS `s`
    WHERE `s`.`import_batch_id` = `p_batch_id`
      AND `s`.`validation_status` = 'VALID'
    ORDER BY `s`.`staging_id`;

    SET `v_inserted_count` = ROW_COUNT();
    IF `v_inserted_count` <> `v_total_count` THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '转正式表已停止：写入数量与暂存数量不一致';
    END IF;

    COMMIT;

    SELECT `v_inserted_count` AS `inserted_count`;
END$$
DELIMITER ;

-- 示例（替换为本次真实批次号后逐条执行）：
-- CALL `validate_product_archive_import`('20260810-initial-001');
-- SELECT `source_row_no`, `validation_message`
-- FROM `stg_product_archive_import`
-- WHERE `import_batch_id` = '20260810-initial-001' AND `validation_status` = 'INVALID'
-- ORDER BY `source_row_no`;
-- CALL `promote_product_archive_import`('20260810-initial-001');
