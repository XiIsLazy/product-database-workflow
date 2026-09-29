-- 正式商品档案数据库完整建表脚本（MySQL 8.0.16+）
-- 适用场景：企业 RDS 空数据库首次初始化。
-- 执行前：确认目标数据库名称；生产执行前创建 RDS 手动备份。

CREATE DATABASE IF NOT EXISTS `product_catalog`
  DEFAULT CHARACTER SET utf8mb4
  DEFAULT COLLATE utf8mb4_0900_ai_ci;

USE `product_catalog`;
SET NAMES utf8mb4;

-- DMS 首次导入暂存表。业务字段全部按文本接收，避免脏数据阻断上传。
CREATE TABLE IF NOT EXISTS `stg_product_archive_import` (
    `staging_id`                         BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '暂存记录主键',
    `import_batch_id`                    VARCHAR(64)     NOT NULL COMMENT '导入批次ID',
    `source_file`                        VARCHAR(255)    NULL COMMENT '来源文件名，仅用于导入排错',
    `source_sheet`                       VARCHAR(128)    NULL COMMENT '来源工作表，仅用于导入排错',
    `source_row_no`                      BIGINT UNSIGNED NOT NULL COMMENT '来源行号',
    `raw_company_code`                   VARCHAR(255)    NULL,
    `raw_category_l1`                    VARCHAR(255)    NULL,
    `raw_category_l2`                    VARCHAR(255)    NULL,
    `raw_brand`                          VARCHAR(255)    NULL,
    `raw_product_no`                     VARCHAR(255)    NULL,
    `raw_replace_no`                     VARCHAR(255)    NULL,
    `raw_product_name_en`                TEXT            NULL,
    `raw_product_name_zh`                TEXT            NULL,
    `raw_minimum_order_qty`              VARCHAR(255)    NULL,
    `raw_unit`                           VARCHAR(255)    NULL,
    `raw_equipment_model`                VARCHAR(255)    NULL,
    `raw_equipment_serial_no`            VARCHAR(255)    NULL,
    `raw_engine_model`                   VARCHAR(255)    NULL,
    `raw_sales_order_no`                 VARCHAR(255)    NULL,
    `raw_engine_serial_no`               VARCHAR(255)    NULL,
    `raw_origin`                         VARCHAR(255)    NULL,
    `raw_remark`                         TEXT            NULL,
    `raw_photo_ref`                      TEXT            NULL,
    `raw_video_ref`                      TEXT            NULL,
    `raw_length_mm`                      VARCHAR(255)    NULL,
    `raw_width_mm`                       VARCHAR(255)    NULL,
    `raw_height_mm`                      VARCHAR(255)    NULL,
    `raw_weight_kg`                      VARCHAR(255)    NULL,
    `raw_volume_m3`                      VARCHAR(255)    NULL,
    `raw_hs_code`                        VARCHAR(255)    NULL,
    `raw_initial_inventory_qty`          VARCHAR(255)    NULL,
    `raw_reference_oem_retail_price`     VARCHAR(255)    NULL,
    `raw_reference_aftermarket_retail_price` VARCHAR(255) NULL,
    `raw_price_snapshot_at`              VARCHAR(255)    NULL,
    `raw_price_source`                   VARCHAR(255)    NULL,
    `validation_status`                  VARCHAR(16)     NOT NULL DEFAULT 'PENDING',
    `validation_message`                 TEXT            NULL,
    `created_at`                         DATETIME(6)      NOT NULL DEFAULT CURRENT_TIMESTAMP(6),

    PRIMARY KEY (`staging_id`),
    UNIQUE KEY `uk_stg_batch_row` (`import_batch_id`, `source_row_no`),
    KEY `idx_stg_batch_status` (`import_batch_id`, `validation_status`),
    KEY `idx_stg_batch_product_no` (`import_batch_id`, `raw_product_no`),
    KEY `idx_stg_batch_brand_product_no` (`import_batch_id`, `raw_brand`, `raw_product_no`),
    KEY `idx_stg_brand_product_no` (`raw_brand`, `raw_product_no`),
    CONSTRAINT `chk_stg_validation_status`
      CHECK (`validation_status` IN ('PENDING', 'VALID', 'INVALID'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci
  COMMENT='商品档案首次导入暂存表';

-- 正式商品档案事实表。品牌名称来自简道云品牌字典，但本表不保存 brand_code。
CREATE TABLE IF NOT EXISTS `product_archive` (
    `product_id`                         BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '内部商品主键',
    `company_code`                       VARCHAR(32)     NULL COMMENT '公司编码',
    `category_l1`                        VARCHAR(32)     NOT NULL COMMENT '一级分类',
    `category_l2`                        VARCHAR(64)     NOT NULL COMMENT '二级分类',
    `brand`                              VARCHAR(64)     NOT NULL COMMENT '标准品牌名称',
    `product_no`                         VARCHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL COMMENT '件号文本，保留前导零和大小写',
    `product_no_compact`                 VARCHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL COMMENT '内部检索：去除全部空格',
    `product_no_no_hyphen`               VARCHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL COMMENT '内部检索：去空格和连字符',
    `product_no_reverse`                 VARCHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL COMMENT '内部检索：去空格后倒序',
    `product_no_inner`                   VARCHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL COMMENT '内部检索：去空格后删除首尾字符',
    `replace_no`                         VARCHAR(128)    NULL,
    `product_name_en`                    VARCHAR(500)    NULL,
    `product_name_zh`                    VARCHAR(500)    NOT NULL,
    `minimum_order_qty`                  DECIMAL(18,4)   NULL,
    `unit`                               VARCHAR(32)     NOT NULL,
    `equipment_model`                    VARCHAR(255)    NULL,
    `equipment_serial_no`                VARCHAR(255)    NULL,
    `engine_model`                       VARCHAR(255)    NULL,
    `sales_order_no`                     VARCHAR(255)    NULL,
    `engine_serial_no`                   VARCHAR(255)    NULL,
    `origin`                             VARCHAR(128)    NULL,
    `remark`                             TEXT            NULL,
    `photo_ref`                          VARCHAR(2048)   NULL COMMENT '预留引用，不存文件本体',
    `video_ref`                          VARCHAR(2048)   NULL COMMENT '预留引用，不存文件本体',
    `length_mm`                          DECIMAL(18,4)   NULL,
    `width_mm`                           DECIMAL(18,4)   NULL,
    `height_mm`                          DECIMAL(18,4)   NULL,
    `weight_kg`                          DECIMAL(18,5)   NULL,
    `volume_m3`                          DECIMAL(18,6)   NULL,
    `hs_code`                            VARCHAR(64)     NULL COMMENT '按文本保存以保留前导零',
    `initial_inventory_qty`              DECIMAL(18,4)   NULL COMMENT '首次导入快照，不作为实时库存',
    `reference_oem_retail_price`         DECIMAL(20,4)   NULL COMMENT '原厂参考零售价',
    `reference_aftermarket_retail_price` DECIMAL(20,4)   NULL COMMENT '副厂参考零售价',
    `price_snapshot_at`                  DATE            NULL,
    `price_source`                       VARCHAR(255)    NULL,
    `is_duplicate_product_no`            TINYINT UNSIGNED NOT NULL DEFAULT 0 COMMENT '同件号是否存在多个品牌',
    `product_status`                     VARCHAR(16)     NOT NULL DEFAULT 'active',
    `version`                            BIGINT UNSIGNED NOT NULL DEFAULT 1,
    `source_form`                        VARCHAR(64)     NULL,
    `source_data_id`                     VARCHAR(128)    NULL,
    `last_deliver_id`                    VARCHAR(128) CHARACTER SET ascii COLLATE ascii_bin NULL,
    `created_by`                         VARCHAR(128)    NULL,
    `updated_by`                         VARCHAR(128)    NULL,
    `created_at`                         DATETIME(6)     NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `updated_at`                         DATETIME(6)     NOT NULL DEFAULT CURRENT_TIMESTAMP(6)
                                                     ON UPDATE CURRENT_TIMESTAMP(6),

    PRIMARY KEY (`product_id`),
    UNIQUE KEY `uk_product_brand_no` (`brand`, `product_no`),
    KEY `idx_product_no_status` (`product_no`, `product_status`),
    KEY `idx_product_no_brand_status` (`product_no`, `brand`, `product_status`),
    KEY `idx_product_lookup_compact` (`product_no_compact`, `product_status`, `brand`),
    KEY `idx_product_lookup_no_hyphen` (`product_no_no_hyphen`, `product_status`),
    KEY `idx_product_lookup_reverse` (`product_no_reverse`, `product_status`),
    KEY `idx_product_lookup_inner` (`product_no_inner`, `product_status`),
    KEY `idx_product_duplicate` (`is_duplicate_product_no`, `product_no`),
    KEY `idx_product_updated_at` (`updated_at`),
    KEY `idx_product_source_data_id` (`source_data_id`),
    CONSTRAINT `chk_product_required_text`
      CHECK (TRIM(`brand`) <> '' AND TRIM(`product_no`) <> '' AND
             TRIM(`category_l1`) <> '' AND TRIM(`category_l2`) <> '' AND
             TRIM(`product_name_zh`) <> '' AND TRIM(`unit`) <> ''),
    CONSTRAINT `chk_product_status`
      CHECK (`product_status` IN ('active', 'inactive')),
    CONSTRAINT `chk_product_duplicate_flag`
      CHECK (`is_duplicate_product_no` IN (0, 1)),
    CONSTRAINT `chk_product_version`
      CHECK (`version` >= 1),
    CONSTRAINT `chk_product_nonnegative_numbers`
      CHECK ((`minimum_order_qty` IS NULL OR `minimum_order_qty` > 0) AND
             (`length_mm` IS NULL OR `length_mm` >= 0) AND
             (`width_mm` IS NULL OR `width_mm` >= 0) AND
             (`height_mm` IS NULL OR `height_mm` >= 0) AND
             (`weight_kg` IS NULL OR `weight_kg` >= 0) AND
             (`volume_m3` IS NULL OR `volume_m3` >= 0) AND
             (`initial_inventory_qty` IS NULL OR `initial_inventory_qty` >= 0) AND
             (`reference_oem_retail_price` IS NULL OR `reference_oem_retail_price` >= 0) AND
             (`reference_aftermarket_retail_price` IS NULL OR `reference_aftermarket_retail_price` >= 0))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci
  COMMENT='正式商品档案事实表';

-- 数据库层永久维护内部检索值，保证DMS或旧版本FC直写时仍满足查询不变量。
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

-- 分类字典仅供维护和核对；商品表不依赖该字典进行写入校验。
CREATE TABLE IF NOT EXISTS `product_category_dictionary` (
    `category_id` BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    `category_l1` VARCHAR(32) NOT NULL,
    `category_l2` VARCHAR(64) NOT NULL,
    `is_active`   TINYINT UNSIGNED NOT NULL DEFAULT 1,
    `sort_order`  INT UNSIGNED NOT NULL,
    `created_at`  DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `updated_at`  DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
    PRIMARY KEY (`category_id`),
    UNIQUE KEY `uk_category_pair` (`category_l1`, `category_l2`),
    CONSTRAINT `chk_category_active` CHECK (`is_active` IN (0, 1))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci
  COMMENT='一二级分类严格字典';

INSERT INTO `product_category_dictionary`
    (`category_l1`, `category_l2`, `is_active`, `sort_order`)
VALUES
    ('零件', '发动机零件', 1, 10),
    ('零件', '设备零件', 1, 20),
    ('零件', '其他', 1, 30),
    ('设备', '发电机组', 1, 40),
    ('设备', '挖掘机', 1, 50),
    ('设备', '装载机', 1, 60),
    ('设备', '矿卡', 1, 70),
    ('设备', '推土机', 1, 80),
    ('设备', '其他', 1, 90),
    ('发动机', '船用发动机', 1, 100),
    ('发动机', '工程机械发动机', 1, 110),
    ('发动机', '发电用发动机', 1, 120),
    ('发动机', '泵用发动机', 1, 130),
    ('发动机', '其他', 1, 140)
ON DUPLICATE KEY UPDATE
    `is_active` = VALUES(`is_active`),
    `sort_order` = VALUES(`sort_order`);

-- Webhook 批次事件：deliver_id 是最终幂等依据。
CREATE TABLE IF NOT EXISTS `product_sync_events` (
    `event_id`               BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    `deliver_id`             VARCHAR(128) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    `action`                 VARCHAR(32)     NOT NULL,
    `source_form`            VARCHAR(64)     NULL,
    `source_data_id`         VARCHAR(128)    NULL,
    `status`                 VARCHAR(16)     NOT NULL DEFAULT 'processing',
    `row_count`              INT UNSIGNED    NOT NULL DEFAULT 0,
    `success_count`          INT UNSIGNED    NOT NULL DEFAULT 0,
    `request_payload`        JSON            NOT NULL,
    `result_payload`         JSON            NULL,
    `error_message`          TEXT            NULL,
    `db_committed_at`        DATETIME(6)     NULL,
    `callback_completed_at`  DATETIME(6)     NULL,
    `created_at`             DATETIME(6)     NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `processed_at`           DATETIME(6)     NULL,
    `updated_at`             DATETIME(6)     NOT NULL DEFAULT CURRENT_TIMESTAMP(6)
                                             ON UPDATE CURRENT_TIMESTAMP(6),
    PRIMARY KEY (`event_id`),
    UNIQUE KEY `uk_sync_deliver_id` (`deliver_id`),
    KEY `idx_sync_status_created_at` (`status`, `created_at`),
    KEY `idx_sync_source_data_id` (`source_data_id`),
    CONSTRAINT `chk_sync_status`
      CHECK (`status` IN ('processing', 'success', 'failed')),
    CONSTRAINT `chk_sync_counts`
      CHECK (`success_count` <= `row_count`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci
  COMMENT='简道云投递批次、幂等和回写状态';

-- 每个商品每次变化一条，永久删除后仍保留完整前后快照。
CREATE TABLE IF NOT EXISTS `product_change_logs` (
    `change_id`       BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    `deliver_id`      VARCHAR(128) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    `product_id`      BIGINT UNSIGNED NOT NULL,
    `action`          VARCHAR(32)     NOT NULL,
    `version_before`  BIGINT UNSIGNED NULL,
    `version_after`   BIGINT UNSIGNED NULL,
    `changed_fields`  JSON            NOT NULL,
    `before_data`     JSON            NULL,
    `after_data`      JSON            NULL,
    `change_reason`   VARCHAR(1000)   NULL,
    `operator`        VARCHAR(128)    NULL,
    `created_at`      DATETIME(6)     NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    PRIMARY KEY (`change_id`),
    KEY `idx_change_deliver_id` (`deliver_id`),
    KEY `idx_change_product_created_at` (`product_id`, `created_at`),
    KEY `idx_change_action_created_at` (`action`, `created_at`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci
  COMMENT='逐商品不可变审计日志';
