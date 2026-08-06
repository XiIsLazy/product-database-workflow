# product-database-workflow

商品档案数据库与业务同步工作流。仓库目前包含两条相关但尚未完全整合的工作线：

1. 从康明斯、小松、卡特商品档案 Excel 提取字段规则，设计完整商品档案数据库；
2. 使用阿里云函数计算（FC）、RDS MySQL 和简道云，实现商品查询、批量新增、改名及状态维护。

> 当前最重要的架构问题：FC API 使用的 `products` 表以 `product_no` 单列唯一；完整商品档案表使用 `(brand, product_no)` 联合唯一。在导入完整商品数据或改造 API 前，必须先统一这两个模型。

## 当前完成情况

### 1. 完整商品档案数据模型

- 已对两份商品档案的“规范说明书”和“模版”工作表完成字段分析，两份模板均为 28 个业务字段。
- 已生成 MySQL 8.0 建表脚本 [`商品档案建表_MySQL8.sql`](商品档案建表_MySQL8.sql)：
  - `stg_product_archive_import`：原始导入暂存表，允许先接收脏数据；
  - `product_archive`：清洗后的正式商品档案表；
  - `product_media`：一对多照片及视频明细表；
  - 正式表使用 `(brand, product_no)` 联合唯一索引；
  - 包含非负数、分类条件必填等检查约束。
- 已完成一次全量重复检查：共扫描 1,666,327 条记录，发现 2,421 个重复组合、2,478 条多余记录。其中 1,761 组完全重复，660 组存在字段冲突。
- 原始 Excel、重复明细报告和其他数据输出默认不提交 Git，规则见 [`.gitignore`](.gitignore)。

### 2. 商品查询与简道云批量同步 API

[`product-api`](product-api) 已实现一个 Flask 应用，设计用于部署到阿里云 FC：

| 功能 | 方法与路径 |
|---|---|
| 健康检查 | `GET /health` |
| 销售合同查询（仅启用商品） | `POST /v1/products/lookup` |
| 维护查询（启用及停用商品） | `POST /v1/products/maintenance-lookup` |
| 简道云批量新增 | `POST /v1/webhooks/jdy/products/batch-create` |
| 简道云批量修改名称 | `POST /v1/webhooks/jdy/products/batch-rename` |
| 简道云批量维护状态 | `POST /v1/webhooks/jdy/products/batch-status` |

已实现的后端能力包括：

- 每批 1～200 行校验；
- 整批成功或整批回滚的 MySQL 事务；
- 查询 Bearer Token 鉴权；
- 简道云 Webhook 签名和时间戳校验；
- 使用 `X-JDY-DeliverId` 防止重复写库；
- 使用 `version` 做乐观并发控制；
- 商品停用采用软删除，保留历史记录和 Product No；
- 将成功数量、失败详情、同步时间和投递 ID 回写简道云主表；
- 业务校验失败返回 2xx，基础设施故障返回 5xx/503 供简道云重试；
- 查询和写入数据库账号可分离配置。

数据库初始化、旧表迁移、环境变量和部署说明位于：

- [`product-api/schema.sql`](product-api/schema.sql)
- [`product-api/migration_001_product_sync.sql`](product-api/migration_001_product_sync.sql)
- [`product-api/.env.example`](product-api/.env.example)
- [`product-api/README.md`](product-api/README.md)
- [`product-api/APP_PY_EXPLANATION.md`](product-api/APP_PY_EXPLANATION.md)

### 3. 测试与文档

- [`product-api/tests/test_app.py`](product-api/tests/test_app.py) 当前包含 21 个单元测试，覆盖批次解析、业务校验、查询权限、Webhook 签名、同步结果回写、路由分发和重试策略；2026-08-06 本地验证结果为 21/21 通过。
- `product-api/app.py` 已通过 Python 语法编译检查。
- 批量同步设计、实现计划和表单调整记录保存在 [`docs/plans`](docs/plans)。
- 生产部署和联调步骤已整理在 [`接下来要做的事.md`](接下来要做的事.md)。

## 未完成事项

以下事项按优先级排列。

### P0：统一数据库模型

- 决定业务唯一键最终采用：
  - `product_no` 全局唯一；或
  - `(brand, product_no)` 联合唯一。
- 明确 `product-api/schema.sql` 中的精简 `products` 表与根目录完整 `product_archive` 表的关系：合并、映射，或分别作为业务表与主数据表。
- 在模型确定后，同步修改 API 查询条件、批量写入逻辑、数据库迁移脚本和测试。
- 导入完整商品档案前，人工处理 2,421 个重复组合，特别是 660 组字段冲突。

### P1：部署前准备

- 备份当前可用的 FC 代码、全部环境变量、触发器地址和 RDS。
- 在 RDS 检查或迁移 `products` 表，并创建 `product_sync_events`。
- 创建三张简道云申请表，确认子表字段、主表字段、真实 `_widget_...` ID、`entry_id` 和 `app_id`。
- 创建最小权限的简道云 API Key、Webhook Secret、RDS 只读账号和受限写入账号。
- 将真实配置录入 FC 环境变量；禁止将密钥写入仓库或部署包。

### P1：部署与联调

- 部署新版 FC 前先验证现有销售查询不受影响。
- 依次验证健康检查、销售查询、维护查询、单条新增、重复新增、改名、停用、恢复启用和版本冲突。
- 验证相同 `X-JDY-DeliverId` 重放时不会重复写库。
- 依次进行 10、50、200 行批量测试，并确认任一行失败时整批回滚。
- 验证三张表单的同步结果回写不会再次触发 Webhook。
- 记录 200 行同步耗时；若经常超过简道云同步响应窗口，改为异步任务或消息队列。

### P2：质量与运维

- 在临时 MySQL 8.0 实例上增加真实数据库集成测试。
- 为数据库迁移建立可重复的预检查脚本和回滚说明。
- 确认价格币种、公司编码、媒体存储方式以及多适用机型的数据建模方案。
- 清理或归档已经执行完成的计划文档，避免“计划”与“当前状态”混淆。

## 启动和测试方法

### 环境要求

- Python 3.10 或 3.12（与阿里云 FC 推荐运行时一致）；
- MySQL 8.0；
- 可选：阿里云 FC、RDS 和简道云测试应用。

### 安装依赖

macOS / Linux：

```bash
cd product-api
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

Windows PowerShell：

```powershell
cd product-api
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

### 准备数据库

新建测试数据库时执行：

```bash
mysql -h <host> -u <user> -p < schema.sql
```

升级已有商品表时，必须先创建 RDS 手动备份，再执行一次：

```bash
mysql -h <host> -u <user> -p < migration_001_product_sync.sql
```

不要在未确认字段现状时重复执行迁移脚本。

### 配置环境变量

复制 [`product-api/.env.example`](product-api/.env.example) 作为本地参考，并将其中占位值替换为测试环境配置。应用直接读取系统环境变量，不应把真实 `.env` 提交到 Git。

至少需要配置：

- 数据库：`DB_HOST`、`DB_PORT`、`DB_NAME`、`DB_USER`、`DB_PASSWORD`；
- 查询鉴权：`READ_API_TOKEN`；
- 三个 Webhook Secret；
- 三组表单字段映射和结果字段映射；
- 简道云 API Key、应用 ID 和三个表单 ID。

### 运行测试

在 `product-api` 目录执行：

```bash
python -m py_compile app.py
python -m unittest discover -s tests -v
```

测试代码会设置不会连接真实数据库的默认环境变量，并通过 mock 隔离数据库与简道云 HTTP 请求。

### 本地启动

所有环境变量配置完成后，在 `product-api` 目录执行：

```bash
gunicorn -b 0.0.0.0:9000 app:app
```

开发时也可以执行：

```bash
python app.py
```

健康检查需要 Bearer Token：

```bash
curl -H "Authorization: Bearer $READ_API_TOKEN" \
  http://127.0.0.1:9000/health
```

Windows PowerShell 示例：

```powershell
Invoke-RestMethod `
  -Headers @{ Authorization = "Bearer $env:READ_API_TOKEN" } `
  -Uri http://127.0.0.1:9000/health
```

## 关键设计决定

1. **一个 FC Web 函数承载查询和三个 Webhook。** 通过路由级鉴权区分销售查询与简道云推送，减少部署单元。
2. **批次写入采用单事务。** 任何一行校验失败时整批回滚，避免申请单部分成功、部分失败。
3. **幂等键使用 `X-JDY-DeliverId`。** 简道云重试不能导致商品被重复创建或重复修改。
4. **并发控制使用 `version`。** 表单查询时保存版本号，提交时比较版本；`updated_at` 主要供用户查看。
5. **停用是软删除。** 不执行物理 `DELETE`，停用商品仍占用业务编号并可恢复。
6. **商品名称允许重复。** 唯一性由商品编号模型承担，而不是 `product_name`。
7. **读写账号分离且写账号不授予 DELETE。** 降低查询接口泄露或误操作的影响范围。
8. **简道云结果只回写主表字段。** 请求包含 `is_start_trigger: false`，避免改写子表或产生回调循环。
9. **原始 Excel 与分析输出不进入 Git。** 这些文件体积大，且可能包含业务数据；仓库只保存可复现的规则、代码和结构定义。
10. **Product No 必须按文本处理。** 不转换大小写，不转数值，保留前导零；完整商品档案导入时另行执行清洗和标准化。

## 项目结构

```text
.
├── README.md                         # 项目总览和交接状态
├── AGENTS.md                         # Codex/开发代理工作约定
├── 商品档案建表_MySQL8.sql           # 完整商品档案模型
├── 接下来要做的事.md                 # 生产部署与联调清单
├── 阿里云账号授权指南.md             # RAM 最小权限建议
├── docs/plans/                       # 历史设计与实现计划
└── product-api/
    ├── app.py                        # Flask/FC 应用
    ├── schema.sql                    # 精简商品 API 新库结构
    ├── migration_001_product_sync.sql# 旧商品表升级脚本
    ├── requirements.txt              # Python 依赖
    ├── .env.example                  # 环境变量模板
    └── tests/test_app.py             # 单元测试
```
