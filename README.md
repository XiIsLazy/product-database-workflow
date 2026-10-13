# 商品档案数据库与业务工作流

本仓库维护商品档案主数据、阿里云 FC 查询与同步 API、简道云维护表和销售合同商品查询配置。根目录 README 是项目入口；详细操作按下方文档索引进入。

## 当前状态（2026-09-29）

- **商品档案云端主流程已上线**：企业 RDS、正式商品数据、FC 查询与维护 API、简道云五张维护表及五条 Webhook 已完成基础验收。生产环境状态基线见[上线剩余待办](04-历史版本/阶段记录/上线剩余待办.md)及[正式部署操作手册](05-初始部署与计划/部署手册/正式部署操作手册.md)。
- **销售合同已正式完成切换**：这是用户于 2026-09-29 确认的最新状态。普通公司使用零件号批量查询；多品牌结果由用户选择候选品牌后，点击当前行的“确认品牌”完成精确查询。成都天成、重庆欧正及恒飞继续沿用“选择商品”方式；分流由简道云表单配置控制，FC 不按公司过滤。
- **新旧方式并存**：销售合同保留旧“选择商品”路径作为指定公司的业务方式及回退路径。修改正式表单前先核对公司显隐、字段校验和流程流转校验。
- **边界说明**：销售合同切换完成不代表商品档案 API 的所有后续优化均已部署。`migration_003`、新版 FC 及近似匹配能力是否已在生产启用，须以实际 RDS/FC 配置和验收记录为准，不以本地代码或计划文档推断。
- **2026-09-30本地采购修复**：当前交付代码已按采购新注意事项补齐半角点号与括号支持，解决`ISC8.3-285`被旧格式校验拒绝的问题。测试已通过，正式FC尚未部署；见[修复与上线检查](02-当前版本/采购件号字符规则修复与上线检查.md)。

## 系统结构

```text
简道云销售合同与维护表
          │ HTTPS / Webhook
          ▼
      阿里云 FC API
          │ VPC 内网
          ▼
      企业 RDS MySQL
```

`product_archive` 是商品档案事实来源。正式业务唯一键为 `(brand, product_no)`，同一零件号允许对应不同品牌。Product No 始终作为文本保存，必须保留前导零。

## 接口一览

| 功能 | 方法与路径 |
|---|---|
| 健康检查 | `GET /health` |
| 销售商品查询 | `POST /v1/products/lookup` |
| 批量销售查询 | `POST /v1/products/batch-lookup` |
| 维护商品查询 | `POST /v1/products/maintenance-lookup` |
| 新增组合查重 | `POST /v1/products/create-check` |
| 批量新增 | `POST /v1/webhooks/jdy/products/batch-create` |
| 批量修改日常资料 | `POST /v1/webhooks/jdy/products/batch-update` |
| 批量维护状态 | `POST /v1/webhooks/jdy/products/batch-status` |
| 批量修改低频字段 | `POST /v1/webhooks/jdy/products/batch-low-frequency` |
| 受控永久删除 | `POST /v1/webhooks/jdy/products/batch-delete` |

## 重要业务与安全约束

- 销售查询只返回启用商品；维护查询可查询启用和停用商品。
- 简道云每张申请单最多 200 行；批量写入必须整批成功或整批回滚。
- Webhook 通过签名、时间戳和 `X-JDY-DeliverId` 防止伪造和重复处理。
- 日常停用是软删除；永久删除须经独立流程、完整审计并使用专用数据库账号。
- SQL 使用参数化查询；日志、文档和 Git 中不得包含真实密码、Token、API Key、Webhook Secret 或 `.env`。
- 数据库迁移、FC 流量切换和正式简道云配置必须遵循备份、测试、验收和回退顺序。

## 文件导航（2026-09-30整理）

| 分组 | 入口 | 内容 |
|---|---|---|
| 01 项目说明 | [项目整体说明](01-项目说明/项目整体说明.md) | 业务目标、系统组成、上线范围、版本边界及接手说明 |
| 02 当前版本 | [当前版本资料](02-当前版本/README.md) | 批量查询代码快照、插件代码、正式销售合同配置 |
| 03 使用手册 | [按角色找手册](03-使用手册/README.md) | 销售、采购、商品维护、运维和测试验收 |
| 04 历史版本 | [历史资料](04-历史版本/README.md) | 已被替代的查询方案、早期测试与阶段记录 |
| 05 初始部署与计划 | [部署与计划](05-初始部署与计划/README.md) | 初始部署、各阶段设计、数据库脚本入口及后续迁移 |

开发代码、依赖、SQL与测试仍在[product-api](product-api/README.md)。当前批量查询交付快照集中在[当前版本FC代码](02-当前版本/FC代码/app.py)，与包含后续检索优化的开发代码分开存放。

根目录[商品档案建表脚本](商品档案建表_MySQL8.sql)保留原路径，以兼容已有测试。独立的零件号转换Skill继续位于`delivery/sales-part-number-converter/`。本地“导出文件”和忽略的生成物未参与本次移动。

原文件名与新位置的对应关系见[文件整理对照表](01-项目说明/文件整理对照表.md)。

## 本地验证

在 `product-api` 目录运行：

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m py_compile app.py
python -m unittest discover -s tests -v
```

需要隔离的 MySQL 8 测试库时，按 `product-api/README.md` 中的说明显式配置测试权限和连接参数。禁止对生产数据库运行会创建或删除测试库的集成测试。

## Git 与敏感文件

当前项目工作分支为 `codex/production-product-archive`。不要将原始 Excel/CSV、导出报告、部署 ZIP、缓存、本地数据库、正式字段映射或任何凭据提交到 Git。项目状态文档中的“已完成”仍应与当前云端配置和验收记录交叉核对。
