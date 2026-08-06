# AGENTS.md

本文件供 Codex 和其他开发代理接手项目时使用。开始修改前，先阅读根目录 [`README.md`](README.md)、[`product-api/README.md`](product-api/README.md) 和 [`接下来要做的事.md`](接下来要做的事.md)。

## 项目目标

维护一套可审计的商品主数据工作流：

- 从 Excel 商品档案清洗并导入 MySQL；
- 通过阿里云 FC 提供商品查询；
- 通过简道云批量新增、改名、停用和恢复商品；
- 保证批次事务、幂等、并发安全和最小权限。

## 当前最高优先级

在继续开发或导入数据前，先解决数据库模型不一致：

- `product-api/schema.sql`：`products.product_no` 全局唯一；
- `商品档案建表_MySQL8.sql`：`product_archive (brand, product_no)` 联合唯一。

未经用户确认，不要擅自选择其中一种，也不要直接让 API 写入 `product_archive`。确定模型后，必须同步修改数据库结构、查询、Webhook 写入、迁移和测试。

## 开始工作前

1. 执行 `git status --short --branch`，保留用户已有改动。
2. 阅读最近提交和相关计划，区分“已经实现”与“计划实施”。
3. 检查 `.gitignore`，不要提交原始 Excel、CSV、输出报告、ZIP、缓存或本地数据库。
4. 不读取、输出或提交真实密码、Token、API Key、Webhook Secret、证书或 `.env`。
5. 涉及 RDS 迁移、生产 FC 部署或真实简道云推送时，先确认备份和测试环境。

## 代码约定与业务不变量

- Python 目标运行时为 3.10/3.12，主要技术栈为 Flask、SQLAlchemy Core、PyMySQL 和 Requests。
- Product No 是文本标识符：保留前导零，不自动转为数字，不擅自改变大小写。
- 一张简道云申请单最多 200 行。
- 所有批次写入必须整批成功或整批回滚。
- Webhook 使用签名、时间戳和 `X-JDY-DeliverId`；相同投递 ID 不得重复写库。
- 改名和状态变更必须校验 `version`，成功后版本加一。
- 停用只能修改状态，禁止物理删除商品。
- 销售查询只返回 `active`；维护查询可以返回 `active` 和 `inactive`。
- 业务错误回写失败详情并返回 2xx；数据库、网络或简道云 API 故障返回 5xx/503 供重试。
- 简道云结果回写只包含主表结果字段，并保持 `is_start_trigger: false`。
- SQL 必须参数化；禁止将用户值拼接到 SQL，禁止让外部输入控制表名或列名。
- 日志不得记录数据库密码、Bearer Token、Webhook Secret 或简道云 API Key。

## 目录职责

- `product-api/app.py`：运行时代码和 HTTP 路由。
- `product-api/tests/test_app.py`：单元测试；新增行为必须同步增加测试。
- `product-api/schema.sql`：新建精简商品 API 数据库。
- `product-api/migration_001_product_sync.sql`：已有商品表的一次性增量迁移。
- `商品档案建表_MySQL8.sql`：完整商品档案暂存表、正式表和媒体表。
- `docs/plans/`：历史设计和实施计划，不代表生产环境已经完成。
- `接下来要做的事.md`：生产部署、简道云配置和联调清单。

## 启动与验证

在 `product-api` 目录创建虚拟环境并安装依赖：

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

Windows PowerShell：

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

每次修改 Python 代码后至少运行：

```bash
python -m py_compile app.py
python -m unittest discover -s tests -v
```

数据库结构修改还应完成：

- 在临时 MySQL 8.0 实例执行新建或迁移脚本；
- 检查索引、约束和字符集；
- 验证旧数据兼容性；
- 为不可逆迁移写明备份、预检查和回退步骤。

## 完成标准

任务只有在以下条件满足后才算完成：

- 实现、数据库脚本、测试和文档保持一致；
- 单元测试通过，或明确记录无法运行的环境原因；
- 不包含凭据、原始业务数据和生成物；
- `git diff` 只包含本任务范围内的修改；
- 对部署或数据迁移风险给出清楚的操作顺序；
- 若改变接口、环境变量或表结构，同步更新 `README.md`、`.env.example` 和相关 SQL。

## Git 约定

- 默认从 `main` 创建 `codex/` 前缀分支，除非用户明确要求直接提交当前分支。
- 提交前检查 `git diff --check`、测试结果和 `git status`。
- 使用聚焦且可读的提交信息，不提交无关文件。
- 不使用强制推送，不重写共享分支历史。
- 推送失败时先检查远端分支是否前进，禁止用 `--force` 绕过。
