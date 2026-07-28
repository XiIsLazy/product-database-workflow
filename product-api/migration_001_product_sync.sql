USE product_catalog;

-- 本迁移只执行一次。执行前建议先创建 RDS 手动备份。
ALTER TABLE products
    ADD COLUMN version BIGINT UNSIGNED NOT NULL DEFAULT 1
        AFTER product_status,
    ADD COLUMN source_form VARCHAR(32) NULL
        AFTER version,
    ADD COLUMN source_data_id VARCHAR(64) NULL
        AFTER source_form,
    ADD COLUMN last_deliver_id VARCHAR(128) NULL
        AFTER source_data_id,
    ADD COLUMN updated_by VARCHAR(128) NULL
        AFTER last_deliver_id,
    ADD COLUMN created_at DATETIME NOT NULL
        DEFAULT CURRENT_TIMESTAMP
        AFTER updated_by,
    ADD KEY idx_products_source_data_id (source_data_id),
    ADD KEY idx_products_last_deliver_id (last_deliver_id);

CREATE TABLE IF NOT EXISTS product_sync_events (
    event_id          BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    deliver_id        VARCHAR(128) NOT NULL,
    action            VARCHAR(16) NOT NULL,
    source_data_id    VARCHAR(64),
    product_no        VARCHAR(64),
    status            VARCHAR(16) NOT NULL,
    request_payload   JSON NOT NULL,
    before_data       JSON,
    after_data        JSON,
    error_message     VARCHAR(512),
    created_at        DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    processed_at      DATETIME,

    PRIMARY KEY (event_id),
    UNIQUE KEY uk_sync_deliver_id (deliver_id),
    KEY idx_sync_product_no (product_no),
    KEY idx_sync_status_created_at (status, created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
