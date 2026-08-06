-- 商品档案建表脚本（MySQL 8.0.16+）
-- 来源：
--   1. 2.2商品档案-康明斯-小松（确认版1217）.xlsx
--   2. 2.2商品档案-卡特(确认版1217).xlsx
-- 两份“模版”工作表字段完全一致，共 28 个业务字段。
--
-- 设计说明：
--   1. stg_product_archive_import 是原始导入暂存表，全部按文本接收，避免脏数据导致整批导入失败。
--   2. product_archive 是清洗后的正式业务表，使用明确的数据类型与业务约束。
--   3. “品牌 + Product No.”作为业务唯一键；现有重复数据须先按重复项报告完成清理。
--   4. 正式表导入前应将空字符串转为 NULL，并处理尺寸列中的 Excel 错误值（如 #NAME?）。

SET NAMES utf8mb4;

CREATE TABLE IF NOT EXISTS stg_product_archive_import (
    id                       BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '暂存记录主键',
    import_batch_id          CHAR(36)        NOT NULL COMMENT '导入批次ID，建议使用UUID',
    source_file              VARCHAR(255)    NOT NULL COMMENT '来源Excel文件名',
    source_sheet             VARCHAR(64)     NOT NULL DEFAULT '模版' COMMENT '来源工作表',
    source_row_no            INT UNSIGNED    NOT NULL COMMENT '来源Excel行号',

    raw_company_code         VARCHAR(255)    NULL COMMENT '公司编码',
    raw_category_l1          VARCHAR(255)    NULL COMMENT '行业一级分类',
    raw_category_l2          VARCHAR(255)    NULL COMMENT '行业二级分类',
    raw_brand                VARCHAR(255)    NULL COMMENT '品牌',
    raw_product_no           VARCHAR(255)    NULL COMMENT 'Product No.',
    raw_replace_no           VARCHAR(255)    NULL COMMENT 'Replace No.',
    raw_product_name_en      TEXT            NULL COMMENT '商品英文名',
    raw_product_name_zh      TEXT            NULL COMMENT '商品中文名',
    raw_minimum_order_qty    VARCHAR(255)    NULL COMMENT '最小起订量',
    raw_unit                 VARCHAR(255)    NULL COMMENT '单位',
    raw_equipment_model      VARCHAR(255)    NULL COMMENT '应用设备型号',
    raw_equipment_serial_no  VARCHAR(255)    NULL COMMENT '设备机号(SN)',
    raw_engine_model         VARCHAR(255)    NULL COMMENT '应用发动机型号',
    raw_sales_order_no       VARCHAR(255)    NULL COMMENT '订单号（SO号）',
    raw_engine_serial_no     VARCHAR(255)    NULL COMMENT '发动机机号（ESN)',
    raw_origin               VARCHAR(255)    NULL COMMENT '产地',
    raw_remark               TEXT            NULL COMMENT '备注（选填）',
    raw_photo_ref            TEXT            NULL COMMENT '照片地址、文件名或对象存储Key',
    raw_video_ref            TEXT            NULL COMMENT '视频地址、文件名或对象存储Key',
    raw_length_mm            VARCHAR(255)    NULL COMMENT '长/mm',
    raw_width_mm             VARCHAR(255)    NULL COMMENT '宽/mm',
    raw_height_mm            VARCHAR(255)    NULL COMMENT '高/mm',
    raw_weight_kg            VARCHAR(255)    NULL COMMENT '重量（kg）',
    raw_volume_m3            VARCHAR(255)    NULL COMMENT '体积（m^3)',
    raw_hs_code              VARCHAR(255)    NULL COMMENT 'HSCODE，必须按文本导入以保留前导零',
    raw_inventory_qty        VARCHAR(255)    NULL COMMENT '库存',
    raw_oem_retail_price     VARCHAR(255)    NULL COMMENT '原厂零售价',
    raw_aftermarket_price    VARCHAR(255)    NULL COMMENT '副厂零售价',

    validation_status        ENUM('PENDING', 'VALID', 'INVALID') NOT NULL DEFAULT 'PENDING' COMMENT '校验状态',
    validation_message       TEXT            NULL COMMENT '校验失败原因',
    created_at               TIMESTAMP       NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '导入时间',

    PRIMARY KEY (id),
    UNIQUE KEY uk_stg_batch_row (import_batch_id, source_row_no),
    KEY idx_stg_validation_status (import_batch_id, validation_status),
    KEY idx_stg_brand_product_no (raw_brand, raw_product_no),
    CONSTRAINT chk_stg_source_row CHECK (source_row_no >= 2)
) ENGINE = InnoDB
  DEFAULT CHARSET = utf8mb4
  COLLATE = utf8mb4_0900_ai_ci
  COMMENT = '商品档案Excel原始导入暂存表';


CREATE TABLE IF NOT EXISTS product_archive (
    id                       BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '商品档案主键',

    company_code             VARCHAR(32)     NULL COMMENT '公司编码；规范说明书标注为待定',
    industry_category_l1     VARCHAR(32)     NOT NULL COMMENT '行业一级分类：设备、发动机、零件等',
    industry_category_l2     VARCHAR(64)     NOT NULL COMMENT '行业二级分类',
    brand                    VARCHAR(64)     NOT NULL COMMENT '品牌，如康明斯、小松、卡特',
    product_no               VARCHAR(64)     NOT NULL COMMENT 'Product No.；按标识符文本保存，禁止转为数值',
    replace_no               VARCHAR(64)     NULL COMMENT 'Replace No.；按标识符文本保存',
    product_name_en          VARCHAR(255)    NULL COMMENT '商品英文名；规范要求使用大写英文',
    product_name_zh          VARCHAR(255)    NULL COMMENT '商品中文名',
    minimum_order_qty        DECIMAL(18, 4)  NULL COMMENT '最小起订量',
    unit                     VARCHAR(16)     NOT NULL COMMENT '计量单位，如件',

    equipment_model          VARCHAR(128)    NULL COMMENT '应用设备型号',
    equipment_serial_no      VARCHAR(128)    NULL COMMENT '设备机号(SN)',
    engine_model             VARCHAR(128)    NULL COMMENT '应用发动机型号',
    sales_order_no           VARCHAR(128)    NULL COMMENT '订单号（SO号）',
    engine_serial_no         VARCHAR(128)    NULL COMMENT '发动机机号（ESN)',
    origin                   VARCHAR(64)     NULL COMMENT '产地，如东康、重康等',

    remark                   TEXT            NULL COMMENT '备注',
    photo_ref                VARCHAR(2048)   NULL COMMENT '照片URL、文件路径或对象存储Key；多图时建议拆分子表',
    video_ref                VARCHAR(2048)   NULL COMMENT '视频URL、文件路径或对象存储Key；多视频时建议拆分子表',

    length_mm                DECIMAL(18, 4)  NULL COMMENT '长度，单位mm',
    width_mm                 DECIMAL(18, 4)  NULL COMMENT '宽度，单位mm',
    height_mm                DECIMAL(18, 4)  NULL COMMENT '高度，单位mm',
    weight_kg                DECIMAL(18, 5)  NULL COMMENT '重量，单位kg',
    volume_m3                DECIMAL(18, 6)  NULL COMMENT '体积，单位m^3',
    hs_code                  VARCHAR(32)     NULL COMMENT '海关商品编码；按文本保存以保留前导零',
    inventory_qty            DECIMAL(18, 4)  NULL COMMENT '库存数量',
    oem_retail_price         DECIMAL(20, 4)  NULL COMMENT '原厂零售价',
    aftermarket_retail_price DECIMAL(20, 4)  NULL COMMENT '副厂零售价',
    currency_code            CHAR(3)         NULL COMMENT '价格币种；原模板缺失，导入前需确认，例如CNY',

    import_batch_id          CHAR(36)        NULL COMMENT '来源导入批次ID',
    source_file              VARCHAR(255)    NULL COMMENT '来源Excel文件名',
    source_sheet             VARCHAR(64)     NULL COMMENT '来源工作表',
    source_row_no            INT UNSIGNED    NULL COMMENT '来源Excel行号',
    record_status            TINYINT UNSIGNED NOT NULL DEFAULT 1 COMMENT '记录状态：1有效，0停用',
    created_at               TIMESTAMP       NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
    updated_at               TIMESTAMP       NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',

    PRIMARY KEY (id),

    UNIQUE KEY uk_product_brand_no (brand, product_no),
    KEY idx_product_replace_no (replace_no),
    KEY idx_product_category (industry_category_l1, industry_category_l2),
    KEY idx_product_equipment_model (equipment_model),
    KEY idx_product_engine_model (engine_model),
    KEY idx_product_hs_code (hs_code),
    KEY idx_product_source (import_batch_id, source_row_no),

    CONSTRAINT chk_product_no_not_blank
        CHECK (TRIM(product_no) <> ''),
    CONSTRAINT chk_minimum_order_qty
        CHECK (minimum_order_qty IS NULL OR minimum_order_qty > 0),
    CONSTRAINT chk_dimensions_nonnegative
        CHECK (
            (length_mm IS NULL OR length_mm >= 0)
            AND (width_mm IS NULL OR width_mm >= 0)
            AND (height_mm IS NULL OR height_mm >= 0)
        ),
    CONSTRAINT chk_weight_volume_nonnegative
        CHECK (
            (weight_kg IS NULL OR weight_kg >= 0)
            AND (volume_m3 IS NULL OR volume_m3 >= 0)
        ),
    CONSTRAINT chk_inventory_nonnegative
        CHECK (inventory_qty IS NULL OR inventory_qty >= 0),
    CONSTRAINT chk_prices_nonnegative
        CHECK (
            (oem_retail_price IS NULL OR oem_retail_price >= 0)
            AND (aftermarket_retail_price IS NULL OR aftermarket_retail_price >= 0)
        ),

    -- 规范说明书：一级分类为“设备”时，第12、13、15、16列必填。
    CONSTRAINT chk_equipment_required_fields
        CHECK (
            industry_category_l1 <> '设备'
            OR (
                NULLIF(TRIM(equipment_serial_no), '') IS NOT NULL
                AND NULLIF(TRIM(engine_model), '') IS NOT NULL
                AND NULLIF(TRIM(engine_serial_no), '') IS NOT NULL
                AND NULLIF(TRIM(origin), '') IS NOT NULL
            )
        ),

    -- 规范说明书：一级分类为“发动机”时，第13至16列必填。
    CONSTRAINT chk_engine_required_fields
        CHECK (
            industry_category_l1 <> '发动机'
            OR (
                NULLIF(TRIM(engine_model), '') IS NOT NULL
                AND NULLIF(TRIM(sales_order_no), '') IS NOT NULL
                AND NULLIF(TRIM(engine_serial_no), '') IS NOT NULL
                AND NULLIF(TRIM(origin), '') IS NOT NULL
            )
        ),

    CONSTRAINT chk_source_row
        CHECK (source_row_no IS NULL OR source_row_no >= 2),
    CONSTRAINT chk_record_status
        CHECK (record_status IN (0, 1))
) ENGINE = InnoDB
  DEFAULT CHARSET = utf8mb4
  COLLATE = utf8mb4_0900_ai_ci
  COMMENT = '统一商品档案正式表（康明斯、小松、卡特等品牌共用）';


-- 可选：当一个商品需要保存多张照片或多个视频时，使用本子表，
-- 并逐步停用主表中的 photo_ref / video_ref 单值字段。
CREATE TABLE IF NOT EXISTS product_media (
    id              BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '媒体主键',
    product_id      BIGINT UNSIGNED NOT NULL COMMENT '商品档案ID',
    media_type      ENUM('PHOTO', 'VIDEO') NOT NULL COMMENT '媒体类型',
    media_ref       VARCHAR(2048)   NOT NULL COMMENT 'URL、文件路径或对象存储Key',
    sort_order      INT UNSIGNED    NOT NULL DEFAULT 0 COMMENT '展示顺序',
    created_at      TIMESTAMP       NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',

    PRIMARY KEY (id),
    KEY idx_product_media_product (product_id, media_type, sort_order),
    CONSTRAINT fk_product_media_product
        FOREIGN KEY (product_id) REFERENCES product_archive (id)
        ON UPDATE RESTRICT
        ON DELETE CASCADE
) ENGINE = InnoDB
  DEFAULT CHARSET = utf8mb4
  COLLATE = utf8mb4_0900_ai_ci
  COMMENT = '商品照片与视频明细表';
