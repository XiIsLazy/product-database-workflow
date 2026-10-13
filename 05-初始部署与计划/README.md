# 初始部署与计划

本目录保存初始环境搭建和各阶段设计，供重建、追溯及评估后续变更使用。计划中的待办和勾选项不是当前生产验收证明。

## 初始部署

- [正式部署操作手册](部署手册/正式部署操作手册.md)
- [正式部署逐屏操作手册](部署手册/正式部署逐屏操作手册.md)
- [阿里云账号授权指南](部署手册/阿里云账号授权指南.md)
- [正式设计基线](设计与实施计划/2026-08-10-enterprise-production-deployment.md)
- [部署依赖顺序](设计与实施计划/2026-08-11-production-deployment-dependency-order.md)

## 设计与实施计划

- [初始商品同步设计](设计与实施计划/2026-07-27-product-sync-design.md)
- [批量同步实施计划](设计与实施计划/2026-07-28-batch-product-sync-implementation.md)
- [商品状态表单调整](设计与实施计划/2026-07-28-product-status-form-adjustment.md)
- [首次快速导入设计](设计与实施计划/2026-08-17-fast-import-duplicate-flag-design.md)
- [早期销售合同切换设计](设计与实施计划/2026-09-18-sales-contract-query-mode-switch-design.md)
- [批量查询实施计划](设计与实施计划/2026-09-22-sales-contract-batch-lookup.md)

销售合同当前配置以[正式切换手册](../02-当前版本/4.3销售合同正式切换逐屏操作手册.md)为准，上述早期计划保留原阶段内容。

## 数据库脚本与后续迁移

- [完整数据库结构](../product-api/schema.sql)、[根目录结构副本](../商品档案建表_MySQL8.sql)。
- [暂存数据转正式表](../product-api/import_product_archive.sql)、[migration003前临时导入过程](../product-api/promote_product_archive_import_pre_migration003.sql)。
- [历史迁移001](../product-api/migration_001_product_sync.sql)、[历史迁移002](../product-api/migration_002_product_archive_production.sql)。
- [后续migration003](../product-api/migration_003_product_lookup_search_keys.sql)、[DMS执行说明](后续迁移/阿里云DMS执行migration003操作手册.md)。

SQL脚本保留原开发目录路径。重建空库、迁移既有库和当前批量查询部署分别有不同前提，应先核对实际数据库结构。
