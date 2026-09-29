# 商品档案云数据库与简道云工作流

本仓库保存正式商品档案的 MySQL 结构、阿里云 FC API、简道云五张维护表的字段映射模板，以及首次 DMS 导入和生产部署手册。

## 当前状态

正式版代码和 SQL 已在 `codex/production-product-archive` 分支完成，尚未连接或改动企业阿里云和简道云正式资源。

- 正式表：`product_archive`；内部主键 `product_id`；业务唯一键 `(brand, product_no)`。
- 同一 Product No 可以对应不同品牌；多品牌时销售查询先返回候选品牌，再按品牌精确查询。
- 销售合同中，普通公司使用独立的`FC查询零件号`作为查询输入；字段变化时自动调用FC，并将结果回填到原`Product No.`及商品资料字段，不设置查询按钮，也不向FC传递公司过滤条件。
- 销售查询先删除双方全部空白字符做精确匹配；精确未命中时按连字符及前后缀1～2位差异返回最多3个受控候选，候选不自动回填，品牌不参与过滤或排序。
- 成都天成智为新能源有限公司和重庆恒飞医疗器械有限公司继续使用原`选择商品`；通过简道云字段显隐完成分流，不由FC判断公司。
- 一个 FC Web 函数提供健康检查、两个查询接口和五个简道云 Webhook。
- 五类批次每张申请 1～200 行，整批成功或整批回滚。
- MySQL同时承担商品查询、事务写入、幂等事件和逐商品前后快照。
- 日常停用为软删除；受控永久删除使用独立数据库账号。
- 本地共发现 62 个测试，其中 53 个通过，9 个需要显式配置临时 MySQL 8 后才运行。

## 正式接口

| 功能 | 方法与路径 |
|---|---|
| 健康检查 | `GET /health` |
| 销售查询（仅启用） | `POST /v1/products/lookup` |
| 维护查询（启用和停用） | `POST /v1/products/maintenance-lookup` |
| 新增组合查重（Product No+品牌） | `POST /v1/products/create-check` |
| 批量新增 | `POST /v1/webhooks/jdy/products/batch-create` |
| 批量修改日常资料 | `POST /v1/webhooks/jdy/products/batch-update` |
| 批量维护状态 | `POST /v1/webhooks/jdy/products/batch-status` |
| 批量修改低频字段 | `POST /v1/webhooks/jdy/products/batch-low-frequency` |
| 受控永久删除 | `POST /v1/webhooks/jdy/products/batch-delete` |

## 关键文件

- [`正式部署操作手册.md`](正式部署操作手册.md)：从 RDS 建库、账号授权、FC、简道云到验收和回退的实际操作顺序。
- [`正式部署逐屏操作手册.md`](正式部署逐屏操作手册.md)：面向实际操作者的逐屏点击、填写值、预期结果和排错说明。
- [`FC工作日定时弹性策略操作手册.md`](FC工作日定时弹性策略操作手册.md)：销售与采购查询在工作日预热、下班归零的 FC 弹性策略、验收和回退说明。
- [`商品档案建表_MySQL8.sql`](商品档案建表_MySQL8.sql)：完整正式数据库结构副本。
- [`product-api/schema.sql`](product-api/schema.sql)：企业空库应执行的正式建表脚本。
- [`product-api/import_product_archive.sql`](product-api/import_product_archive.sql)：DMS 暂存数据校验和事务化转正式表。
- [`product-api/migration_003_product_lookup_search_keys.sql`](product-api/migration_003_product_lookup_search_keys.sql)：既有数据库增加销售查询内部检索值和索引。
- [`阿里云DMS执行migration003操作手册.md`](阿里云DMS执行migration003操作手册.md)：正式库通过DMS一键执行迁移、验收和失败处理。
- [`4.3销售合同_测试_精确匹配配置手册.md`](4.3销售合同_测试_精确匹配配置手册.md)：测试表单仅启用精确查询时的字段、事件、显隐、校验和测试步骤。
- [`docs/plans/2026-09-18-sales-contract-query-mode-switch-design.md`](docs/plans/2026-09-18-sales-contract-query-mode-switch-design.md)：正式销售合同新旧查询切换操作步骤，含两条前端事件的具体配置；本次不执行migration003或部署新版FC。
- [`product-api/migration_002_product_archive_production.sql`](product-api/migration_002_product_archive_production.sql)：仅供保留旧测试库时参考，企业空库不执行。
- [`product-api/app.py`](product-api/app.py)：FC 正式运行代码。
- [`product-api/.env.example`](product-api/.env.example)：全部FC环境变量模板。
- [`product-api/jdy_form_mappings.example.json`](product-api/jdy_form_mappings.example.json)：五张简道云表的字段映射模板。
- [`product-api/README.md`](product-api/README.md)：接口、约束、本地测试和 FC 运行说明。
- [`product-api/APP_PY_EXPLANATION.md`](product-api/APP_PY_EXPLANATION.md)：程序处理流程和简道云配置说明。
- [`docs/plans/2026-08-10-enterprise-production-deployment.md`](docs/plans/2026-08-10-enterprise-production-deployment.md)：冻结的正式设计及实施基线。
- [`docs/plans/2026-08-11-production-deployment-dependency-order.md`](docs/plans/2026-08-11-production-deployment-dependency-order.md)：从未初始化RDS开始，按不可颠倒依赖关系执行的逐阶段清单。

原始 Excel、CSV、重复明细、部署 ZIP、`.env` 和缓存均不进入 Git。

## 本地验证

```bash
cd product-api
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m py_compile app.py
python -m unittest discover -s tests -v
```

可选 MySQL 集成测试会创建并删除随机测试数据库，只有明确设置 `MYSQL_TEST_ALLOW_CREATE_DROP=YES` 以及 `MYSQL_TEST_*` 测试连接变量时才运行。禁止对生产账号启用。

## 接下来由实施人员完成

1. 在隔离的 MySQL 8 测试库执行 `product-api/schema.sql` 和全部集成测试。
2. 在企业 RDS 空库建表，创建只读、普通写入、永久删除三个最小权限账号。
3. 在简道云重建五张表，记录真实字段 ID、Entry ID 和各自 Webhook Secret。
4. 把数据库和密钥值录入FC环境变量，把简道云字段ID填入映射JSON文件，部署一个Web函数并通过VPC接通RDS。
5. 依次完成健康检查、单条、50 行、200 行、幂等和回退验收。
6. 清洗数据先导入暂存表，校验为零错误后再转入正式表，最后切换销售合同查询。

每一步的页面入口、SQL、检查项和停止条件均写在 [`正式部署操作手册.md`](正式部署操作手册.md)。
