# `app.py` 中文说明

本文解释 `app.py` 的职责、主要函数、三张简道云表单的字段映射，以及
一次查询或同步请求在程序中的完整处理过程。

## 1. 程序用途

`app.py` 是部署到阿里云函数计算 FC 的 Flask 应用，连接 RDS MySQL，
同时提供两类能力：

1. 商品查询：供简道云前端事件和销售合同查询商品；
2. 商品同步：接收简道云 Webhook，批量新增、改名、停用或恢复商品。

当前对应三张简道云申请表：

| 表单 | action | operation |
|---|---|---|
| 批量新增商品 | `create` | `create` |
| 批量修改商品名称 | `rename` | `rename` |
| 批量维护商品状态 | `status` | `deactivate` 或 `reactivate` |

每张申请支持 1～200 行。写入使用一个数据库事务，任意一行不符合规则，
整批都不会修改商品表。

## 2. 接口一览

### 查询接口

```text
POST /v1/products/lookup
POST /v1/products/maintenance-lookup
GET  /health
```

- `/lookup`：仅查询 `active` 商品，供销售合同使用；
- `/maintenance-lookup`：可查询 `active` 和 `inactive` 商品，供改名及
  状态维护表使用；
- `/health`：检查数据库连接状态；
- 三个接口均使用 `Authorization: Bearer <READ_API_TOKEN>`。

### Webhook 接口

```text
POST /v1/webhooks/jdy/products/batch-create
POST /v1/webhooks/jdy/products/batch-rename
POST /v1/webhooks/jdy/products/batch-status
```

三个接口分别使用自己的 Webhook Secret 验证简道云签名。

## 3. 一次 Webhook 的处理流程

```text
简道云提交申请
    ↓
校验时间戳、签名和 X-JDY-DeliverId
    ↓
读取主表操作类型和子表单 1～200 行
    ↓
校验必填项、长度和批内重复 Product No
    ↓
开启 MySQL 事务
    ↓
按 Product No 排序并加 FOR UPDATE 锁
    ↓
校验商品是否存在、状态是否正确、version 是否一致
    ↓
全部通过：统一写入并提交
任一失败：商品表不写入
    ↓
更新 product_sync_events 审计记录
    ↓
调用简道云 API 回写同步状态、数量和错误
```

## 4. 顶部常量

```python
MAX_BATCH_ROWS = 200
PRODUCT_NO_MAX_LENGTH = 64
PRODUCT_NAME_MAX_LENGTH = 255
REASON_MAX_LENGTH = 512
```

这些常量限制：

- 每个子表单最多 200 行；
- Product No 最长 64 个字符；
- Product Name 最长 255 个字符；
- 停用原因最长 512 个字符。

`MAX_CONTENT_LENGTH` 限制整个 HTTP 请求体大小，默认 512 KB，可通过
`MAX_REQUEST_BYTES` 调整。

## 5. `OPERATION_ALIASES`

```python
OPERATION_ALIASES = {
    "deactivate": "deactivate",
    "停用商品": "deactivate",
    "停用": "deactivate",
    "reactivate": "reactivate",
    "恢复启用商品": "reactivate",
    "恢复启用": "reactivate",
}
```

状态维护表的“操作类型”可能传中文，也可能传英文。该字典把不同文本
统一转换为程序内部使用的：

- `deactivate`：停用；
- `reactivate`：恢复启用。

改名表没有操作类型，程序直接把它识别为 `rename`。

## 6. `DEFAULT_FORM_MAPPINGS`

`DEFAULT_FORM_MAPPINGS` 描述程序如何从简道云请求中找到字段。

```python
{
    "subform": "子表单控件ID",
    "main": {
        "主表逻辑字段名": "简道云主表字段ID"
    },
    "row": {
        "子表逻辑字段名": "简道云子表字段ID"
    }
}
```

### `subform`

表示商品明细子表单本身的字段 ID。程序先通过它取得完整的子表数组。

### `main`

表示简道云主表中的业务字段，不是数据库主表。

- 新增表：`main` 为空；
- 改名表：`main` 为空；
- 状态维护表：`main.operation` 对应主表“操作类型”。

状态操作放在主表，是为了保证一张申请只能统一停用或统一恢复，不能在
同一批次混合两种动作。

### `row`

表示每一条子表行中的字段。例如：

```python
"row": {
    "product_no": "_widget_product_no",
    "product_name": "_widget_product_name"
}
```

左侧是 `app.py` 使用的固定逻辑名称，右侧是简道云真实字段 ID。

代码中的默认值主要用于本地测试。FC 上应通过以下环境变量配置真实 ID：

```text
JDY_CREATE_FORM_MAP
JDY_RENAME_FORM_MAP
JDY_STATUS_FORM_MAP
```

流水号、同步状态和同步时间虽然位于主表，但程序不需要从 Webhook 中
读取它们，因此不放进这里。同步结果由独立的
`JDY_*_RESULT_FIELD_MAP` 回写。

## 7. 数据库连接

`build_engine()` 使用 SQLAlchemy 和 PyMySQL 建立连接池。

程序支持查询和写入使用不同数据库账号：

```text
READ_DB_USER / READ_DB_PASSWORD
WRITE_DB_USER / WRITE_DB_PASSWORD
```

如果没有分别配置，就回退到：

```text
DB_USER / DB_PASSWORD
```

推荐：

- 查询账号只有 `SELECT` 权限；
- 写入账号只有商品表及审计表所需的 `SELECT/INSERT/UPDATE` 权限；
- 写入账号不授予 `DELETE`，保证停用只能采用软删除。

连接参数启用了：

- `pool_pre_ping`：使用连接前检测连接是否有效；
- `pool_recycle=300`：定期回收连接；
- 连接、读取和写入超时；
- `utf8mb4` 字符集。

## 8. 查询认证与 Webhook 验签

### `check_read_token()`

检查查询接口的 Bearer Token，并使用 `hmac.compare_digest()` 做安全比较。

### `verify_jdy_webhook()`

依次检查：

1. 对应表单的 Secret 是否配置；
2. `nonce`、`timestamp`、`X-JDY-Signature` 是否存在；
3. `X-JDY-DeliverId` 是否存在且长度合法；
4. 请求时间是否超过允许偏差；
5. 请求正文的 SHA1 签名是否正确；
6. 请求体是否为有效 JSON 对象。

签名不正确的请求不会进入数据库处理。

## 9. 字段解析

### `unwrap_widget_value()`

兼容两种简道云字段格式：

```json
{"_widget_no": "P001"}
```

以及：

```json
{"_widget_no": {"value": "P001"}}
```

### `load_form_mapping()`

从环境变量读取 JSON 字段映射，并检查：

- `subform` 是否为字符串；
- `main` 是否为对象；
- `row` 是否为对象；
- 所有字段 ID 是否为非空字符串。

### `mapped_value()`

根据映射取得字段值。它也允许直接使用逻辑字段名，便于本地测试。

### `parse_batch_payload()`

负责：

- 取得简道云申请数据 ID；
- 状态表解析主表操作类型；
- 取得子表数组；
- 给每行分配从 1 开始的行号；
- 读取每行字段；
- 调用基础校验；
- 生成统一的 `batch` 对象。

生成结果示例：

```json
{
  "source_data_id": "简道云数据ID",
  "action": "status",
  "operation": "deactivate",
  "rows": [
    {
      "row_no": 1,
      "product_no": "P001",
      "original_version": 3,
      "deactivation_reason": "停售"
    }
  ]
}
```

## 10. 两层校验

### 第一层：`validate_batch_rows()`

在访问数据库前检查：

- 子表是否有数据；
- 是否超过 200 行；
- Product No 是否为空或超长；
- 同一批次 Product No 是否重复；
- 新增时 Product Name 是否有效；
- 改名时新名称和原版本号是否存在；
- 停用时停用原因是否存在；
- 恢复时不要求停用原因。

### 第二层：`validate_database_state()`

锁定数据库记录后检查：

- 新增：Product No 无论启用或停用，只要存在就拒绝；
- 改名：商品必须存在，新名称不能和当前名称相同；
- 停用：商品必须存在且当前为 `active`；
- 恢复：商品必须存在且当前为 `inactive`；
- 改名、停用、恢复的 `version` 必须与查询时一致。

页面展示的更新时间仅供用户参考，隐藏的 `version` 才是真正的并发控制
字段。

## 11. 商品查询

### `fetch_product()`

查询单个 Product No。

- 销售查询传入 `include_inactive=False`；
- 维护查询传入 `include_inactive=True`。

### `fetch_products_batch()`

一次查询一个批次中的全部商品。写入前会：

- 对 Product No 排序；
- 使用 `FOR UPDATE` 加行锁；
- 减少两个批次同时操作相同商品时发生覆盖或死锁的风险。

所有 SQL 参数都通过 SQLAlchemy 绑定，不直接拼接用户输入。

## 12. 数据库写入

### `insert_product_rows()`

批量插入新商品：

- 默认状态为 `active`；
- 初始 `version` 为 1；
- 记录来源数据 ID、投递 ID 和操作人。

### `mutate_product_rows()`

根据 `operation` 执行：

- `rename`：修改 `product_name`；
- `deactivate`：把状态改为 `inactive`；
- `reactivate`：把状态改为 `active`。

每次成功操作都会：

- `version = version + 1`；
- 更新 `updated_at`；
- 记录来源表单、简道云数据 ID、投递 ID和操作人。

没有执行数据库 `DELETE`。

## 13. 事务、幂等和审计

### `process_batch_event()`

这是批量写入的核心事务函数。

```python
with write_engine.begin() as connection:
```

表示代码块正常结束时提交，发生异常时自动回滚。

处理顺序：

1. 按 `X-JDY-DeliverId` 查询审计记录；
2. 如果已经处理，直接返回旧结果，不重复写商品；
3. 写入 `processing` 审计记录；
4. 锁定本批商品；
5. 完成数据库状态校验；
6. 全部通过后写入商品；
7. 记录修改前、修改后数据和最终状态。

`X-JDY-DeliverId` 是接口幂等键。表单流水号用于用户查询和沟通，不能
替代投递 ID。

## 14. 简道云结果回写

### `result_field_mapping()`

读取每张表的结果字段映射：

```text
JDY_CREATE_RESULT_FIELD_MAP
JDY_RENAME_RESULT_FIELD_MAP
JDY_STATUS_RESULT_FIELD_MAP
```

必须包含：

- `sync_status`；
- `success_count`；
- `error_detail`；
- `synced_at`；
- `deliver_id`。

### `format_error_detail()`

生成用户可读的错误信息，最多回写前 20 条错误。

### `update_jdy_sync_result()`

调用简道云 V5 修改单条数据接口，将结果写回原申请：

- 同步成功或同步失败；
- 成功数量；
- 错误详情；
- UTC 格式同步时间；
- Webhook 投递 ID。

请求设置 `is_start_trigger: False`，避免回写结果再次触发表单自动化。

回写只包含主表结果字段，不包含子表单，避免意外改变子表数据。

## 15. Webhook 通用入口

`handle_batch_webhook()` 被三条 Webhook 路由共同调用。

它负责：

1. 验签；
2. 忽略非 `data_create` 事件；
3. 加载表单映射；
4. 解析并校验批次；
5. 调用数据库事务；
6. 回写简道云结果；
7. 生成 HTTP 响应。

### 业务错误

例如 Product No 重复、商品状态错误或版本冲突：

- 商品表不写入；
- 简道云回写“同步失败”；
- Webhook 返回 2xx；
- 避免重复重试无法自动修复的业务数据。

### 系统错误

例如 RDS 或简道云 API 暂时不可用：

- 返回 HTTP 503；
- 由简道云执行重试；
- 重试命中相同投递 ID 时不会重复修改商品。

## 16. 响应头和跨域

`add_response_headers()` 为响应增加：

- 禁止 MIME 类型嗅探；
- 禁止被 iframe 嵌入；
- 不发送来源页面；
- 禁止缓存；
- 查询接口的 CORS 头。

`CORS_ALLOW_ORIGIN` 应尽量设置为实际允许的简道云来源，不建议生产环境
长期使用无限制的 `*`。

## 17. 环境变量分类

### 数据库

```text
DB_HOST
DB_PORT
DB_NAME
DB_USER
DB_PASSWORD
READ_DB_USER
READ_DB_PASSWORD
WRITE_DB_USER
WRITE_DB_PASSWORD
```

### 查询和 Webhook 认证

```text
READ_API_TOKEN
JDY_CREATE_SECRET
JDY_RENAME_SECRET
JDY_STATUS_SECRET
JDY_MAX_CLOCK_SKEW_SECONDS
```

### 表单字段映射

```text
JDY_CREATE_FORM_MAP
JDY_RENAME_FORM_MAP
JDY_STATUS_FORM_MAP
```

### 简道云 API 回写

```text
JDY_API_KEY
JDY_APP_ID
JDY_CREATE_ENTRY_ID
JDY_RENAME_ENTRY_ID
JDY_STATUS_ENTRY_ID
JDY_CREATE_RESULT_FIELD_MAP
JDY_RENAME_RESULT_FIELD_MAP
JDY_STATUS_RESULT_FIELD_MAP
JDY_API_READ_TIMEOUT
```

### 服务参数

```text
MAX_REQUEST_BYTES
CORS_ALLOW_ORIGIN
LOG_LEVEL
```

完整示例见 `.env.example`。

## 18. 启动方式

本地调试：

```bash
python app.py
```

生产环境建议：

```bash
gunicorn -b 0.0.0.0:9000 app:app
```

`app:app` 的含义是：

- 前一个 `app`：Python 文件 `app.py`；
- 后一个 `app`：文件中的 Flask 应用对象 `app = Flask(__name__)`。

## 19. 修改时的注意事项

1. 不要把真实数据库密码、API Key 或 Secret 写进 `app.py`；
2. 不要删除 `X-JDY-DeliverId` 幂等检查；
3. 不要把子表单放进简道云结果回写数据；
4. 不要用 `updated_at` 替代 `version` 做并发校验；
5. Product No 必须继续保留数据库唯一约束；
6. 状态表主表操作值必须是“停用商品”或“恢复启用商品”；
7. 新增新的表单字段时，同时更新环境变量映射和自动化测试；
8. 修改接口路径后，需要同步修改简道云数据推送地址。

## 20. 相关文件

- `app.py`：FC 应用代码；
- `.env.example`：环境变量和字段映射示例；
- `README.md`：部署及简道云配置步骤；
- `schema.sql`：新建数据库脚本；
- `migration_001_product_sync.sql`：已有商品表升级脚本；
- `tests/test_app.py`：自动化测试；
- `product-api.zip`：FC 源码部署包。
