# 商品档案 FC API

一个阿里云函数计算 Web 函数，同时承载商品查询及简道云三张申请表的
批量同步。每张申请单支持 1～200 行，整批成功或整批失败。

## 1. 接口

| 用途 | 方法和路径 | 数据范围 |
|---|---|---|
| 销售合同查询 | `POST /v1/products/lookup` | 仅启用商品 |
| 维护表查询 | `POST /v1/products/maintenance-lookup` | 启用和停用商品 |
| 批量新增 | `POST /v1/webhooks/jdy/products/batch-create` | 1～200 行 |
| 批量修改/恢复 | `POST /v1/webhooks/jdy/products/batch-maintain` | 1～200 行 |
| 批量停用 | `POST /v1/webhooks/jdy/products/batch-deactivate` | 1～200 行 |

查询接口使用 Bearer Token。Webhook 分别验证简道云签名和
`X-JDY-DeliverId`，相同投递 ID 不会重复写库。

## 2. 三张简道云表单

### 批量新增商品

主表增加以下同步结果字段：

- 同步状态：单行文本；
- 成功数量：数字；
- 失败详情：多行文本；
- 同步时间：单行文本；
- Webhook 投递 ID：单行文本。

子表单字段：

- Product No：必填、可编辑；
- Product Name：必填、可编辑；
- 查询提示：只读，可选。

### 批量修改商品

主表除上述同步结果字段外，再增加“操作类型”单选字段，选项值必须
使用：

- `修改商品名称`；
- `恢复启用商品`。

一张申请只能执行一种操作。单条修改就是子表单只填一行。

子表单字段：

- Product No：必填、可编辑；
- 当前 Product Name：查询回填、只读；
- 修改后 Product Name：修改名称时必填；
- 原更新时间：查询回填、只读；
- 原版本号：查询回填、隐藏；
- 当前状态：查询回填、只读；
- 查询提示：只读。

“恢复启用商品”只处理停用商品，不修改商品名称。

### 批量停用商品

子表单字段：

- Product No：必填、可编辑；
- Product Name：查询回填、只读；
- 原更新时间：查询回填、只读；
- 原版本号：查询回填、隐藏；
- 当前状态：查询回填、只读；
- 停用原因：必填；
- 查询提示：只读。

停用是软删除：只把 `product_status` 改为 `inactive`，Product No
仍然占用，数据库记录不会被删除。

## 3. 前端查询事件

修改表和停用表中，Product No 发生变化时：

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
https://你的FC域名/v1/webhooks/jdy/products/batch-maintain
https://你的FC域名/v1/webhooks/jdy/products/batch-deactivate
```

三个推送分别生成 Secret，并写入：

- `JDY_CREATE_SECRET`；
- `JDY_MAINTAIN_SECRET`；
- `JDY_DEACTIVATE_SECRET`。

不要使用“数据修改时推送”。FC 回写同步结果时设置了
`is_start_trigger: false`，避免形成重复触发。

## 5. 字段 ID 映射

从简道云表单设计或数据推送示例中取得真实 `_widget_...` 字段 ID，
配置以下变量：

- `JDY_CREATE_FORM_MAP`；
- `JDY_MAINTAIN_FORM_MAP`；
- `JDY_DEACTIVATE_FORM_MAP`。

每个映射包含：

```json
{
  "subform": "_widget_child_table",
  "main": {
    "operation": "_widget_operation"
  },
  "row": {
    "product_no": "_widget_product_no",
    "product_name": "_widget_product_name"
  }
}
```

新增表和停用表的 `main` 为 `{}`。完整格式见 `.env.example`。

三张表还要分别配置 `JDY_*_RESULT_FIELD_MAP`。结果映射只能放主表的
五个结果字段，不能放子表字段，否则回写时可能改变子表内容。

## 6. 简道云 API 回写

在简道云管理后台获取 API Key，并在 FC 设置：

- `JDY_API_KEY`；
- `JDY_APP_ID`；
- `JDY_CREATE_ENTRY_ID`；
- `JDY_MAINTAIN_ENTRY_ID`；
- `JDY_DEACTIVATE_ENTRY_ID`。

数据库业务校验失败时，FC 回写“同步失败”和前 20 条错误，并向
Webhook 返回 2xx，不反复重试不可自动修复的数据。

数据库或简道云 API 暂时不可用时，FC 返回 503，由简道云重试。数据库
已成功但结果回写失败时，重试会命中投递 ID 幂等记录，只重新回写结果，
不会重复修改商品。

## 7. 数据库准备

新建数据库时执行：

```text
schema.sql
```

旧商品表升级时，先创建 RDS 手动备份，再执行：

```text
migration_001_product_sync.sql
```

`products.product_no` 是唯一约束；`product_name` 没有唯一约束，可以
重名。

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

## 9. 验收顺序

依次验证：

1. 查询启用和停用商品；
2. 单条新增、修改名称、恢复、停用；
3. 200 行批量操作；
4. Product No 批内重复和数据库重复；
5. 任一行失败时整批不写入；
6. 版本冲突；
7. 相同 Webhook 投递 ID 重复发送；
8. 无效签名、过期时间戳和简道云 API 超时；
9. 三张申请表的同步结果回写。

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
