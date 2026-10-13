# 商品档案正式版 FC API

单个阿里云 FC Web 函数直接连接 RDS MySQL，为简道云提供商品查询和五类批量维护。RDS 的 `product_archive` 是唯一事实来源。

目录说明（2026-09-30）：这里保存开发代码、测试、SQL和配置模板，含后续检索优化。当前销售合同批量查询的交付快照与配置说明集中在[当前版本目录](../02-当前版本/README.md)。下面保留开发接口设计说明，销售合同实际触发方式以当前版本的批量按钮和行内“确认品牌”为准。

## 接口

| 接口 | 用途 | 数据范围 |
|---|---|---|
| `GET /health` | 检查RDS连接 | Bearer Token |
| `POST /v1/products/lookup` | 销售合同查询 | 仅 `active` |
| `POST /v1/products/maintenance-lookup` | 五张维护表查询 | `active`、`inactive` |
| `POST /v1/products/create-check` | 新增前按Product No+品牌查重 | `active`、`inactive` |
| `POST /v1/webhooks/jdy/products/batch-create` | 批量新增 | 1～200行 |
| `POST /v1/webhooks/jdy/products/batch-update` | 批量修改日常资料 | 1～200行 |
| `POST /v1/webhooks/jdy/products/batch-status` | 停用或恢复 | 1～200行 |
| `POST /v1/webhooks/jdy/products/batch-low-frequency` | 维护低频字段 | 1～200行 |
| `POST /v1/webhooks/jdy/products/batch-delete` | 受控永久删除 | 1～200行 |

查询请求：

```json
{"product_no":"000123/A"}
```

销售查询会先删除查询输入和商品档案零件号中的全部空白字符，再用内部
`product_no_compact`字段做精确匹配；因此仅空格不同仍属于精确命中，不进入近似匹配。
大小写和连字符在此阶段保持不变。

如果只匹配一条，`data`直接返回商品；如果匹配多个品牌，返回：

```json
{
  "success": true,
  "found": true,
  "match_count": 2,
  "query_validation": 1,
  "requires_brand": true,
  "candidates": [
    {"brand":"小松","product_name_zh":"商品A","product_status":"active"},
    {"brand":"山推","product_name_zh":"商品B","product_status":"active"}
  ],
  "data": {}
}
```

查询响应中的 `query_validation` 供简道云直接回填提交校验字段：精确命中一条时为
`0`，未找到、尚未选择多品牌或输入错误时为 `1`。不要使用依赖
`match_count` 自动重算的简道云公式字段。

新增查重响应中的 `create_validation` 供“批量新增商品”直接回填：Product No与品牌
组合不存在、允许新增时为 `0`；组合已存在、输入不完整、格式错误或查重失败时为
`1`。新增校验同样应使用普通数字字段，不使用公式字段。

用户选择品牌后再次发送：

```json
{"product_no":"000123/A","brand":"小松"}
```

销售查询在未传品牌且精确结果为0条时才执行受控近似匹配。输入去空格后至少2个字符；
候选仅包含启用商品，按正式零件号去重，品牌不参与过滤或排序，最多返回3项。
匹配优先级为：仅连字符差异、前缀多1位、后缀多1位、前缀多2位、后缀多2位、
前后各多1位，同级按正式零件号升序。不处理大小写差异、任意中间插入或连字符与
前后缀的组合差异。

近似结果不会写入`data`，也不会自动锁定商品。响应增加：

```json
{
  "found": false,
  "match_count": 0,
  "query_validation": 1,
  "approximate_candidate_count": 1,
  "approximate_candidates": [
    {
      "product_no": "4974326X",
      "brand": "康明斯",
      "product_name_zh": "飞轮壳",
      "unit": "件",
      "match_hint": "正式零件号后缀多1位"
    }
  ],
  "approximate_candidates_text": "1. 4974326X｜康明斯｜飞轮壳｜件｜正式零件号后缀多1位",
  "data": {
    "product_id": null,
    "product_no": null,
    "brand": null,
    "product_name_zh": null
  }
}
```

简道云将`approximate_candidates_text`回填到只读多行文本；销售复制正确的正式零件号
到`FC查询零件号`后重新查询。`data`中的销售结果字段均返回空值，用于清除上一轮残留；
正式查询成功前始终保持`query_validation=1`。

销售合同前端约定：普通公司的`product_no`取商品明细新增字段`FC查询零件号`，该字段变化时自动查询，FC结果回填原`Product No.`及现有商品资料字段；不设置查询按钮。两家公司继续使用原`选择商品`。请求不传公司信息，接口不做公司过滤，公司分流仅由简道云字段显隐完成。

维护查询返回完整商品资料以及隐藏使用的 `product_id`、`version`。销售查询不返回价格、库存、媒体引用和审计字段。

## 关键保证

- 业务唯一键为 `(brand, product_no)`；同件号不同品牌允许存在。
- Product No只允许数字 `0-9`、大写字母 `A-Z`、半角连字符 `-`、半角空格、星号 `*`、半角括号 `()` 和半角点号 `.`，长度1～64；保留前导零，不自动改变大小写，首尾空格在校验前去除。
- 五类批次均为1～200行，任何一行失败则整批不变更商品。
- 修改、状态、低频维护和永久删除都校验 `product_id + version + product_no`。
- 新增、修改和永久删除会在同一事务重算同件号全部记录的重复标记。
- `product_sync_events.deliver_id` 是幂等权威。
- 数据库提交成功但简道云回写失败时，重试只回写结果，不重复变更商品。
- 普通写入账号无 `DELETE` 权限；永久删除使用单独账号并保存删除前快照。
- 查询直接使用RDS索引和SQLAlchemy连接池，不依赖额外缓存服务。
- 内部检索字段为`product_no_compact`、`product_no_no_hyphen`、
  `product_no_reverse`和`product_no_inner`；分别支持去空格精确/后缀、纯连字符、
  前缀倒序和前后各多1位查询。

## 数据库

企业空库执行：

```bash
mysql -h <RDS内网地址> -u <管理员> -p < schema.sql
```

已经按旧结构建表的数据库，先创建最新RDS手动备份，再在低使用量窗口整份执行：

```text
migration_003_product_lookup_search_keys.sql
```

该脚本可以整份执行并支持失败后重复续跑：先补齐可空字段和永久维护触发器，再按
`product_id`每1万行独立提交回填；校验全部一致后才设置`NOT NULL`并一次创建四个索引。
正式执行前仍必须创建RDS手动备份并选择低使用量窗口。成功输出必须包含
`migration_status=SUCCESS`、`valid_lookup_index_count=4`、`valid_lookup_trigger_count=2`，最终五项异常统计均为0。

首次DMS导入使用：

```text
import_product_archive.sql
```

如果正式`product_archive`仍是migration003之前的旧结构，可临时在DMS“新建存储过程”中
创建`promote_product_archive_import_pre_migration003.sql`定义的独立转入过程。它不写入
四个尚不存在的检索字段，保留整批校验、同品牌件号冲突检查、事务回滚和写入数量核对；
检测到任一检索字段已出现时会拒绝执行。仅在确认备份和目标库后调用此过程，
不要覆盖正式`promote_product_archive_import`。后续部署新版FC前仍必须完成migration003。

首次大批量转正式表采用临时快速导入方案：`is_duplicate_product_no` 固定写入 `0`，不聚合件号、不更新既有正式记录。该字段不参与当前业务判断；表字段和日常新增、资料修改、永久删除后的按件号重算逻辑继续保留。批次校验、唯一键冲突检查、数量核对、整批提交或回滚仍在同一个事务中完成。

`migration_002_product_archive_production.sql` 只用于保留旧测试 `products` 数据的环境。企业空库不要执行该文件。

## 环境变量

环境变量完整清单见 [`.env.example`](.env.example)，五张表单字段映射模板见 [`jdy_form_mappings.example.json`](jdy_form_mappings.example.json)。正式环境必须分别配置：

- RDS：`READ_DB_*`、`WRITE_DB_*`、`DELETE_DB_*`；
- 查询：`READ_API_TOKEN`、`CORS_ALLOW_ORIGIN`；
- 简道云环境变量：五组 `SECRET`、`ENTRY_ID` 和 `JDY_MAPPING_FILE`；
- 简道云映射文件：复制示例为 `jdy_form_mappings.json`，替换真实字段ID后随代码上传；
- 公共回写：`JDY_API_KEY`、`JDY_APP_ID`。

不要将真实 `.env`、数据库密码、Token、API Key或Webhook Secret加入部署包或Git。

## 本地验证

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m py_compile app.py
python -m unittest discover -s tests -v
```

MySQL 8集成测试只有在显式允许创建和删除随机测试库时运行：

```bash
export MYSQL_TEST_ALLOW_CREATE_DROP=YES
export MYSQL_TEST_HOST=<测试MySQL地址>
export MYSQL_TEST_PORT=3306
export MYSQL_TEST_USER=<有临时建库权限的测试账号>
export MYSQL_TEST_PASSWORD=<密码>
python -m unittest tests.test_schema_mysql -v
```

禁止对未隔离的生产账号运行上述集成测试。

## FC部署基线

- Python 3.10或3.12；
- 512 MB内存起步；
- 函数超时10秒；
- 单实例并发1～5；
- FC和RDS在同地域并通过VPC内网互通；
- HTTP触发器选择“无需认证”，应用在查询路由校验Bearer Token，在Webhook路由校验简道云签名；
- 启动命令：`gunicorn -b 0.0.0.0:9000 app:app`。

完整的阿里云、DMS、FC和简道云初始部署顺序见[正式部署操作手册](../05-初始部署与计划/部署手册/正式部署操作手册.md)。
