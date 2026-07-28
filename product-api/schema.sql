CREATE DATABASE IF NOT EXISTS product_catalog
DEFAULT CHARACTER SET utf8mb4
DEFAULT COLLATE utf8mb4_0900_ai_ci;

USE product_catalog;

CREATE TABLE products (
    product_id          BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    product_no          VARCHAR(64) NOT NULL,
    product_name        VARCHAR(255) NOT NULL,
    primary_category    VARCHAR(128),
    secondary_category  VARCHAR(128),
    specification       VARCHAR(255),
    unit                VARCHAR(32),
    product_status      VARCHAR(32) NOT NULL DEFAULT 'active',
    version             BIGINT UNSIGNED NOT NULL DEFAULT 1,
    source_form         VARCHAR(32),
    source_data_id      VARCHAR(64),
    last_deliver_id     VARCHAR(128),
    updated_by          VARCHAR(128),
    created_at          DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at          DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
                        ON UPDATE CURRENT_TIMESTAMP,

    PRIMARY KEY (product_id),
    UNIQUE KEY uk_product_no (product_no),
    KEY idx_products_source_data_id (source_data_id),
    KEY idx_products_last_deliver_id (last_deliver_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE product_sync_events (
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
