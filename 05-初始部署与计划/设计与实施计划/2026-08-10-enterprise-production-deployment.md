# Enterprise Product Archive Production Deployment Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** 在 2026-08-14 前完成企业阿里云环境中的正式商品档案数据库、FC API、五张简道云维护表、销售合同查询和首次 DMS 导入的部署与验收。

**Architecture:** 使用一套阿里云 FC Web 应用承载销售查询、维护查询和五条简道云 Webhook；RDS MySQL 8.0 的 `product_archive` 是云数据库商品档案的唯一事实来源，查询通过数据库索引和连接池直接访问RDS。数据库使用 `(brand, product_no)` 联合唯一键、MySQL 审计表和 `X-JDY-DeliverId` 保证事务、并发和幂等；首批清洗数据先通过 DMS 导入暂存表，再写入正式表。

**Tech Stack:** Python 3.10/3.12、Flask、Gunicorn、SQLAlchemy Core、PyMySQL、Requests、MySQL 8.0、阿里云 FC 3.0、阿里云 DMS、简道云。

---

## 0. 文档用途与时间边界

本文件是冻结的正式设计和实施基线。2026-08-11 已完成 Task 1～Task 8 的代码、SQL、环境变量模板和文档；Task 9 的本地语法、单元和结构契约测试已完成。真实 MySQL 8 集成测试、企业 FC 部署、简道云联调和 DMS 导入仍须由实施人员按根目录 `正式部署操作手册.md` 完成。

本周时间窗口：

| 日期 | 必须完成的结果 |
|---|---|
| 2026-08-10 周一 | 冻结范围、备份测试版本、确定资源网络、建立开发分支 |
| 2026-08-11 周二 | 正式 SQL、API 核心改造和单元测试完成 |
| 2026-08-12 周三 | FC 测试部署、RDS内网接通、五张简道云表搭建完成 |
| 2026-08-13 周四 | DMS 导入演练、单条/50行/200行和幂等联调完成 |
| 2026-08-14 周五 | 正式导入、切换、验收、监控和回退演练完成 |

这是压缩后的五天计划。以下任一条件未满足时，不得在周五强行上线：

- 清洗后的正式 CSV 未在周三中午前准备好；
- 五张简道云表的字段 ID、Entry ID 和 Webhook Secret 未在周三完成；
- 200 行测试存在部分写入、重复变更或无法解释的超时；
- 正式 RDS 未创建备份或无法回退；
- 永久删除账号权限无法与普通写入账号隔离。

### 0.1 分工与交付物

| 责任方 | 本周交付 |
|---|---|
| 开发/Codex | 正式 SQL、`app.py`、测试、依赖、环境变量模板、部署及表单文档 |
| 用户/业务 | 最终字段确认、清洗 CSV、简道云五张表和销售合同显隐规则 |
| 阿里云管理员 | RDS/FC 网络、数据库账号、环境变量、日志、备份和 DMS 导入 |
| 验收人员 | 单条、200行、多品牌、幂等、永久删除和回退验收记录 |

代码完成前，用户可以先执行资源网络、表单空壳和字段清单任务；不得提前执行正式导入或启用 Webhook。

## 1. 已确认且冻结的业务决定

### 1.1 商品身份与重复规则

- 正式表名为 `product_archive`。
- 主键为内部 `product_id`。
- 数据库只保存标准品牌名称，不保存简道云品牌编码。
- 唯一约束为 `(brand, product_no)`。
- 相同 Product No、不同品牌允许存在。
- 同品牌、同 Product No 拒绝新增。
- `is_duplicate_product_no` 按全部档案记录计算，不受启用/停用影响。
- 新增第二个品牌时，同一事务将新旧所有同 Product No 记录标记为重复。
- 永久删除后重新计算剩余记录的重复标记。
- 永久删除后允许重新新增相同 `(brand, product_no)`，新记录使用新的 `product_id`。

### 1.2 Product No 规则

- 类型为文本，长度 1～64，保留前导零。
- 允许字符：`0-9`、`A-Z`、`-`、`.`、`/`、`_`。
- 不自动转大写，不自动转数字。
- 简道云负责输入格式限制；FC 仍负责必填、长度和文本类型等基础安全校验。

### 1.3 分类规则

一级、二级分类由简道云联动下拉控制：

| 一级分类 | 二级分类 |
|---|---|
| 零件 | 发动机零件、设备零件、其他 |
| 设备 | 发电机组、挖掘机、装载机、矿卡、推土机、其他 |
| 发动机 | 船用发动机、工程机械发动机、发电用发动机、泵用发动机、其他 |

- MySQL 建立分类字典表，但商品表不建立分类外键。
- FC 不硬编码上述组合，也不做额外分类组合校验。
- 商品表直接保存一级、二级分类文本。

### 1.4 正式表单范围

建立五张表：

1. 批量新增商品；
2. 批量修改商品资料；
3. 批量维护商品状态；
4. 批量修改低频字段；
5. 商品永久删除。

每张申请单包含 1～200 行，提交后立即同步，整批成功或整批回滚。

### 1.5 删除规则

- 状态维护表负责停用和恢复，停用属于软删除。
- 永久删除表允许删除启用或停用商品。
- 永久删除只用于错误创建、测试数据或确认不应存在的记录。
- 删除原因和单选确认值 `确认永久删除` 必填，不设独立风险确认字段。
- 删除前完整快照写入审计表。
- 永久删除使用独立数据库账号。

### 1.6 首次导入与来源

- 企业 RDS 是全新的空数据库。
- 清洗后的首次数据通过 DMS 导入暂存表。
- 校验通过后由 SQL 写入正式表。
- 正式商品表不保存源文件、Sheet、导入批次或原始行号。
- 正式启用后的业务新增、修改和删除只允许通过简道云和 FC。

## 2. 目标数据库模型

### 2.1 `product_archive`

字段分组如下；最终数据类型以 `product-api/schema.sql` 为准。

**身份与分类**

- `product_id`
- `company_code`：允许为空，暂不进入日常表单
- `category_l1`
- `category_l2`
- `brand`
- `product_no`
- `replace_no`

**名称和日常字段**

- `product_name_en`
- `product_name_zh`
- `minimum_order_qty`
- `unit`
- `equipment_model`
- `equipment_serial_no`
- `engine_model`
- `sales_order_no`
- `engine_serial_no`
- `origin`
- `remark`

**低频字段**

- `photo_ref`：仅预留引用，不保存实际文件
- `video_ref`：仅预留引用，不保存实际文件
- `length_mm`
- `width_mm`
- `height_mm`
- `weight_kg`
- `volume_m3`
- `hs_code`
- `initial_inventory_qty`
- `reference_oem_retail_price`
- `reference_aftermarket_retail_price`
- `price_snapshot_at`
- `price_source`

**控制字段**

- `is_duplicate_product_no`：0/1
- `product_status`：`active`/`inactive`
- `version`：从 1 开始，每次资料或状态修改加 1
- `source_form`
- `source_data_id`
- `last_deliver_id`
- `created_by`
- `updated_by`
- `created_at`
- `updated_at`

**销售查询内部检索字段（2026-09-11补充）**

- `product_no_compact`：删除全部空格；用于销售精确匹配和后缀差异前缀查询；
- `product_no_no_hyphen`：在compact基础上删除连字符；用于纯连字符差异；
- `product_no_reverse`：compact倒序；用于正式件号前缀多1～2位；
- `product_no_inner`：compact删除首尾各1位；用于正式件号前后各多1位。

**索引**

```sql
PRIMARY KEY (product_id)
UNIQUE KEY uk_product_brand_no (brand, product_no)
KEY idx_product_no_status (product_no, product_status)
KEY idx_product_no_brand_status (product_no, brand, product_status)
KEY idx_product_lookup_compact (product_no_compact, product_status, brand)
KEY idx_product_lookup_no_hyphen (product_no_no_hyphen, product_status)
KEY idx_product_lookup_reverse (product_no_reverse, product_status)
KEY idx_product_lookup_inner (product_no_inner, product_status)
KEY idx_product_duplicate (is_duplicate_product_no, product_no)
KEY idx_product_updated_at (updated_at)
```

### 2.2 `stg_product_archive_import`

- 所有 Excel/CSV 业务字段先按文本接收。
- 保留 `staging_id`、`source_row_no`、`validation_status` 和 `validation_message`。
- 来源字段只用于导入期错误定位，不复制到正式表。
- DMS 导入后先运行预检查，再运行 `INSERT ... SELECT`。

### 2.3 `product_category_dictionary`

- 保存 14 个已确认分类组合。
- 字段包含 `category_l1`、`category_l2`、`is_active`、`sort_order`。
- 对 `(category_l1, category_l2)` 建唯一索引。
- 不与 `product_archive` 建外键。

### 2.4 `product_sync_events`

关键字段：

- `deliver_id`：唯一键，幂等权威来源
- `action`
- `source_form`
- `source_data_id`
- `status`：`processing`、`success`、`failed`
- `row_count`
- `success_count`
- `request_payload`
- `error_message`
- `db_committed_at`
- `callback_completed_at`
- `created_at`
- `processed_at`

同一 `deliver_id` 只能有一条记录。

### 2.5 `product_change_logs`

每个商品每次业务变更一条：

- `change_id`
- `deliver_id`
- `product_id`
- `action`
- `version_before`
- `version_after`
- `changed_fields`
- `before_data`
- `after_data`
- `change_reason`
- `operator`
- `created_at`

永久删除后商品行不存在，因此此表的 `product_id` 不得使用会级联删除审计记录的外键。

## 3. RDS查询边界

- 当前没有单独缓存资源，FC每次查询直接访问RDS。
- 销售查询使用Product No和状态索引；品牌二次查询使用Product No、品牌和状态联合索引。
- SQLAlchemy连接池负责复用数据库连接，但不缓存商品结果。
- 首次导入后执行 `ANALYZE TABLE product_archive`，上线后观察慢SQL、CPU和连接数。
- 只有监控证明RDS查询持续成为瓶颈时，才另行评估缓存，不在当前版本保留无效配置。
- 销售查询先将输入和档案件号删除全部空格后用`product_no_compact = 查询值`精确匹配；仅空格不同属于精确命中。
- 只有未传品牌且精确结果为0条时才查询近似候选；去空格后少于2个字符不执行近似匹配。
- 近似候选只允许纯连字符差异、前缀多1～2位、后缀多1～2位、前后各多1位；不处理大小写、任意中间插入或组合差异。
- 候选品牌不参与过滤和排序；按正式零件号去重并最多返回3项，近似候选不得自动回填正式商品。
- 后缀使用`输入值%`的正向索引，前缀使用`倒序输入值%`的倒序索引；禁止使用`%输入值%`任意包含扫描。

## 4. 五张简道云表单

### 4.1 共同主表字段

五张表统一包含：

- 流水号
- 申请说明
- 同步状态：默认“待同步”
- 成功数量：默认 0
- 失败详情
- 同步时间
- Webhook 投递 ID

同步结果字段设置为只读。FC 回写时只更新上述主表字段，并使用 `is_start_trigger: false`。

### 4.2 批量新增商品

子表日常字段：

- 一级分类、二级分类
- 品牌
- Product No
- Replace No
- 商品英文名、商品中文名
- 最小起订量、单位
- 应用设备型号、设备机号
- 应用发动机型号、订单号、发动机机号
- 产地、备注
- 查询提示

基础必填：一级分类、二级分类、品牌、Product No、商品中文名、单位。单位默认值为“件”。

新增事务：

1. 按 Product No 排序并锁定现有记录；
2. 同 `(brand, product_no)` 已存在则整批失败；
3. Product No 已存在其他品牌时，将全部同号记录设为重复；
4. 插入新商品，初始状态 `active`、version 1；
5. 写逐商品审计；
6. 提交事务。

### 4.3 批量修改商品资料

- 每行必须先查询完整商品。
- 将可编辑“查询 Product No”与只读正式Product No分开；查询字段不进入Webhook。
- Product No 不允许修改，只由精确查询结果回填。
- 查询多条时通过关联现有品牌字典的独立候选品牌字段选择原商品，再用查询Product No和候选品牌二次查询；不依赖前端事件动态改写下拉选项。
- 候选品牌只用于确定原商品，与允许修改的业务品牌字段分开。
- 每行保存隐藏只读 `match_count`（默认-1）；只有 `match_count=1`、查询Product No等于正式Product No且身份字段完整时查询校验才通过。候选品牌只在 `match_count>1` 时显示，选择后重新查询，精确命中为1后自动隐藏。
- `requires_brand` 和 `found` 不在表内重复保存，统一由 `match_count` 判断。
- 精确查询后隐藏保存 `product_id` 和 `version`。
- Product Name 在原字段上直接编辑，不再使用“当前名称/修改后名称”双字段。
- 只更新日常字段，不触碰低频、初始库存和参考价格字段。
- 更改品牌时检查新 `(brand, product_no)` 唯一键并重算重复标记。

### 4.4 批量维护商品状态

主表增加：

- 操作类型：`停用商品`、`恢复启用商品`
- 操作原因：必填

状态变化必须校验 `product_id + version`，成功后 version 加 1。

### 4.5 批量修改低频字段

仅采购或管理员可见。维护：

- 公司编码
- 照片、视频引用
- 长、宽、高、重量、体积
- HSCODE
- 初始库存
- 两种参考价格
- 价格快照日期和价格来源

每行仍须使用查询Product No查询商品；同号多品牌时选择独立候选品牌并二次查询，精确匹配后保存只读正式Product No和 `product_id + version`；只更新低频字段。

### 4.6 商品永久删除

主表增加：

- 申请说明：必填，复用为永久删除原因
- 确认删除：单选值必须等于 `确认永久删除`，不设独立风险确认

删除事务：

1. 使用删除专用数据库账号；
2. 按 `product_id + version` 锁定；
3. 保存删除前完整快照；
4. 写 `product_change_logs`；
5. 物理删除商品；
6. 重算同 Product No 剩余记录的重复标记；
7. 提交事务。

## 5. 销售合同前端流程

### 5.1 两家保留简道云商品档案的公司

- 成都天成智为新能源有限公司
- 重庆恒飞医疗器械有限公司

当销售公司属于上述两家：

- 显示原`选择商品`，继续使用`2.2商品档案`的数据选择和回填规则；
- 该字段必填；
- 隐藏且不填写`FC查询零件号`、候选品牌和查询提示；
- 不调用FC。

### 5.2 其他公司

- 隐藏原`选择商品`。
- 在商品明细新增单行文本`FC查询零件号`，作为普通公司的唯一查询输入。
- `FC查询零件号`变化时自动调用 `/v1/products/lookup`，不增加查询按钮。
- 查询请求只传Product No；不传公司信息，FC不执行公司过滤。公司分流只由简道云字段显隐控制。
- FC将 `data.product_no` 回填到原`Product No.`；原`Product No.`不再作为查询事件触发源。
- `match_count=0`：提示未找到。
- `match_count=1`：自动回填商品字段。
- `match_count>1`：显示候选品牌预选框。
- 用户选择候选品牌后，使用`FC查询零件号` + 品牌再次查询。

销售回填字段：

- 隐藏 `product_id`
- Product No
- 品牌
- 中英文商品名
- 一级、二级分类
- Replace No
- 单位
- 最小起订量

前端应用查询结果前必须再次确认当前`FC查询零件号`和当前候选品牌仍与请求发起时一致，防止迟到响应覆盖新输入。提交前还必须确认查询成功、唯一命中，且原`Product No.`等于已查询Product No。

## 6. FC 路由与环境变量

### 6.1 路由

```text
GET  /health
POST /v1/products/lookup
POST /v1/products/maintenance-lookup

POST /v1/webhooks/jdy/products/batch-create
POST /v1/webhooks/jdy/products/batch-update
POST /v1/webhooks/jdy/products/batch-status
POST /v1/webhooks/jdy/products/batch-low-frequency
POST /v1/webhooks/jdy/products/batch-delete
```

### 6.2 数据库环境变量

```text
DB_HOST
DB_PORT
DB_NAME

READ_DB_USER
READ_DB_PASSWORD
WRITE_DB_USER
WRITE_DB_PASSWORD
DELETE_DB_USER
DELETE_DB_PASSWORD
```

不要继续依赖通用 `DB_USER/DB_PASSWORD` 作为生产账号。

### 6.3 查询和服务环境变量

```text
READ_API_TOKEN
CORS_ALLOW_ORIGIN
MAX_BATCH_ROWS=200
MAX_REQUEST_BYTES
JDY_MAX_CLOCK_SKEW_SECONDS
JDY_API_READ_TIMEOUT
SYNC_WARN_MS=1500
LOG_LEVEL=INFO
```

### 6.4 简道云环境变量

五组前缀：

```text
JDY_CREATE_*
JDY_UPDATE_*
JDY_STATUS_*
JDY_LOW_FREQUENCY_*
JDY_DELETE_*
```

每组包含：

- `SECRET`
- `ENTRY_ID`

字段映射不放入环境变量，统一保存在随代码上传的 `jdy_form_mappings.json`。环境变量只增加：

```text
JDY_MAPPING_FILE=/code/jdy_form_mappings.json
```

公共配置：

```text
JDY_API_KEY
JDY_APP_ID
```

真实密码、Token、API Key 和 Secret 只能进入 FC 环境变量，不得写入 Git、Markdown、日志或部署包。

### 6.5 FC 正式配置基线

第一版建议值：

| 配置 | 建议值 | 说明 |
|---|---|---|
| Python 运行时 | 3.10 或 3.12 | 与本地测试版本保持一致 |
| 内存 | 512 MB 起步 | 200 行测试时观察峰值，必要时升至 1 GB |
| 函数超时 | 10 秒 | 大于 Webhook 目标响应时间，用于完成日志和错误处理 |
| 单实例并发 | 1～5 | 结合 RDS 最大连接数逐步提高 |
| HTTP 触发器 | 无需认证 | 查询和 Webhook 由应用按路由鉴权 |
| 请求方法 | GET、POST、OPTIONS | `/health`、查询、Webhook 和跨域预检 |
| 日志服务 | 开启 | 保留执行时间和错误，不记录密钥 |
| VPC | 与 RDS 互通 | 优先使用内网地址 |

部署前根据 FC 最大实例数和单实例并发核算数据库连接上限：

```text
潜在数据库连接数
≈ 最大实例数 × 每实例连接池上限 × 数据库账号种类
```

读、写、删除三个 SQLAlchemy Engine 不应全部配置过大的连接池。删除路由低频，删除 Engine 建议使用更小连接池。

当前没有额外缓存连接、账号或证书需要配置。

## 7. 幂等状态机

### 7.1 首次投递

```text
验证签名
→ 在事务中认领 deliver_id
→ 校验整批
→ 写商品和逐商品审计
→ 标记 DB success
→ 提交事务
→ 回写简道云结果
→ 标记 callback completed
→ 返回 2xx
```

### 7.2 相同投递 ID 重试

- 已成功且已回写：直接返回原结果。
- 数据库成功但回写未完成：只重做结果回写。
- 业务失败：不重新执行业务写入，可重做失败结果回写并返回 2xx。
- 基础设施错误导致事务回滚：没有成功事件和商品变化，下次重试重新处理。

必须使用 MySQL 唯一键和事务处理并发认领。

## 8. 数据库账号与权限

### 8.1 只读账号

```sql
GRANT SELECT ON product_catalog.product_archive TO 'catalog_reader'@'%';
GRANT SELECT ON product_catalog.product_category_dictionary TO 'catalog_reader'@'%';
```

### 8.2 普通写入账号

```sql
GRANT SELECT, INSERT, UPDATE ON product_catalog.product_archive TO 'catalog_writer'@'%';
GRANT SELECT, INSERT, UPDATE ON product_catalog.product_sync_events TO 'catalog_writer'@'%';
GRANT SELECT, INSERT ON product_catalog.product_change_logs TO 'catalog_writer'@'%';
GRANT SELECT ON product_catalog.product_category_dictionary TO 'catalog_writer'@'%';
```

普通写入账号不授予 `DELETE`。

### 8.3 永久删除账号

```sql
GRANT SELECT, UPDATE, DELETE ON product_catalog.product_archive TO 'catalog_deleter'@'%';
GRANT SELECT, INSERT, UPDATE ON product_catalog.product_sync_events TO 'catalog_deleter'@'%';
GRANT SELECT, INSERT ON product_catalog.product_change_logs TO 'catalog_deleter'@'%';
```

### 8.4 临时导入账号

- 只在首次导入窗口启用。
- 允许写暂存表。
- 正式表转换操作由 DBA/DMS 授权执行。
- 正式导入完成后立即撤销或禁用。

## 9. 本周逐日执行安排

### 周一：冻结、备份和资源基线

**上午**

- [ ] 导出测试 FC 当前 `app.py`、依赖和全部非敏感配置名。
- [ ] 记录测试 FC 触发器 URL、启动命令和运行时。
- [ ] 备份销售合同现有前端事件代码。
- [ ] 确认企业 RDS和FC 位于同一地域。
- [ ] 确认 FC 可以加入访问 RDS 的 VPC。
- [ ] 记录企业 RDS 的内网地址；不要写入 Git。

**下午**

- [ ] 从 `main` 创建 `codex/production-product-archive` 分支。
- [ ] 将本计划作为范围基线。
- [ ] 建立五张简道云表单空壳及字段清单。
- [ ] 冻结接口路径和环境变量命名。
- [ ] 确认采购清洗数据最晚交付时间为周三中午。

**周一 Go/No-Go**

- 企业资源网络方案明确；
- 五张表单负责人明确；
- 没有未决业务字段；
- 正式数据交付时间可满足本周上线。

### 周二：SQL、代码和单元测试

**上午**

- [ ] 完成正式建表 SQL。
- [ ] 完成测试结构到正式结构的参考调整 SQL。
- [ ] 完成暂存表预检查和转换 SQL。
- [ ] 在临时 MySQL 8.0 执行全量建表。
- [ ] 检查表、索引、字符集和账号权限。

**下午**

- [ ] 用测试驱动改造 `app.py`。
- [ ] 完成多结果查询、候选品牌和完整维护查询。
- [ ] 完成五条 Webhook、重复标记、审计和永久删除。
- [ ] 验证Product No和品牌查询使用RDS索引。
- [ ] 运行语法检查和完整单元测试。

**周二 Go/No-Go**

- 新库 SQL 可在空 MySQL 8.0 成功执行；
- 所有单元测试通过；
- 同投递 ID 重放测试证明商品只变化一次；
- `git diff --check` 无错误；
- 未提交凭据或原始数据。

### 周三：FC 测试部署和简道云表单

**上午**

- [ ] 在企业 RDS 建立测试数据库或测试 Schema。
- [ ] 执行正式建表 SQL。
- [ ] 创建读、写、删除三个数据库账号。
- [ ] 部署 FC 测试版本，安装依赖。
- [ ] 配置数据库和查询环境变量。
- [ ] 验证 `/health` 和RDS查询行为。

**下午**

- [ ] 完成五张简道云表单字段和显隐规则。
- [ ] 记录 App ID、五个 Entry ID 和全部字段 ID。
- [ ] 生成五个独立 Webhook Secret。
- [ ] 复制并填写 `jdy_form_mappings.json`，上传到FC代码目录。
- [ ] 配置销售合同公司显隐及候选品牌事件。
- [ ] 暂时不要开放普通用户。

**周三 Go/No-Go**

- FC 能通过内网访问 RDS；
- RDS索引查询结果和响应时间符合预期；
- 五张表字段 ID 映射完成；
- 清洗文件已交付，否则本周只完成系统上线，不导入正式数据。

### 周四：导入演练和端到端联调

**上午**

- [ ] 将清洗 CSV 导入暂存表。
- [ ] 执行空 Product No、格式、必填、数值和唯一键预检查。
- [ ] 修正或剔除失败行。
- [ ] 在测试库执行暂存表到正式表转换。
- [ ] 核对总数、抽样、重复标记和索引查询。

**下午**

- [ ] 每张表先测试单行。
- [ ] 测试多品牌同 Product No 查询和品牌预选。
- [ ] 测试 50 行和 200 行批次。
- [ ] 测试任一行错误时整批回滚。
- [ ] 重放相同 `X-JDY-DeliverId`。
- [ ] 测试数据库成功、简道云回写失败后的重试。
- [ ] 测试永久删除和删除后的重复标记重算。
- [ ] 记录 200 行总耗时。

**周四 Go/No-Go**

- 五张表所有关键路径通过；
- 200 行没有部分成功；
- 同投递 ID 商品只变化一次；
- 销售查询多品牌逻辑正确；
- 同步耗时可接受，或已决定延期切异步方案。

### 周五：正式导入、切换和观察

**上午**

- [ ] 冻结代码、SQL、表单结构和环境变量。
- [ ] 创建 RDS 手动备份。
- [ ] 保留 FC 上一个可用版本。
- [ ] 禁止普通用户在切换窗口提交五张维护表。
- [ ] DMS 导入正式暂存表并运行预检查。
- [ ] 执行正式转换并核对数量。

**下午**

- [ ] 发布 FC 正式版本。
- [ ] 启用五条简道云数据推送。
- [ ] 启用销售合同新前端事件。
- [ ] 用正式环境测试件号完成冒烟测试。
- [ ] 撤销临时导入账号权限。
- [ ] 观察 FC 错误、执行时间、RDS连接数、慢SQL和简道云推送日志。

**周五完成标准**

- 正式查询可用；
- 五张表单可提交并正确回写；
- 审计完整；
- RDS查询索引和连接数正常；
- 回退方案已经实际演练或至少完成桌面演练；
- 所有密钥只存在于受控环境变量中。

## 10. 代码实施任务

当前状态：Task 1～Task 8 已实现；Task 9 的本地验证已完成，临时 MySQL 8 和真实云端端到端验证待实施。以下步骤保留为实现追溯记录，不代表企业生产资源已经变更。

### Task 1: 建立正式数据库模型测试

**Files:**

- Modify: `product-api/schema.sql`
- Create: `product-api/migration_002_product_archive_production.sql`
- Create: `product-api/import_product_archive.sql`
- Modify: `商品档案建表_MySQL8.sql`
- Test: `product-api/tests/test_schema.py`

**Steps:**

1. 写失败测试，检查必需表名、字段和索引。
2. 运行测试并确认旧 SQL 因缺少正式字段而失败。
3. 编写完整建表 SQL。
4. 编写调整 SQL，明确仅作旧测试结构迁移参考。
5. 编写暂存表校验及转换 SQL。
6. 在临时 MySQL 8.0 执行建表和回滚演练。
7. 运行测试并确认通过。
8. 提交：`feat: define production product archive schema`。

### Task 2: 重构查询模型

**Files:**

- Modify: `product-api/app.py`
- Modify: `product-api/tests/test_app.py`

**Steps:**

1. 写 Product No 0/1/多条查询测试。
2. 写 Product No + 品牌精确查询测试。
3. 写销售只统计 active、维护包含 inactive 的测试。
4. 运行测试并确认失败。
5. 将 SQL 从 `products` 改为 `product_archive`。
6. 返回 `match_count`、`requires_brand`、候选品牌和销售字段。
7. 维护查询返回完整资料、`product_id`、`version`。
8. 运行测试。
9. 提交：`feat: support branded product archive lookup`。

### Task 3: 验证直接RDS查询

**Files:**

- Modify: `product-api/requirements.txt`
- Modify: `product-api/app.py`
- Modify: `product-api/tests/test_app.py`

**Steps:**

1. 写查询必定访问只读RDS连接的测试。
2. 检查Product No及品牌查询使用固定参数化SQL。
3. 检查正式表存在对应查询索引。
4. 运行测试。

### Task 4: 实现批量新增和重复标记

**Files:**

- Modify: `product-api/app.py`
- Modify: `product-api/tests/test_app.py`

**Steps:**

1. 写同品牌重复拒绝测试。
2. 写跨品牌同件号全部标记重复测试。
3. 写并发和整批回滚测试。
4. 实现稳定排序和 `FOR UPDATE` 锁定。
5. 实现新增、审计和重复标记重算。
6. 运行测试。
7. 提交：`feat: create branded products transactionally`。

### Task 5: 实现完整资料和低频字段修改

**Files:**

- Modify: `product-api/app.py`
- Modify: `product-api/tests/test_app.py`

**Steps:**

1. 写必须包含 `product_id + version` 的测试。
2. 写 Product No 不可修改测试。
3. 写日常修改不覆盖低频字段测试。
4. 写低频修改不覆盖日常字段测试。
5. 写品牌变化唯一冲突和重复标记测试。
6. 实现两类字段白名单更新，禁止外部输入控制列名。
7. 写逐商品 before/after 审计。
8. 运行测试。
9. 提交：`feat: update full and low-frequency product fields`。

### Task 6: 实现状态维护和永久删除

**Files:**

- Modify: `product-api/app.py`
- Modify: `product-api/tests/test_app.py`

**Steps:**

1. 写停用、恢复和 version 冲突测试。
2. 写删除确认字段测试。
3. 写启用商品可永久删除测试。
4. 写删除快照保留测试。
5. 写删除后重复标记重算测试。
6. 实现删除专用数据库引擎和路由。
7. 运行测试。
8. 提交：`feat: add audited permanent product deletion`。

### Task 7: 加固幂等状态机

**Files:**

- Modify: `product-api/app.py`
- Modify: `product-api/tests/test_app.py`

**Steps:**

1. 写并发相同 deliver ID 测试。
2. 写数据库成功、结果回写失败后只补回写测试。
3. 写业务失败重复推送不重做测试。
4. 使用 MySQL 唯一键处理认领竞争。
5. 增加数据库提交和回写完成时间。
6. 增加分阶段耗时日志，不记录请求密钥。
7. 运行测试。
8. 提交：`feat: harden webhook idempotency state machine`。

### Task 8: 更新环境变量、部署和表单文档

**Files:**

- Modify: `product-api/.env.example`
- Modify: `product-api/README.md`
- Modify: `product-api/APP_PY_EXPLANATION.md`
- Modify: `README.md`
- Modify: `AGENTS.md`
- Modify: `完成初版测试接下来要做的事.md`

**Steps:**

1. 更新五张表单、正式表和联合唯一键说明。
2. 增加删除账号变量并删除缓存服务变量。
3. 删除旧 `JDY_RENAME_*` 作为正式接口的误导性说明，替换为 `JDY_UPDATE_*`。
4. 标记历史计划不代表生产完成状态。
5. 检查所有示例无真实凭据。
6. 提交：`docs: document enterprise product deployment`。

### Task 9: 全量验证

**Files:**

- Test: `product-api/tests/test_app.py`
- Test: `product-api/tests/test_schema.py`

**Steps:**

1. 运行：`python -m py_compile product-api/app.py`。
2. 预期：无输出且退出码 0。
3. 运行：`python -m unittest discover -s product-api/tests -v`。
4. 预期：全部测试通过。
5. 在临时 MySQL 8.0 执行 `product-api/schema.sql`。
6. 检查所有表、索引和账号权限。
7. 执行 `git diff --check`。
8. 执行 `git status --short`，确认没有 Excel、CSV、ZIP、缓存或凭据。
9. 提交：`test: verify production product workflow`。

## 11. DMS 首次导入执行顺序

1. 将清洗文件导出为 UTF-8 CSV；Product No 和 HSCODE 必须保持文本。
2. 如果文件过大，按确定的行数拆分，但所有分片使用相同表头和字段顺序。
3. 通过 DMS 导入 `stg_product_archive_import`。
4. 核对暂存表行数与 CSV 数据行数。
5. 执行预检查 SQL，至少检查：
   - Product No 空值和格式；
   - 品牌、分类、中文名、单位空值；
   - `(brand, product_no)` 重复；
   - 数值字段无法转换、负数和精度溢出；
   - 日期无法转换；
   - 字段长度超限。
6. 失败行不进入正式表。
7. 预检查必须为 0 条失败后，才运行正式转换。
8. 首次大批量导入临时固定写入 `is_duplicate_product_no=0`，不执行件号聚合或重复标记 UPDATE；当前业务判断不读取该字段，日常业务写入仍会重算受影响件号。
9. 正式写入后比较暂存有效数和正式新增数。
10. 抽查前导零、中文名、品牌、分类、重量和参考价格。
11. 对正式表执行 `ANALYZE TABLE product_archive`。
12. 禁用临时导入账号。

## 12. 端到端验收矩阵

| 场景 | 预期 |
|---|---|
| 不存在的 Product No | `match_count=0` |
| 唯一 active Product No | 自动回填 |
| 多品牌 active Product No | 返回候选品牌，要求二次查询 |
| 一个 active、一个 inactive | 销售 `match_count=1`，维护返回两条 |
| 同品牌同件号新增 | 整批失败 |
| 跨品牌同件号新增 | 新旧记录全部标记重复 |
| 修改缺少 product_id/version | 整批失败 |
| version 已变化 | 整批失败 |
| 日常修改 | 低频字段不变 |
| 低频修改 | 日常字段不变 |
| 停用 | 状态 inactive、version+1 |
| 恢复 | 状态 active、version+1 |
| 永久删除确认不完整 | 不删除 |
| 永久删除 | 快照保留、商品删除、重复标记重算 |
| 相同 deliver ID 重放 | 商品只变化一次 |
| RDS暂时不可用 | 查询和Webhook返回503，FC不产生错误写入 |
| 简道云回写失败 | 重试只补回写 |
| 200 行中一行错误 | 200 行全部不变 |

## 13. 同步方案 A 的监测和切换 B 条件

第一阶段使用同步 Webhook。必须记录：

- 验签和解析耗时；
- 数据库事务耗时；
- 简道云结果回写耗时；
- 总耗时；
- 是否发生重复推送。

满足任一条件时进入异步升级评估：

- 200 行测试反复出现 Webhook 超时；
- 简道云推送日志频繁自动重试；
- FC 总耗时明显超过预期且无法通过批量 SQL 优化；
- 结果回写网络波动导致用户长期看到“待同步”。

即使出现重试，MySQL `deliver_id` 幂等必须保证商品只实际变化一次。

## 14. 回退方案

### 14.1 FC 回退

1. 停用五条简道云数据推送。
2. 切换到上一个 FC 版本或别名。
3. 恢复旧销售合同前端事件。
4. 验证旧查询。

### 14.2 数据库回退

- 正式导入前创建 RDS 手动备份。
- 发现导入错误时先停止 FC 写入和表单推送。
- 不通过手工 `DELETE` 猜测性清理数据。
- 根据上线时间、审计记录和备份决定恢复整个实例或执行审核后的补偿 SQL。

### 14.3 单张表单故障

- 只停用该表单对应的数据推送。
- 不删除 `product_sync_events`。
- 修复后使用相同投递 ID 重试时必须遵守既有幂等状态。

## 15. 上线后首日观察

每小时检查：

- FC 5xx、超时、冷启动和执行时间；
- RDS CPU、连接数、慢 SQL 和锁等待；
- 简道云推送失败和重试；
- `product_sync_events` 长期停留 `processing` 的记录；
- `product_change_logs` 是否与业务申请数量一致；
- 销售查询多品牌提示是否准确。

永久删除表在首日只对管理员开放，并先使用测试商品验证。

## 16. 最终完成定义

本项目只有同时满足以下条件才算完成：

- 正式数据库结构、FC代码、测试、环境变量模板和文档一致；
- 清洗数据通过暂存表导入并核对；
- 五张简道云表及销售合同事件在正式环境通过验收；
- 同一 Webhook 投递 ID 重放时商品只变化一次；
- RDS查询索引、连接数和慢SQL处于可接受范围；
- 普通写入账号没有 DELETE 权限；
- 永久删除保留审计快照；
- 200 行事务满足整批成功或整批回滚；
- 没有凭据、原始数据和生成包进入 Git；
- 已记录备份、回退点、上线时间和观察负责人。

## 17. 实施方式

计划确认后，开发实施应在 `codex/production-product-archive` 分支中按 Task 1～Task 9 顺序执行。每个任务先写失败测试、再实现、再运行测试和提交；数据库、FC、简道云和 DMS 的真实变更必须在对应 Go/No-Go 检查通过后进行。
