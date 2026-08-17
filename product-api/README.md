# 商品档案正式版 FC API

单个阿里云 FC Web 函数直接连接 RDS MySQL，为简道云提供商品查询和五类批量维护。RDS 的 `product_archive` 是唯一事实来源。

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

维护查询返回完整商品资料以及隐藏使用的 `product_id`、`version`。销售查询不返回价格、库存、媒体引用和审计字段。

## 关键保证

- 业务唯一键为 `(brand, product_no)`；同件号不同品牌允许存在。
- Product No只允许数字 `0-9`、大写字母 `A-Z`、半角连字符 `-`、半角空格和星号 `*`，长度1～64；保留前导零，不自动改变大小写，首尾空格在校验前去除。
- 五类批次均为1～200行，任何一行失败则整批不变更商品。
- 修改、状态、低频维护和永久删除都校验 `product_id + version + product_no`。
- 新增、修改和永久删除会在同一事务重算同件号全部记录的重复标记。
- `product_sync_events.deliver_id` 是幂等权威。
- 数据库提交成功但简道云回写失败时，重试只回写结果，不重复变更商品。
- 普通写入账号无 `DELETE` 权限；永久删除使用单独账号并保存删除前快照。
- 查询直接使用RDS索引和SQLAlchemy连接池，不依赖额外缓存服务。

## 数据库

企业空库执行：

```bash
mysql -h <RDS内网地址> -u <管理员> -p < schema.sql
```

首次DMS导入使用：

```text
import_product_archive.sql
```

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

完整的阿里云、DMS、FC和简道云操作顺序见根目录 `正式部署操作手册.md`。
