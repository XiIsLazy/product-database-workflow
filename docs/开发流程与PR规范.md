# 开发流程与 PR 规范

本文件规定本项目「从需求到代码」的标准路径。核心原则：**一个代码块一次 PR，一次 PR 只做一件事。**

适用范围：`product-api/` 代码与测试、根目录 SQL、简道云字段映射模板、部署与启动配置、会影响业务行为的文档。
纯文字说明（手册措辞、排版）也走 PR，但可用 `docs:` 类型的轻量流程。

---

## 一、整体流程

```text
① 需求登记
   02-当前版本/当前待办.md 或需求说明
        │
        ▼
② 影响分析（这个需求动到哪一层）
   交互层（简道云表单/插件） · 服务层（FC） · 数据层（RDS/SQL） · 文档
        │
        ▼
③ 方案设计
   docs/plans/YYYY-MM-DD-主题.md（小改动写入 PR 描述）
        │
        ▼
④ 建分支
   feat|fix|docs|chore/<模块>-<简述>
        │
        ▼
⑤ 实现一个代码块（只改本 PR 范围内的文件）
        │
        ▼
⑥ 本地验证
   py_compile → unittest → 隔离 MySQL（动 SQL 时）
        │
        ▼
⑦ 提 PR（按模板填 6 项必填）
        │
        ▼
⑧ Review 通过 → 合并 → 删除分支
        │
        ▼
⑨ 部署与回写
   LATEST → 发布版本 → 切 production 别名 → 更新待办/手册/版本记录
```

任何一步不通过，回到上一步，不得跳过 ⑥ 直接 ⑦，也不得跳过 ⑦ 直接改主干。

---

## 二、代码块划分（PR 的最小单元）

一个「代码块」= 一个可以单独验收、单独回退的改动单元。下表是当前项目的固定划分，新增模块按同样粒度追加。

| 编号 | 代码块 | 主要文件 / 函数 | 单独提 PR 的理由 |
|---|---|---|---|
| CB-01 | 销售单条查询 | `lookup_response`、`lookup_rows`、`fetch_lookup_rows`、`/v1/products/lookup` | 直接面向销售合同，失败影响签单 |
| CB-02 | 近似匹配 | `approximate_*`、`product_no_search_values` | 只影响「查不到时给候选」，可独立回退 |
| CB-03 | 批量查询 | `parse_batch_lookup_request`、`normalize_batch_lookup_rows`、`fetch_batch_lookup_rows`、`batch_lookup_result_rows`、`/v1/products/batch-lookup` | 销售合同主链路，行序与回填必须逐行验证 |
| CB-04 | 维护查询 | `/v1/products/maintenance-lookup`、`include_inactive` 分支 | 维护人员可见停用商品，数据范围不同 |
| CB-05 | 新增查重 | `create_check_response`、`/v1/products/create-check` | 决定能否新增，需与唯一键口径一致 |
| CB-06 | Webhook 公共骨架 | `verify_jdy_webhook`、`parse_batch_payload`、`claim_event`、`finish_event`、`process_batch_event`、`handle_batch_webhook` | 签名、幂等、事务边界，改动风险最高 |
| CB-07 | 五类写入规则 | `fetch_products_for_update`、`validate_database_state`、`execute_mutations`、`recalculate_duplicate_flags`、五条 webhook 路由 | 新增/修改/状态/低频/删除各自独立验收 |
| CB-08 | 数据库结构与迁移 | `schema.sql`、`商品档案建表_MySQL8.sql`、`migration_00X_*.sql`、`import_product_archive.sql` | 不可逆，必须单独 PR 并附备份与回退 |
| CB-09 | 简道云字段映射与表单配置 | `jdy_form_mappings.example.json`、插件代码文档、正式切换手册 | 配置错误会静默写错字段 |
| CB-10 | 部署与运行配置 | `requirements.txt`、启动命令、`.env.example`、部署包说明 | 影响所有接口，需单独回退 |
| CB-11 | 测试基线 | `product-api/tests/*`、`local-mysql/` | 可与被测代码同 PR，但不得混入业务改动 |
| CB-12 | 纯文档 | `01-`～`05-` 目录 | 无运行影响，走 `docs:` |

**拆分规则**

- 一个 PR 只能命中上表的一行；跨两行必须拆成两个 PR，后者依赖前者时在描述中写「依赖 #PR 编号」。
- CB-08 不得与其他任何代码块同 PR，即使只是「顺手加个字段」。
- CB-09 改动若同时需要改 FC 代码，先合 CB-09 的代码侧 PR，再单独合配置侧 PR。
- 重构不算独立代码块：与其所服务的功能同 PR，且 PR 中业务行为必须零变化（附前后对比证据）。

---

## 三、分支与提交

| 项目 | 规则 |
|---|---|
| 基线分支 | `main` 为受保护分支，只接受 PR 合并；日常开发从 `main` 拉分支 |
| 长期分支 | `codex/production-product-archive` 为当前交付/部署分支，改动同样走 PR，不直接 push |
| 分支命名 | `feat/batch-upload-excel`、`fix/product-no-slash`、`docs/pr-workflow`、`chore/deps-openpyxl` |
| 一次分支 | 只服务一个 PR，合并后删除 |
| 提交信息 | `feat: 简述` / `fix: 简述` / `test: 简述` / `docs: 简述` / `chore: 简述`，正文写「为什么」而不是「改了什么」 |
| 推送 | 禁止 `--force`、禁止改写已推送历史；推送失败先比对远端是否前进 |

---

## 四、PR 描述模板

复制以下模板填写，六项必填缺一不可：

```markdown
## 代码块
CB-03 批量查询

## 为什么改
（业务背景、触发的问题、关联待办条目或需求文档链接）

## 改了什么
- 文件 1：具体改动点
- 文件 2：具体改动点

## 影响面
- 接口：/v1/products/batch-lookup（请求/响应是否变化）
- 数据库：无 / 新增迁移 migration_00X（表、索引、回退方式）
- 简道云：无 / 需同步调整的字段或事件
- 兼容性：旧调用方是否需要同步升级

## 测试证据
- `python -m py_compile app.py` 通过
- `python -m unittest discover -s tests -v`：通过 X 项，跳过 Y 项（原因：…）
- 隔离 MySQL 集成测试：通过 / 未运行（原因）
- 手工验证：接口 + 简道云场景，附关键返回或截图

## 部署与回退
- 部署方式：LATEST → 发布版本 N → 切 production 别名
- 回退方式：别名切回版本 N-1 / 关闭功能开关 BULK_IMPORT_ENABLED / 回滚迁移步骤
- 是否影响正在进行中的业务：是 / 否
```

---

## 五、合并门禁（Review 清单）

Review 者逐项确认，任一项不满足则不合并：

- [ ] PR 只命中一个代码块，`git diff` 无范围外文件
- [ ] 新增或修改的行为有对应测试；无法运行时写清环境原因
- [ ] 测试结果是实际运行的，不是「应该会通过」
- [ ] 涉及 SQL：`schema.sql`、建表脚本、迁移脚本三处结构一致，且有备份与回退说明
- [ ] 涉及接口：README 接口表、`.env.example`、`product-api/README.md` 已同步
- [ ] 涉及简道云：字段映射模板与操作手册已同步，明确由谁在何时改正式表单
- [ ] 无凭据、无真实业务数据、无 ZIP / 缓存 / 导出媒体
- [ ] 已写明部署顺序与回退点，未把「代码合并」等同于「生产已生效」
- [ ] 业务不变量未被破坏：`(brand, product_no)` 唯一、Product No 保留前导零、批次整批回滚、幂等投递、销售只查 active

---

## 六、部署与收尾

合并只是「代码进了仓库」，不等于上线。部署按下列顺序，并在 PR 或部署记录中留痕：

1. 上传或更新 FC `LATEST`，用测试触发器验证（不触碰正式流量）。
2. 验证通过后发布数字版本（快照固定，不可修改）。
3. 将 `production` 别名切到新版本，旧版本保留用于回退。
4. 用正式地址复测关键接口与简道云表单。
5. 更新 `02-当前版本/当前待办.md`、相关手册与版本记录，写明 Git 提交、版本号、切换时间和回退点。

数据库迁移不得与代码发布合并成一次「一起上」，须先迁移并校验，再切代码。

---

## 七、常见错误做法

| 错误做法 | 后果 |
|---|---|
| 把销售查询、维护写库、迁移脚本放进同一个 PR | 出问题时无法判断该回退哪一层 |
| 本地测试未跑就写「测试通过」 | 上线后才发现断言本身有缺陷 |
| 先改正式简道云表单，再补代码 PR | 中间态会写错字段或拦错提交 |
| 直接 push 长期分支，不留 PR | 无法复盘改动原因，也无法单独回退 |
| 合并 PR 后就直接对外宣布上线 | 别名未切，线上仍是旧代码 |
