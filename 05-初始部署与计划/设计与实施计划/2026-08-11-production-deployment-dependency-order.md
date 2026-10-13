# 商品档案正式部署严格依赖顺序实施计划

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** 从“企业RDS尚未初始化、简道云正式表尚未搭建”的现状出发，按照不可颠倒的依赖关系完成RDS、FC、简道云、正式数据导入和销售合同切换。

**Architecture:** 一个阿里云FC Web函数通过VPC内网直接连接RDS MySQL 8.0，同时承载两个查询接口和五条简道云Webhook。RDS是唯一事实来源，通过联合唯一键、事务、版本号、投递ID和审计表保证数据正确性；当前不依赖单独缓存服务。

**Tech Stack:** 阿里云RDS MySQL 8.0、阿里云DMS、阿里云函数计算FC 3.0、Python 3.10/3.12、Flask、Gunicorn、SQLAlchemy Core、PyMySQL、Requests、简道云。

---

如果你需要“打开哪个页面、点哪个按钮、填写什么值”的逐屏说明，请优先使用根目录 `正式部署逐屏操作手册.md`。本文保留为依赖关系和阶段门总览。

## 1. 如何使用本文档

本文按严格依赖顺序执行。每个阶段都包含：

- 前置条件：开始该阶段前必须已经存在的条件；
- 操作：当前阶段实际要做的事情；
- 完成证据：证明这一阶段确实完成的记录；
- 阶段门：不满足时禁止进入下一阶段的条件。

执行中不要跳过阶段门，也不要因为“后面可以补”而先启用正式Webhook或导入正式数据。

状态标记建议：

```text
[ ] 未开始
[~] 进行中
[x] 已完成并有证据
[!] 阻塞，不得进入下一阶段
```

## 2. 总依赖关系

```text
确认资源和备份
  ↓
打通FC与RDS网络
  ↓
初始化RDS正式结构
  ↓
验证表、索引和分类字典
  ↓
创建三个最小权限数据库账号
  ↓
部署FC第一阶段配置（只配置RDS和查询认证）
  ↓
验证健康检查和空库查询
  ↓
搭建五张简道云正式表
  ↓
取得字段ID、Entry ID、API Key和五个Secret
  ↓
配置FC第二阶段环境变量
  ↓
按新增→修改→状态→低频→永久删除逐条联调
  ↓
完成单条、10行、50行、200行、幂等和回退验收
  ↓
创建导入前RDS备份
  ↓
清洗数据导入暂存表并校验
  ↓
事务化转入正式表并核对
  ↓
配置销售合同正式查询
  ↓
创建上线备份点并切换正式流量
  ↓
观察、验收和保留回退点
```

其中以下顺序不能颠倒：

1. 数据表存在后，才能按表授权数据库账号。
2. 数据库账号和网络可用后，FC才能完成启动和健康检查。
3. 简道云表单存在后，才能获得真实字段ID和Entry ID。
4. 字段ID和Entry ID确定后，才能生成FC正式映射。
5. FC和简道云两端使用相同Secret后，Webhook才能验签成功。
6. 新增链路先成功，才能获得后续修改、停用和删除使用的测试商品。
7. 全链路验收先通过，才能导入200万级正式数据。
8. 正式数据核对完成后，才能切换销售合同查询。

## 3. 阶段0：冻结当前基线

### 前置条件

- 企业RDS和FC资源已经购买；
- 工作区正式代码已经完成；
- 当前尚未初始化企业RDS；
- 当前尚未搭建五张简道云正式表。

### 操作

- [ ] 记录当前Git分支和提交：`codex/production-product-archive`。
- [ ] 记录正式数据库模型提交 `572a5ed`。
- [ ] 记录正式API提交 `bf86f58`。
- [ ] 记录仅RDS架构提交 `46064af`。
- [ ] 备份旧测试FC的代码包、环境变量、运行时、启动命令和HTTP触发器URL。
- [ ] 备份销售合同现有前端事件代码。
- [ ] 确认真实密码、Token、API Key和Secret只记录在公司密码管理器中。

### 完成证据

- 一份旧FC配置截图或受控配置记录；
- 一份旧销售合同前端事件备份；
- Git提交号记录完整。

### 阶段门

旧查询方案无法恢复时，不得修改原FC正式版本。优先新建测试版本或新函数完成联调。

## 4. 阶段1：确认地域、VPC和白名单方案

### 前置条件

- 阶段0完成；
- 有权限查看RDS、FC和VPC信息。

### 操作

- [ ] 确认RDS和FC在同一阿里云地域。
- [ ] 记录RDS的VPC ID和内网连接地址。
- [ ] 在FC中选择相同VPC和可用交换机。
- [ ] 记录FC交换机CIDR，例如 `172.16.2.0/24`。
- [ ] 将该交换机CIDR加入RDS白名单。
- [ ] 不开放 `0.0.0.0/0`。
- [ ] 不为数据库申请不必要的公网访问。
- [ ] 打开RDS“账号管理”，确认是否已有高权限管理账号；如果没有，先创建一个并只供DMS建库、授权和迁移使用，禁止填入FC。

### 完成证据

- RDS和FC地域一致；
- FC的VPC配置截图；
- RDS白名单包含准确的交换机CIDR；
- 已记录RDS内网域名和3306端口。
- 已有一个可登录DMS的RDS高权限管理账号。

### 阶段门

地域不同、VPC无法互通或白名单来源不清楚时，不得继续部署FC。先解决网络设计，避免后面把连接错误误判为代码错误。

## 5. 阶段2：初始化企业RDS正式结构

### 前置条件

- 阶段1完成；
- RDS MySQL版本为8.0；
- 有DMS登录和执行建表SQL的权限。

### 使用文件

```text
product-api/schema.sql
```

企业空库不要执行：

```text
product-api/migration_001_product_sync.sql
product-api/migration_002_product_archive_production.sql
```

### 操作

- [ ] 在DMS连接企业RDS。
- [ ] 新建SQL窗口。
- [ ] 完整复制 `product-api/schema.sql`。
- [ ] 先执行DMS语法检查或SQL审核。
- [ ] 确认目标数据库名为 `product_catalog`。
- [ ] 执行完整脚本。
- [ ] 刷新DMS数据库目录。

### 完成证据

以下查询返回5张表：

```sql
SELECT table_name, engine, table_collation
FROM information_schema.tables
WHERE table_schema = 'product_catalog'
ORDER BY table_name;
```

应存在：

```text
product_archive
product_category_dictionary
product_sync_events
product_change_logs
stg_product_archive_import
```

### 阶段门

建表脚本出现任何错误时立即停止。不要只补建报错的某一张表；先确认失败位置和已执行范围，再决定是否在确认安全后重跑完整幂等脚本。

## 6. 阶段3：验证数据库结构

### 前置条件

- 阶段2建表执行成功。

### 操作

- [ ] 检查5张表均使用InnoDB。
- [ ] 检查数据库和表字符集为 `utf8mb4`。
- [ ] 检查分类字典正好14行。
- [ ] 检查唯一键 `uk_product_brand_no` 顺序为 `brand, product_no`。
- [ ] 确认不存在Product No单列唯一键。
- [ ] 检查查询索引：
  - `idx_product_no_status`
  - `idx_product_no_brand_status`
- [ ] 用事务验证相同Product No、不同品牌可以同时存在。
- [ ] 用事务验证相同品牌、相同Product No会被联合唯一键拒绝。
- [ ] 最后执行 `ROLLBACK`，不保留结构验证数据。

### 核对SQL

```sql
SELECT COUNT(*) AS category_count
FROM product_catalog.product_category_dictionary;

SELECT index_name,
       GROUP_CONCAT(column_name ORDER BY seq_in_index) AS index_columns,
       non_unique
FROM information_schema.statistics
WHERE table_schema = 'product_catalog'
  AND table_name = 'product_archive'
GROUP BY index_name, non_unique
ORDER BY index_name;
```

### 完成证据

- 分类数量为14；
- 联合唯一键和查询索引均存在；
- 两个品牌同件号测试成功；
- 同品牌同件号测试得到预期的重复键错误；
- 测试事务已回滚。

### 阶段门

唯一键、索引、字符集或分类数量任何一项不正确，都不得创建业务账号和部署FC。

## 7. 阶段4：创建三个最小权限RDS账号

### 前置条件

- 阶段3全部通过；
- 正式5张表已经存在，因此可以按表授权。

### 操作

- [ ] 在RDS账号管理中创建 `catalog_reader`。
- [ ] 创建 `catalog_writer`。
- [ ] 创建 `catalog_deleter`。
- [ ] 三个账号使用不同随机密码。
- [ ] 按 `正式部署操作手册.md` 第五章执行授权。
- [ ] 分别执行 `SHOW GRANTS`。

### 权限结果

- `catalog_reader`：只允许查询商品和分类字典；
- `catalog_writer`：允许查询、新增、修改商品以及写幂等和审计表，不允许 `DELETE`；
- `catalog_deleter`：允许受控永久删除商品并写幂等和审计表，不允许建表、改表或删库。

### 完成证据

- 三份 `SHOW GRANTS` 输出保存在受控实施记录中；
- writer执行测试性 `DELETE` 被拒绝；
- reader执行测试性 `UPDATE` 被拒绝。

### 阶段门

任何账号权限过大时不得填入FC环境变量。特别是普通写入账号拥有 `DELETE` 时必须先整改。

## 8. 阶段5：部署FC第一阶段配置

这一阶段只验证“FC能够安全访问RDS”，简道云尚未搭建不是阻塞条件。

### 前置条件

- 阶段4完成；
- 三个业务账号和密码已进入受控密码管理器；
- FC已绑定正确VPC和交换机。

### 使用文件

```text
product-api/app.py
product-api/requirements.txt
product-api/.env.example
```

### 操作

- [ ] 新建FC测试函数、测试版本或不承载正式流量的别名。
- [ ] 选择Python 3.10或3.12 Web函数/自定义运行时。
- [ ] 上传 `app.py` 和 `requirements.txt`。
- [ ] 安装依赖：

```bash
python3 -m pip install -t . -r requirements.txt
```

- [ ] 设置启动命令：

```text
gunicorn -b 0.0.0.0:9000 app:app
```

- [ ] 第一阶段只配置以下环境变量：

```text
DB_HOST
DB_PORT=3306
DB_NAME=product_catalog
READ_DB_USER
READ_DB_PASSWORD
WRITE_DB_USER
WRITE_DB_PASSWORD
DELETE_DB_USER
DELETE_DB_PASSWORD
READ_API_TOKEN
CORS_ALLOW_ORIGIN
MAX_BATCH_ROWS=200
MAX_REQUEST_BYTES=1048576
JDY_MAX_CLOCK_SKEW_SECONDS=900
JDY_API_READ_TIMEOUT=1.5
SYNC_WARN_MS=1500
LOG_LEVEL=INFO
```

- [ ] `READ_API_TOKEN`至少32个随机字符。
- [ ] 发布测试版本。
- [ ] 创建HTTPS HTTP触发器，允许GET、POST、OPTIONS。

### 完成证据

使用Bearer Token请求：

```bash
curl -i \
  -H "Authorization: Bearer <READ_API_TOKEN>" \
  "https://<FC测试域名>/health"
```

预期：

```json
{"success":true,"message":"","database":"connected"}
```

### 阶段门

`/health` 未返回200和 `database=connected` 时，不得搭建Webhook。依次检查RDS内网域名、VPC、白名单、数据库名、账号密码和权限，不要通过放开公网或管理员账号绕过问题。

## 9. 阶段6：验证空库查询

### 前置条件

- 阶段5健康检查通过。

### 操作

- [ ] 请求销售查询接口：

```bash
curl -i \
  -X POST \
  -H "Authorization: Bearer <READ_API_TOKEN>" \
  -H "Content-Type: application/json" \
  -d '{"product_no":"TEST-EMPTY-001"}' \
  "https://<FC测试域名>/v1/products/lookup"
```

- [ ] 请求维护查询接口，使用相同不存在件号。
- [ ] 检查FC日志没有SQL、认证或网络错误。

### 完成证据

- HTTP状态为200；
- `match_count=0`；
- `found=false`；
- 不是500或503。

### 阶段门

空库查询不能稳定返回正确空结果时，不得进入简道云字段映射。此时问题仍局限于FC、认证或数据库连接，最容易排查。

## 10. 阶段7：搭建五张简道云正式表

### 前置条件

- 阶段6通过；
- 已确定五张表都放在哪个简道云正式应用中；
- 基础品牌表已经存在。

### 固定搭建顺序

1. 批量新增商品；
2. 批量修改商品资料；
3. 批量维护商品状态；
4. 批量修改低频字段；
5. 商品永久删除。

### 操作

- [ ] 先统一创建五张表共同的主表结果字段：同步状态、成功数量、失败详情、同步时间、Webhook投递ID。
- [ ] 按 `正式部署操作手册.md` 第八章创建每张表的主表和子表字段。
- [ ] 子表最大行数按简道云上限200行设计。
- [ ] 一级、二级分类使用前端联动下拉。
- [ ] 品牌使用现有品牌字典。
- [ ] 修改、状态、低频和删除表保留隐藏的 `product_id`、`version`。
- [ ] Product No在修改流程中只用于查询和核对，不允许用户改变。
- [ ] 永久删除表要求删除原因和固定单选确认值“确认永久删除”。
- [ ] 同步结果字段设置为普通用户不可编辑。

### 完成证据

- 五张表都可以保存草稿；
- 共同结果字段命名一致；
- 子表字段类型和必填规则已逐张核对；
- 尚未启用Webhook。

### 阶段门

表单字段未冻结前，不要填写正式 `jdy_form_mappings.json`。字段删除重建可能改变字段ID，过早配置只会制造无效映射。

## 11. 阶段8：收集简道云标识和凭据

### 前置条件

- 阶段7五张表结构冻结。

### 操作

- [ ] 记录正式应用App ID。
- [ ] 为FC创建最小权限API Key。
- [ ] 记录五张表各自的Entry ID。
- [ ] 逐张复制子表控件ID。
- [ ] 逐张复制所有子字段 `_widget_...` ID。
- [ ] 逐张复制五个结果主表字段ID。
- [ ] 为五张表分别生成不同的Webhook Secret。
- [ ] 复制 `product-api/jdy_form_mappings.example.json`，命名为 `jdy_form_mappings.json`。
- [ ] 将真实字段ID填入 `jdy_form_mappings.json`，禁止只保存在聊天中。

### 完成证据

每张表都有完整的：

```text
Entry ID
Webhook Secret
Subform Widget ID
Row Widget IDs
Result Widget IDs
```

### 阶段门

任何字段ID不确定时不得猜测。应回到简道云表单配置或事件调试数据中重新确认。

## 12. 阶段9：上传字段映射文件并补充FC环境变量

### 前置条件

- 阶段8所有标识和Secret齐全。

### 使用文件

```text
product-api/.env.example
product-api/jdy_form_mappings.example.json
```

### 操作

- [ ] 填写 `JDY_API_KEY` 和 `JDY_APP_ID`。
- [ ] 填写五组 `JDY_*_ENTRY_ID`。
- [ ] 填写五组 `JDY_*_SECRET`。
- [ ] 在本地或FC WebIDE中打开 `jdy_form_mappings.json`。
- [ ] 按真实字段ID填写五组 `form` 和 `result`。
- [ ] 确认每个控件ID非空且同一映射内不重复。
- [ ] 将文件上传到FC `/code/jdy_form_mappings.json`。
- [ ] 环境变量设置 `JDY_MAPPING_FILE=/code/jdy_form_mappings.json`。
- [ ] 更新FC环境变量并发布新的测试版本。
- [ ] 再次验证 `/health` 和空库查询。

### 完成证据

- FC版本发布成功；
- 启动日志没有配置解析错误；
- 健康检查仍然成功；
- 空库查询仍然返回0条。

### 阶段门

FC更新配置后无法启动时，不得配置数据推送。优先检查映射文件名、JSON格式、文件路径、字段ID重复和环境变量值。

## 13. 阶段10：按业务依赖逐条联调五张表

五张表不能随意选择顺序。新增必须最先，永久删除必须最后。

### 13.1 先联调批量新增

- [ ] 在简道云配置新增表数据推送。
- [ ] URL使用 `/v1/webhooks/jdy/products/batch-create`。
- [ ] Secret与 `JDY_CREATE_SECRET` 完全一致。
- [ ] 提交一个专用测试商品，例如 `TEST-FC-0001`。
- [ ] 确认简道云回写“同步成功”和成功数量1。
- [ ] 在DMS确认 `product_archive` 新增1行。
- [ ] 检查 `product_sync_events` 和 `product_change_logs`。
- [ ] 重放相同投递ID，确认商品只新增一次。

完成新增之前，不得测试修改、停用或删除，因为后续操作需要真实 `product_id` 和 `version`。

### 13.2 再联调维护查询和批量修改

- [ ] 给修改表配置维护查询前端事件。
- [ ] 输入 `TEST-FC-0001`。
- [ ] 回填完整商品资料、隐藏 `product_id` 和 `version`。
- [ ] 在原字段修改商品中文名。
- [ ] 配置 `/v1/webhooks/jdy/products/batch-update`。
- [ ] 提交后检查version增加1。
- [ ] 使用旧version再次提交，确认整批失败并提示重新查询。

### 13.3 再联调停用和恢复

- [ ] 给状态表配置维护查询。
- [ ] 配置 `/v1/webhooks/jdy/products/batch-status`。
- [ ] 停用测试商品。
- [ ] 确认销售查询查不到、维护查询仍能查到。
- [ ] 重新查询取得新version。
- [ ] 恢复启用。

### 13.4 再联调低频字段

- [ ] 给低频表配置维护查询。
- [ ] 配置 `/v1/webhooks/jdy/products/batch-low-frequency`。
- [ ] 修改一个低频字段。
- [ ] 确认日常字段未被覆盖。
- [ ] 确认version增加1。

### 13.5 最后联调永久删除

- [ ] 将永久删除表权限仅开放给管理员。
- [ ] 配置 `/v1/webhooks/jdy/products/batch-delete`。
- [ ] 重新查询取得测试商品最新version。
- [ ] 填写删除原因。
- [ ] 在“确认删除”中选择 `确认永久删除`。
- [ ] 提交删除。
- [ ] 确认商品行不存在。
- [ ] 确认 `product_change_logs` 仍保存删除前完整快照。

### 阶段门

五条链路任一存在部分写入、错误回写、版本未增加或审计缺失时，不得进入批量验收。

## 14. 阶段11：批量、并发和故障验收

### 前置条件

- 阶段10五条单条链路全部通过。

### 固定测试顺序

- [ ] 10行全部成功；
- [ ] 10行中1行错误，10行全部不写；
- [ ] 50行全部成功；
- [ ] 200行全部成功；
- [ ] 200行中1行错误，200行全部不写；
- [ ] 同一Deliver ID重复推送，商品只变化一次；
- [ ] 两人查询同一商品后先后修改，后提交者发生version冲突；
- [ ] 数据库提交成功但简道云结果回写失败，重试只补回写；
- [ ] 同Product No不同品牌返回品牌候选；
- [ ] 选择品牌后二次查询只返回对应品牌。

### 完成证据

- 保存每个测试的简道云申请单号；
- 保存对应Deliver ID；
- 保存FC响应时间；
- 保存RDS事件、商品和审计核对结果；
- 200行测试不存在部分成功。

### 阶段门

未通过200行事务、幂等、版本冲突和回写重试四项核心测试时，禁止导入正式数据。

## 15. 阶段12：准备首次正式数据导入

### 前置条件

- 阶段11全部通过；
- 清洗后的正式文件已准备完成；
- 清洗结果保证同一 `(brand, product_no)` 不重复；
- Product No和HSCODE按文本保存。

### 操作

- [ ] 暂停五张维护表对普通用户开放。
- [ ] 创建RDS手动备份，记录备份ID和时间。
- [ ] 记录导入前 `product_archive` 行数。
- [ ] 将正式文件导出为UTF-8 CSV。
- [ ] 核对CSV表头和暂存表字段映射。
- [ ] 大文件拆分时保持相同表头和字段顺序。
- [ ] 为本次导入生成唯一 `import_batch_id`。

### 阶段门

没有导入前备份、文件未清洗完成或字段映射不确定时，不得上传正式CSV。

## 16. 阶段13：导入暂存表并校验

### 前置条件

- 阶段12完成。

### 使用文件

```text
product-api/import_product_archive.sql
```

### 操作

- [ ] 通过DMS将CSV导入 `stg_product_archive_import`。
- [ ] 核对CSV数据行数与暂存表该批次行数。
- [ ] 执行 `import_product_archive.sql` 创建或更新校验过程。
- [ ] 对本次 `import_batch_id` 执行校验。
- [ ] 检查空Product No、格式、必填字段、字段长度、数值、日期和联合键重复。
- [ ] 导出失败行给清洗人员修正。
- [ ] 修正后使用新批次重新导入，不直接在正式表手改。
- [ ] 直到失败数量为0。

### 完成证据

- 暂存表数量与CSV一致；
- 当前批次 `INVALID` 数量为0；
- `(brand, product_no)` 重复检查为0；
- 业务抽查通过。

### 阶段门

只要存在1条失败记录，就不得执行暂存表转正式表。

## 17. 阶段14：事务化转入正式表

### 前置条件

- 阶段13失败数量为0；
- 导入前RDS备份仍可用；
- 当前没有简道云维护写入。

### 操作

- [ ] 使用 `import_product_archive.sql` 的正式转换过程。
- [ ] 确认转换在一个数据库事务中完成。
- [ ] 比较暂存有效行数、正式新增行数和正式表总数。
- [ ] 检查正式表 `(brand, product_no)` 重复为0。
- [ ] 检查多品牌同件号的重复标记。
- [ ] 抽查前导零Product No、中文名、品牌、分类、重量和参考价格。
- [ ] 执行：

```sql
ANALYZE TABLE product_catalog.product_archive;
```

- [ ] 使用FC查询随机抽取的商品。

### 阶段门

数量对不上、抽查错误或查询异常时，不得切换销售合同。停止写入后根据备份和导入记录决定回退，不要直接猜测性删除数据。

## 18. 阶段15：配置销售合同查询

### 前置条件

- 正式数据导入及核对完成；
- 查询接口响应稳定；
- 简道云品牌候选交互已经用测试商品验证。

### 操作

- [ ] 复制整个正式应用作为配置备份，并单独导出`4.3销售合同`数据。
- [ ] 在商品明细新增单行文本`FC查询零件号`，保留原`Product No.`作为FC结果回填字段。
- [ ] 普通公司修改`FC查询零件号`时自动查询FC，不增加查询按钮。
- [ ] 查询请求不传公司信息，FC不执行公司过滤；公司分流仅由简道云字段显隐控制。
- [ ] 返回0条时提示未找到。
- [ ] 返回1条时自动回填。
- [ ] 返回多条时展示品牌预选框，要求用户选择品牌后二次查询。
- [ ] 成都天成智为新能源有限公司和重庆恒飞医疗器械有限公司显示原`选择商品`。
- [ ] 两家公司隐藏且不填写`FC查询零件号`，继续使用原简道云商品档案回填，不调用FC。
- [ ] 普通公司隐藏原`选择商品`；FC结果回填原`Product No.`及商品资料字段。
- [ ] 提交校验阻止0条、多品牌未确认、查询输入与回填Product No不一致及查询失败的明细行。
- [ ] 使用正式测试合同完成冒烟测试。

### 阶段门

0条、1条、多品牌和两家特殊公司的四类流程没有全部验证时，不得向所有销售人员开放。

## 19. 阶段16：正式切换

### 前置条件

- 阶段0～15全部通过；
- 已确定上线窗口、执行人、验收人和回退负责人。

### 操作

- [ ] 创建上线前RDS手动备份并记录备份ID。
- [ ] 保存FC上一个可用版本和别名指向。
- [ ] 确认五张表Webhook URL和Secret为正式值。
- [ ] 发布FC正式版本。
- [ ] 先验证 `/health`。
- [ ] 再验证销售查询。
- [ ] 启用五条正式Webhook。
- [ ] 核对公司显隐后，启用`FC查询零件号`变化查询和候选品牌变化精确查询两条销售合同前端事件。
- [ ] 按人员范围逐步开放维护表权限。
- [ ] 用正式测试件号完成最后一次冒烟测试。

### 阶段门

健康检查或销售查询失败时立即停止，不启用Webhook。查询正常但某张维护表失败时，只停用该表Webhook，不影响其他已验证链路。

## 20. 阶段17：上线后观察与回退

### 首日观察

每小时检查：

- FC 5xx、超时、冷启动和 `elapsed_ms`；
- RDS CPU、连接数、慢SQL、锁等待和磁盘；
- 简道云Webhook失败、重试和长期“待同步”申请；
- `product_sync_events` 长期停留 `processing` 的记录；
- `product_change_logs` 与申请数量是否一致；
- 多品牌提示和特殊公司显隐是否准确。

### 必须回退或暂停的情况

- 查询持续503；
- 200行出现部分成功；
- 相同Deliver ID导致重复变更；
- 大量销售查询错误；
- RDS连接数或锁等待失控；
- 审计记录缺失；
- 永久删除行为与申请不一致。

### 回退顺序

1. 停用五条简道云Webhook并暂停维护表提交；
2. 恢复销售合同原前端事件或暂时关闭云数据库查询；
3. 将FC别名切回上一可用版本；
4. 不删除 `product_sync_events` 和 `product_change_logs`；
5. 根据Deliver ID确定影响批次；
6. 由DBA判断使用补偿SQL还是从RDS备份恢复到新实例；
7. 修复后从单条测试重新开始，不直接恢复全部流量。

## 21. 当前马上执行的最短清单

你现在尚未初始化RDS，也尚未搭建简道云，因此今天先只做以下事项：

- [ ] 完成阶段0：备份旧FC和销售合同事件；
- [ ] 完成阶段1：确认地域、VPC、交换机和RDS白名单；
- [ ] 完成阶段2：在DMS执行 `product-api/schema.sql`；
- [ ] 完成阶段3：检查5张表、14行字典、联合唯一键和索引；
- [ ] 完成阶段4：创建并验证三个数据库业务账号；
- [ ] 完成阶段5：部署FC第一阶段环境变量；
- [ ] 完成阶段6：验证健康检查和空库查询。

以上全部完成后，才开始搭建简道云五张正式表。简道云尚未搭建不会阻碍前六个阶段。

## 22. 文件使用顺序

```text
1. 正式部署操作手册.md
   用于查看各控制台操作和详细SQL。

2. product-api/schema.sql
   阶段2初始化企业空RDS。

3. product-api/.env.example
   阶段5配置RDS和查询变量，阶段9补充简道云变量。

4. product-api/jdy_form_mappings.example.json
   阶段8复制为正式映射文件并填写真实字段ID。

5. product-api/app.py + product-api/requirements.txt
   阶段5部署FC。

6. product-api/APP_PY_EXPLANATION.md
   阶段7～10核对表单逻辑和Webhook处理。

7. product-api/import_product_archive.sql
   阶段13～14导入正式数据。
```

不要对企业空库执行两个 `migration_*.sql` 文件。
