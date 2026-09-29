# Sales Contract Batch Lookup Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** 在不启用 migration003 和近似匹配的前提下，为销售合同测试拷贝表单增加一次处理最多 200 行的批量精确查询按钮，保留现有单条查询接口和 FC 回退版本。

**Architecture:** 简道云主表按钮将子表的查询 Product No 和可选候选品牌整体发送到新增 `POST /v1/products/batch-lookup`。FC 在一次 SQL 中按 Product No 集合查询启用商品，再按请求顺序生成等长返回数组，使简道云可以按位置回填每行。多品牌时只提示候选品牌，不锁定商品；销售选择品牌后再点同一按钮查询。

**Tech Stack:** Python 3.10, Flask, SQLAlchemy Core, MySQL 8, Alibaba Cloud FC, JianDaoYun frontend events.

---

## Task 1: 锁定生产基线与回退点

- [x] 导出 FC 数字版本 2 的代码与配置。
- [x] 核对线上 `app.py` 与 Git 精确匹配基线一致。
- [ ] 部署后保留数字版本 2，不删除原 `production` 回退点。

## Task 2: 新增批量精确查询接口

**Files:**

- Modify: `product-api/app.py`
- Modify: `product-api/tests/test_app.py`
- Create: `delivery/product-api-batch-lookup-pre-migration003/app.py`

- [x] 新增 `POST /v1/products/batch-lookup`，保留 `POST /v1/products/lookup`。
- [x] 支持最多 200 行和可选的同位品牌数组。
- [x] 只查 `product_status='active'`，只使用现有 `product_no` 索引和正式表字段。
- [x] 一次集合 SQL 查询，返回顺序、行数与输入完全一致。
- [x] 0 条、1 条、多品牌、品牌二次查询、空值和非法值均给出可回填结果。
- [x] 批量接口不调用近似匹配，不读取 migration003 检索列。

## Task 3: 测试与部署包

- [x] 增加顺序保持、重复输入、多品牌、可选品牌、超过 200 行、鉴权、CORS 和数据库故障回归测试。
- [x] 执行 `python -m py_compile app.py`。
- [x] 执行 `python -m unittest discover -s tests -v`（57项通过）。
- [x] 从 FC 版本 2 完整导出包生成 pre-migration003 部署 ZIP，确认不含近似匹配和 migration003 列。
- [x] 修复部署 ZIP 中 `bin/gunicorn` 的 Unix 可执行权限，并重新校验压缩包完整性和 `app.py` 哈希。

## Task 4: FC 灰度发布与验收

- [ ] 仅更新 `LATEST`，先验证 `/health`、旧 `/lookup` 和新 `/batch-lookup`。
- [ ] 发布新数字版本，记录版本号和描述。
- [ ] 将 `production` 别名切换到新版本后，再通过 `https://api.pehoz.com` 做一次旧新接口验收。
- [ ] 若任一验收失败，立即将 `production` 别名切回版本 2。

## Task 5: 简道云测试拷贝表单

> 2026-09-22实测阻塞：主表按钮的标准自定义请求无法在Body中选择商品明细子字段，不能直接发送整列查询Product No和候选品牌。以下任务等待改用自定义前端插件或调整输入交互后继续。

- [ ] 仅修改 `4.3销售合同_测试_拷贝`（entry_id `6ab239f0b08ba411e01e0a09`）。
- [ ] 新增主表按钮“批量查询商品”。
- [ ] 按钮前端事件一次传入查询 Product No 数组和候选品牌数组。
- [ ] 将返回数组直接回填到原商品明细子表，不清空子表。
- [ ] 关闭该拷贝表单的查询 Product No 逐行自动查询，避免快速填报引发 N 次并发请求。
- [ ] 实测 0/1/多品牌和至少一组 20 行快速填报，不提交测试合同。

## Task 6: 交付逐屏操作手册

- [x] 记录表单实际按钮位置、前端事件每一屏配置和字段映射。
- [x] 记录日常使用、多品牌二次查询、异常处理和一键回退方法。
- [x] 手册不记录 Token、数据库凭据或 Webhook Secret。
