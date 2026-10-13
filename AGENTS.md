# AGENTS.md

本文件供 Codex 和其他开发代理接手项目时使用。开始修改前，先阅读根目录 [`README.md`](README.md)、[`product-api/README.md`](product-api/README.md) 和正式部署计划 [`05-初始部署与计划/设计与实施计划/2026-08-10-enterprise-production-deployment.md`](05-初始部署与计划/设计与实施计划/2026-08-10-enterprise-production-deployment.md)。

## 项目目标

维护一套可审计的商品主数据工作流：

- 从 Excel 商品档案清洗并导入 MySQL；
- 通过阿里云 FC 提供商品查询；
- 通过简道云批量新增、资料修改、状态维护、低频维护和受控永久删除；
- 保证批次事务、幂等、并发安全和最小权限。

## 当前最高优先级

正式模型已经由用户确认并写入 SQL：

- 正式表为 `product_archive`，内部主键为 `product_id`；
- 业务唯一键为 `(brand, product_no)`；
- 相同 Product No、不同品牌允许存在；
- `is_duplicate_product_no` 按全部启用和停用记录计算。

正式 API、五条 Webhook、幂等、审计、SQL 和本地测试已经完成并统一到 `product_archive`。系统当前只使用企业 RDS MySQL，不依赖单独缓存服务。当前最高优先级是：先在隔离 MySQL 8 测试库完成真实集成测试，再按 `正式部署操作手册.md` 配置企业 RDS、FC 和简道云。未经备份和测试环境验证，不得直接切换正式流量。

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
- 日常资料、低频字段和状态变更必须校验 `version`，成功后版本加一。
- 日常停用只能修改状态；永久删除仅允许经独立表单确认、完整审计并使用专用数据库账号执行。
- 销售查询只返回 `active`；维护查询可以返回 `active` 和 `inactive`。
- 业务错误回写失败详情并返回 2xx；数据库、网络或简道云 API 故障返回 5xx/503 供重试。
- 简道云结果回写只包含主表结果字段，并保持 `is_start_trigger: false`。
- SQL 必须参数化；禁止将用户值拼接到 SQL，禁止让外部输入控制表名或列名。
- 日志不得记录数据库密码、Bearer Token、Webhook Secret 或简道云 API Key。

## 目录职责

- `product-api/app.py`：运行时代码和 HTTP 路由。
- `product-api/jdy_form_mappings.example.json`：五张简道云表的字段映射模板；正式映射文件不提交Git。
- `product-api/tests/test_app.py`：单元测试；新增行为必须同步增加测试。
- `product-api/schema.sql`：企业空库正式完整结构。
- `product-api/migration_001_product_sync.sql`：旧测试表的历史迁移，不用于企业空库。
- `product-api/migration_002_product_archive_production.sql`：旧测试表到正式表的受控参考迁移。
- `product-api/import_product_archive.sql`：DMS 暂存数据校验和原子转正式表。
- `商品档案建表_MySQL8.sql`：与 `product-api/schema.sql` 对齐的正式完整结构。
- `01-项目说明/`：项目整体说明与接手入口。
- `02-当前版本/`：当前批量查询快照、插件代码及正式销售合同配置。
- `03-使用手册/`：销售、采购、商品维护、运维及测试验收资料。
- `04-历史版本/`：旧查询方案和阶段记录，不作为当前生产配置依据。
- `05-初始部署与计划/设计与实施计划/`：历史设计和实施计划，不代表生产环境已经完成。
- `05-初始部署与计划/设计与实施计划/2026-08-10-enterprise-production-deployment.md`：正式生产实施基线。
- `05-初始部署与计划/部署手册/正式部署操作手册.md`：面向实施人员的逐步生产操作、验收和回退清单。

2026-09-30目录整理后，先读`01-项目说明/项目整体说明.md`了解最新业务范围。旧阶段中的部署待办应与用户确认和云端状态交叉核对；`product-api/app.py`包含后续优化，当前不依赖migration003的批量查询代码快照位于`02-当前版本/FC代码/app.py`。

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
