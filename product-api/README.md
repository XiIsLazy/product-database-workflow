# 商品档案 FC API

> **正式改造状态（2026-08-10）：** `schema.sql` 已切换到正式 `product_archive` 联合唯一模型，但当前 `app.py` 仍读取旧 `products` 表。除第 7 节的正式数据库说明外，本 README 的接口、表单、环境变量和部署内容描述的是旧测试版；完成 API 改造前，不要把当前 `app.py` 与新版正式结构组合部署。

一个阿里云函数计算 Web 函数，同时承载商品查询及简道云三张申请表的
批量同步。每张申请单支持 1～200 行，整批成功或整批失败。

## 1. 接口

| 用途 | 方法和路径 | 数据范围 |
|---|---|---|
| 销售合同查询 | `POST /v1/products/lookup` | 仅启用商品 |
| 维护表查询 | `POST /v1/products/maintenance-lookup` | 启用和停用商品 |
| 批量新增 | `POST /v1/webhooks/jdy/products/batch-create` | 1～200 行 |
| 批量修改名称 | `POST /v1/webhooks/jdy/products/batch-rename` | 1～200 行 |
| 批量状态维护 | `POST /v1/webhooks/jdy/products/batch-status` | 1～200 行 |

查询接口使用 Bearer Token。Webhook 分别验证简道云签名和
`X-JDY-DeliverId`，相同投递 ID 不会重复写库。

## 2. 三张简道云表单

### 共同主表字段

三张申请表的主表统一增加：

- 流水号：简道云流水号控件、自动生成、不可编辑；
- 同步状态：下拉选择；
- 成功数量：数字；
- 失败详情：多行文本；
- 同步时间：日期时间（类型选择“年-月-日 时:分:秒”）；
- Webhook 投递 ID：单行文本。

流水号推荐分别使用以下前缀：

| 申请表 | 流水号格式 | 示例 |
|---|---|---|
| 批量新增商品 | `SPXZ-yyyyMMdd-流水号` | `SPXZ-20260728-0001` |
| 批量修改商品名称 | `SPXG-yyyyMMdd-流水号` | `SPXG-20260728-0001` |
| 批量维护商品状态 | `SPZT-yyyyMMdd-流水号` | `SPZT-20260728-0001` |

其中 `SP` 表示“商品”，`XZ/XG/ZT` 分别表示新增、修改和状态。流水号
供用户查询、沟通和审计，不参与 Product No 唯一约束，也不能替代
`X-JDY-DeliverId` 的接口幂等控制。当前 FC 不读取流水号，因此不需要
将流水号加入 `JDY_*_FORM_MAP`。

### 批量新增商品

子表单字段：

- Product No：必填、可编辑；
- Product Name：必填、可编辑；
- 查询提示：只读，可选。

### 批量修改商品名称

子表单字段：

- Product No：必填、可编辑；
- 当前 Product Name：查询回填、只读；
- 修改后 Product Name：修改名称时必填；
- 查询时更新时间：查询回填、只读；
- 原版本号：查询回填、隐藏；
- 当前状态：查询回填、只读；
- 查询提示：只读。

修改名称允许处理启用和停用商品，但不会改变商品状态。单条修改就是
子表单只填一行。

### 批量维护商品状态

主表除共同字段外，再增加：

- 操作类型：单选字段，选项为 `停用商品`、`恢复启用商品`；
- 操作原因：单行文本、必填。

一张申请只能选择一种操作，不能在同一批次混合停用和恢复。

子表单字段：

- Product No：必填、可编辑；
- Product Name：查询回填、只读；
- 查询时更新时间：查询回填、只读；
- 原版本号：查询回填、隐藏；
- 当前状态：查询回填、只读；
- 查询提示：只读。

选择“停用商品”时，只允许处理启用商品；停用采用软删除，只把
`product_status` 改为 `inactive`。选择“恢复启用商品”时，只允许处理
停用商品，并把状态改回 `active`。两种操作都不会修改 Product Name。

## 3. 前端查询事件

修改名称表和状态维护表中，Product No 发生变化时：

1. 先清空当前行以前回填的名称、时间、版本、状态和提示；
2. 调用 `/v1/products/maintenance-lookup`；
3. 找到商品后，只回填当前子表行；
4. 将返回的 `version` 写入隐藏的“原版本号”；
5. 将 `updated_at` 写入只读的“原更新时间”。

请求示例：

```http
POST /v1/products/maintenance-lookup
Authorization: Bearer <READ_API_TOKEN>
Content-Type: application/json

{"product_no":"00012345"}
```

返回示例：

```json
{
  "success": true,
  "found": true,
  "data": {
    "product_no": "00012345",
    "product_name": "测试商品",
    "product_status": "active",
    "updated_at": "2026-07-28T10:30:00",
    "version": 3
  }
}
```

销售合同继续调用 `/v1/products/lookup`；停用商品在该接口中按“未找到”
处理。

## 4. 简道云数据推送

三张申请表分别配置“数据推送”，只选择“有新数据提交时”：

```text
https://你的FC域名/v1/webhooks/jdy/products/batch-create
https://你的FC域名/v1/webhooks/jdy/products/batch-rename
https://你的FC域名/v1/webhooks/jdy/products/batch-status
```

三个推送分别生成 Secret，并写入：

- `JDY_CREATE_SECRET`；
- `JDY_RENAME_SECRET`；
- `JDY_STATUS_SECRET`。

不要使用“数据修改时推送”。FC 回写同步结果时设置了
`is_start_trigger: false`，避免形成重复触发。

## 5. 字段 ID 映射

从简道云表单设计或数据推送示例中取得真实 `_widget_...` 字段 ID，
配置以下变量：

- `JDY_CREATE_FORM_MAP`；
- `JDY_RENAME_FORM_MAP`；
- `JDY_STATUS_FORM_MAP`。

每个映射包含：

```json
{
  "subform": "_widget_child_table",
  "main": {
    "operation": "_widget_operation",
    "operation_reason": "_widget_operation_reason"
  },
  "row": {
    "product_no": "_widget_product_no",
    "product_name": "_widget_product_name"
  }
}
```

新增表和修改名称表的 `main` 为 `{}`；状态维护表的 `main` 映射
`operation` 和 `operation_reason`。操作原因属于整张申请单，不在子表
每一行重复保存。完整格式见 `.env.example`。

当前三张表的实际 FORM_MAP：

```json
{
  "JDY_CREATE_FORM_MAP": "{\"subform\":\"_widget_1785120408336\",\"main\":{},\"row\":{\"product_no\":\"_widget_1785120408338\",\"product_name\":\"_widget_1785293530821\"}}",
  "JDY_RENAME_FORM_MAP": "{\"subform\":\"_widget_1785120408336\",\"main\":{},\"row\":{\"product_no\":\"_widget_1785120408338\",\"current_product_name\":\"_widget_1785120408339\",\"new_product_name\":\"_widget_1785224164489\",\"original_updated_at\":\"_widget_1785120408340\",\"original_version\":\"_widget_1785292246466\"}}",
  "JDY_STATUS_FORM_MAP": "{\"subform\":\"_widget_1785120408336\",\"main\":{\"operation\":\"_widget_1785225083243\",\"operation_reason\":\"_widget_1785315298996\"},\"row\":{\"product_no\":\"_widget_1785120408338\",\"product_name\":\"_widget_1785120408339\",\"original_updated_at\":\"_widget_1785120408340\",\"original_version\":\"_widget_1785233349309\"}}"
}
```

当前三张表的实际 RESULT_FIELD_MAP：

```json
{
  "JDY_CREATE_RESULT_FIELD_MAP": "{\"sync_status\":\"_widget_1785210705527\",\"success_count\":\"_widget_1785210705533\",\"error_detail\":\"_widget_1785210705537\",\"synced_at\":\"_widget_1785210705535\",\"deliver_id\":\"_widget_1785210705536\"}",
  "JDY_RENAME_RESULT_FIELD_MAP": "{\"sync_status\":\"_widget_1785210705527\",\"success_count\":\"_widget_1785210705533\",\"error_detail\":\"_widget_1785210705537\",\"synced_at\":\"_widget_1785210705535\",\"deliver_id\":\"_widget_1785210705536\"}",
  "JDY_STATUS_RESULT_FIELD_MAP": "{\"sync_status\":\"_widget_1785210705527\",\"success_count\":\"_widget_1785210705533\",\"error_detail\":\"_widget_1785210705537\",\"synced_at\":\"_widget_1785210705535\",\"deliver_id\":\"_widget_1785210705536\"}"
}
```

三张表还要分别配置 `JDY_*_RESULT_FIELD_MAP`。结果映射只能放主表的
五个结果字段，不能放子表字段，否则回写时可能改变子表内容。

## 6. 简道云 API 回写

在简道云管理后台获取 API Key，并在 FC 设置：

- `JDY_API_KEY`；
- `JDY_APP_ID`；
- `JDY_CREATE_ENTRY_ID`；
- `JDY_RENAME_ENTRY_ID`；
- `JDY_STATUS_ENTRY_ID`。

数据库业务校验失败时，FC 回写“同步失败”和前 20 条错误，并向
Webhook 返回 2xx，不反复重试不可自动修复的数据。

数据库或简道云 API 暂时不可用时，FC 返回 503，由简道云重试。数据库
已成功但结果回写失败时，重试会命中投递 ID 幂等记录，只重新回写结果，
不会重复修改商品。

## 7. 数据库准备

企业空库新建正式数据库时执行：

```text
schema.sql
```

首次 DMS 导入先把清洗数据写入 `stg_product_archive_import`，再按以下脚本说明调用校验和转正式表过程：

```text
import_product_archive.sql
```

正式表为 `product_archive`，内部主键为 `product_id`，唯一键为
`(brand, product_no)`；相同 Product No、不同品牌允许存在。正式表不保存
`brand_code`，图片和视频暂时只预留引用字段。

`migration_001_product_sync.sql` 只属于旧测试模型。若必须保留旧 `products`
数据，先备份并执行 `schema.sql`，人工补齐映射后再参考
`migration_002_product_archive_production.sql`；该脚本保留旧表，不自动推断品牌。

以下旧账号授权示例只适用于当前尚未改造的 `app.py`，正式账号授权将在 API
改造阶段同步替换：

推荐分别创建账号：

```sql
GRANT SELECT
ON product_catalog.products
TO 'catalog_api'@'%';

GRANT SELECT, INSERT, UPDATE
ON product_catalog.products
TO 'catalog_writer'@'%';

GRANT SELECT, INSERT, UPDATE
ON product_catalog.product_sync_events
TO 'catalog_writer'@'%';
```

写入账号不授予 `DELETE`，进一步保证只能软删除。

## 8. FC 部署

1. Python 运行时建议使用 3.10 或 3.12；
2. 内存建议 512 MB，单实例并发设为 1～5；
3. 函数超时建议 10 秒；
4. HTTP 触发器认证方式设为“无需认证”；
5. RDS 和 FC 位于同地域、同 VPC；
6. 将 `.env.example` 中所有占位值改为实际值并录入 FC 环境变量；
7. 入口命令使用 `gunicorn -b 0.0.0.0:9000 app:app`；
8. 上传部署包后，先验证查询，再接入三个 Webhook。

不要把 `.env`、数据库密码、API Key 或 Webhook Secret 打进部署包。
HTTP 触发器必须选择“无需认证”，因为查询和 Webhook 已分别在
`app.py` 中完成鉴权。

当前 `product-api.zip` 是源码包。在 FC WebIDE 的 `/code` 目录上传
`app.py` 和 `requirements.txt` 后执行：

```bash
pip install -t . -r requirements.txt
```

然后使用：

```text
gunicorn -b 0.0.0.0:9000 app:app
```

## 9. 验收顺序

依次验证：

1. 带 Bearer Token 调用 `/health`；
2. 查询启用和停用商品；
3. 单条新增和重复新增；
4. 单条修改名称；
5. 填写主表操作原因后停用商品；
6. 填写主表操作原因后恢复启用；
7. Product No 批内重复和数据库重复；
8. 任一行失败时整批不写入；
9. 版本冲突；
10. 相同 Webhook 投递 ID 重复发送；
11. 依次测试 10、50、200 行；
12. 三张申请表的同步结果回写。

正式版完整实施计划见：

```text
docs/plans/2026-08-10-enterprise-production-deployment.md
```

## 10. 本地测试与打包

```bash
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
```

在 `product-api` 目录执行：

```bash
zip -r product-api.zip app.py requirements.txt
```

如果采用 FC 控制台“在线安装依赖”，上传上述文件即可；如果 FC 不在线
安装依赖，需要先把依赖安装到同一目录，再把整个目录打包。
