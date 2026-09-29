# `app.py` 正式版中文说明

## 1. 程序职责

`app.py` 部署为一个阿里云 FC Web 函数，直接连接 RDS MySQL，承担：

1. 销售合同按 Product No 查询启用商品；
2. 简道云维护表查询启用和停用商品的完整资料；
3. 接收五张简道云表的批量新增、日常资料修改、状态维护、低频字段维护和永久删除 Webhook；
4. 将同步状态、成功数量、错误详情、同步时间和投递 ID 回写申请单主表。

程序只读写正式表 `product_archive`，不会写旧测试表 `products`。

## 2. 查询过程

查询接口都要求 `Authorization: Bearer <READ_API_TOKEN>`。

```text
POST /v1/products/lookup
POST /v1/products/maintenance-lookup
```

- 销售查询只查 `active`；维护查询可查 `active` 和 `inactive`。
- 销售查询先删除双方全部空白字符并执行精确匹配；仅空格不同仍是精确命中。
- 只匹配一条时，响应的 `data` 返回商品字段。
- 匹配多条品牌时，返回 `match_count`、`requires_brand=true` 和 `candidates`，不自动选品牌。
- 用户选择候选品牌后，用 `product_no + brand` 再查一次。
- 维护查询额外返回隐藏字段 `product_id`、`version`；修改和删除提交时必须原样带回。
- 每次查询都通过SQLAlchemy连接池访问RDS，并使用Product No及品牌索引定位记录。

销售查询未传品牌且精确匹配为0条时，才查询受控近似候选。输入去空格后至少2个字符，
正式件号只允许在前缀或后缀多1～2位，或前后各多1位；另允许纯连字符差异。
品牌不参与候选过滤和排序，候选按正式零件号去重后最多返回3项。近似结果只写入
`approximate_candidates_text`和结构化`approximate_candidates`，`data`保持为空，销售必须
复制候选正式零件号重新查询。近似候选及未命中响应会把销售结果字段明确返回为空，供
简道云清除上一轮残留值。

RDS保存四个不对外展示的检索字段：去空格值、去空格去连字符值、倒序值和去首尾值。
后缀查询使用正向`输入值%`，前缀查询使用倒序`倒序输入值%`；不使用`%输入值%`全表包含扫描。

销售合同的普通公司由新增`FC查询零件号`字段变化自动发起查询，结果回填原`Product No.`和商品资料字段，不设置查询按钮。两家公司继续使用原`选择商品`。公司信息不传给FC，接口不按公司过滤；公司分流只存在于简道云字段显隐配置中。

## 3. 五张维护表

| 表单 | 路径 | 作用 |
|---|---|---|
| 批量新增商品 | `/v1/webhooks/jdy/products/batch-create` | 新建完整日常字段 |
| 批量修改商品资料 | `/v1/webhooks/jdy/products/batch-update` | 修改除 Product No 外的日常字段 |
| 批量维护商品状态 | `/v1/webhooks/jdy/products/batch-status` | 停用或恢复启用 |
| 批量修改低频字段 | `/v1/webhooks/jdy/products/batch-low-frequency` | 公司编码、尺寸、重量、价格快照等 |
| 商品永久删除 | `/v1/webhooks/jdy/products/batch-delete` | 经确认后物理删除错误数据 |

每张申请单必须带简道云数据 `_id`，子表为 1～200 行。修改、状态、低频和删除行必须带 `product_id + product_no + version`。Product No 不允许修改。

## 4. Webhook 处理顺序

```text
简道云提交申请
  → 校验时间戳、签名、X-JDY-DeliverId
  → 读取正式字段映射并校验申请单和1～200行子表
  → 在MySQL事务内认领deliver_id
  → 按稳定顺序锁定受影响商品
  → 校验唯一键、product_id、product_no、version和状态
  → 整批更新商品、重复标记和逐商品审计
  → 提交事务
  → 回写简道云主表结果
```

任何一行业务错误都会令整批商品变更回滚。业务错误回写后响应 2xx；数据库、网络或简道云回写故障响应 503，供简道云重试。

`product_sync_events.deliver_id` 是幂等权威。数据库已经提交、但结果回写失败时，相同投递 ID 的重试只补做回写，不会再次变更商品。

## 5. 唯一键、重复标记和并发

- 数据库唯一键是 `(brand, product_no)`。
- 同品牌同件号拒绝新增；同件号不同品牌允许新增。
- `is_duplicate_product_no` 统计启用和停用的全部记录。
- 新增第二个品牌或永久删除其中一个品牌时，在同一事务重算相关 Product No 的所有重复标记。
- 修改、状态维护和删除通过 `version` 防止用户覆盖别人刚刚提交的修改；成功后资料和状态变更版本加一。
- 商品变更和 `product_change_logs` 前后快照在同一事务完成。

## 6. 字段映射

字段映射默认从 `/code/jdy_form_mappings.json` 读取。该文件由 `jdy_form_mappings.example.json` 复制而来，每张表的 `form` 格式为：

```json
{
  "subform": "_widget_子表ID",
  "main": {"逻辑字段": "_widget_主表字段ID"},
  "row": {"逻辑字段": "_widget_子表字段ID"}
}
```

每张表的 `result` 只映射主表的：

```text
sync_status, success_count, error_detail, synced_at, deliver_id
```

映射中的控件 ID 必须为非空字符串且不能重复。完整逻辑字段清单见 `jdy_form_mappings.example.json`。不要凭显示名称猜控件 ID，应从简道云正式表单配置中复制真实 `_widget_...` 值。映射不放入FC环境变量，是为了避免五张表配置超过环境变量总大小限制；环境变量 `JDY_MAPPING_FILE` 只保存文件路径。

## 7. 三个数据库账号

- `READ_DB_*`：只查询商品和分类字典；
- `WRITE_DB_*`：允许查询、新增、修改商品及写入幂等和审计表，不允许 `DELETE`；
- `DELETE_DB_*`：仅永久删除路由使用，允许受控删除商品并写审计。

正式环境三个账号都必须配置，程序不会退回管理员账号或共用旧 `DB_USER`。

## 8. 安全边界

- 查询 Token 至少 32 个字符，并使用恒定时间比较。
- 五张表使用五个不同 Webhook Secret。
- 所有 SQL 业务值参数化；字段名只来自程序内固定白名单。
- 只允许配置的简道云来源跨域访问查询接口。
- 日志不输出数据库密码、API Key、Bearer Token 或 Webhook Secret。
- 永久删除要求申请原因和单选确认值 `确认永久删除`，并保存删除前完整快照。

## 9. 部署前验证

```bash
python -m py_compile app.py
python -m unittest discover -s tests -v
```

本地 mock 和结构契约测试通过并不替代 MySQL 8 集成测试。上线前必须在可删除的隔离测试库运行 `test_app_mysql.py` 和 `test_schema_mysql.py`，再按根目录 `正式部署操作手册.md` 做 FC、RDS、简道云和 200 行端到端验收。
