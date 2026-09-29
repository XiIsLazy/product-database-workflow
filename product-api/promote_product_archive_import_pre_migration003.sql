CREATE PROCEDURE `product_catalog`.`promote_product_archive_import_pre_migration003`(
    IN `p_batch_id` VARCHAR(64)
)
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

    IF EXISTS (
        SELECT 1
        FROM `information_schema`.`columns`
        WHERE `table_schema` = 'product_catalog'
          AND `table_name` = 'product_archive'
          AND `column_name` IN (
              'product_no_compact', 'product_no_no_hyphen',
              'product_no_reverse', 'product_no_inner'
          )
    ) THEN
        SIGNAL SQLSTATE '45000'
          SET MESSAGE_TEXT = '此过程仅用于migration003前的旧表结构';
    END IF;

    START TRANSACTION;

    UPDATE `stg_product_archive_import`
    SET `validation_status` = `validation_status`
    WHERE `import_batch_id` = `p_batch_id`;

    SELECT COUNT(*), SUM(`validation_status` <> 'VALID')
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

    INSERT INTO `product_archive` (
        `company_code`, `category_l1`, `category_l2`, `brand`, `product_no`,
        `replace_no`, `product_name_en`, `product_name_zh`, `minimum_order_qty`,
        `unit`, `equipment_model`, `equipment_serial_no`, `engine_model`,
        `sales_order_no`, `engine_serial_no`, `origin`, `remark`, `photo_ref`,
        `video_ref`, `length_mm`, `width_mm`, `height_mm`, `weight_kg`,
        `volume_m3`, `hs_code`, `initial_inventory_qty`,
        `reference_oem_retail_price`, `reference_aftermarket_retail_price`,
        `price_snapshot_at`, `price_source`, `is_duplicate_product_no`,
        `product_status`, `version`, `created_by`, `updated_by`
    )
    SELECT
        NULLIF(TRIM(`s`.`raw_company_code`), ''),
        TRIM(`s`.`raw_category_l1`),
        TRIM(`s`.`raw_category_l2`),
        TRIM(`s`.`raw_brand`),
        TRIM(`s`.`raw_product_no`),
        NULLIF(TRIM(`s`.`raw_replace_no`), ''),
        NULLIF(TRIM(`s`.`raw_product_name_en`), ''),
        TRIM(`s`.`raw_product_name_zh`),
        CAST(NULLIF(TRIM(`s`.`raw_minimum_order_qty`), '') AS DECIMAL(18,4)),
        TRIM(`s`.`raw_unit`),
        NULLIF(TRIM(`s`.`raw_equipment_model`), ''),
        NULLIF(TRIM(`s`.`raw_equipment_serial_no`), ''),
        NULLIF(TRIM(`s`.`raw_engine_model`), ''),
        NULLIF(TRIM(`s`.`raw_sales_order_no`), ''),
        NULLIF(TRIM(`s`.`raw_engine_serial_no`), ''),
        NULLIF(TRIM(`s`.`raw_origin`), ''),
        NULLIF(TRIM(`s`.`raw_remark`), ''),
        NULLIF(TRIM(`s`.`raw_photo_ref`), ''),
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
        'active',
        1,
        'dms_initial_import',
        'dms_initial_import'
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
END;
