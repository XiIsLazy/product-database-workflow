# 商品档案系统项目接手上下文

> 历史参考：保留当时的方案和状态，不作为当前生产操作依据。当前配置请从[当前版本目录](../../02-当前版本/README.md)进入；日常操作请使用[使用手册](../../03-使用手册/README.md)。

更新时间：2026-08-26  
本地工作区：`/Users/hengxi/Documents/数据库及工作流`  
当前分支：`codex/production-product-archive`

## 一、操作边界

接手后必须遵守：

1. 以当前本地工作区为准。
2. 未经用户明确确认，不得修改代码、数据库、FC、DNS、简道云或Git状态。
3. 不得擅自克隆、下载、拉取、切换分支、合并、覆盖文件或强制推送。
4. 不得读取、输出或提交真实密码、Bearer Token、API Key、Webhook Secret、证书私钥或`.env`。
5. 人工API请求示例默认使用Apifox，不使用curl作为主要操作方式。
6. 修改生产环境必须逐项执行、逐项验收，并保留回退点。
7. `AGENTS.md`、根目录`README.md`、`product-api/README.md`和生产操作手册必须先阅读。
8. 仓库部分状态文档尚未同步生产实际状态，不能只凭文档中的勾选项判断是否完成。

## 二、Git状态

当前本地状态：

```text
分支：codex/production-product-archive
相对本地记录的 origin/codex/production-product-archive：ahead 2
```

本地最近提交：

```text
499163f docs: add FC elasticity and police filing guides
6ac5164 docs: add FC domain and police filing runbook
75ccfdb feat: finalize product archive production workflow
```

注意：没有执行`fetch`或`pull`，因此“ahead 2”只是根据本地已有远端跟踪引用得出的结果，不代表已联网确认GitHub最新状态。

创建本文档前已存在一项未提交修改：

```text
FC固化、自定义域名与公安备案操作手册.md
```

修改内容主要是：

- 将接口验证示例统一改为Apifox；
- 增加Apifox环境变量、Bearer Token和响应头检查说明；
- 增加HTTPS 301跳转和CORS OPTIONS预检步骤；
- 明确`CORS_ALLOW_ORIGIN=https://www.jiandaoyun.com`。

不要丢弃或覆盖该修改。本文档自身也是新增的未跟踪文件，除非用户另行确认，否则不要提交Git。

## 三、系统目标与架构

系统用于维护可审计的企业商品主数据：

```text
简道云销售合同前端事件 ──HTTPS──┐
                                  ├─> 阿里云FC Web函数 ──VPC内网──> 企业RDS MySQL
简道云五张维护表Webhook ─HTTPS──┘
```

核心组件：

- 企业RDS MySQL 8.0是唯一事实来源；
- 阿里云FC提供查询和维护API；
- 简道云承担销售查询界面和五张维护申请表；
- 不使用单独缓存服务；
- MySQL同时保存商品、幂等事件及变更审计。

正式表：

```text
product_catalog.product_archive
```

关键数据模型：

- 内部主键：`product_id`
- 业务唯一键：`(brand, product_no)`
- 相同Product No、不同品牌允许同时存在
- Product No是文本，必须保留前导零
- 销售查询只返回`active`
- 维护查询可以返回`active`和`inactive`

其他关键表：

```text
product_category_dictionary
product_sync_events
product_change_logs
stg_product_archive_import
```

## 四、正式API

```text
GET  /health
POST /v1/products/lookup
POST /v1/products/maintenance-lookup
POST /v1/products/create-check

POST /v1/webhooks/jdy/products/batch-create
POST /v1/webhooks/jdy/products/batch-update
POST /v1/webhooks/jdy/products/batch-status
POST /v1/webhooks/jdy/products/batch-low-frequency
POST /v1/webhooks/jdy/products/batch-delete
```

生产自定义域名：

```text
https://api.pehoz.com
```

正式Webhook目标地址：

```text
https://api.pehoz.com/v1/webhooks/jdy/products/batch-create
https://api.pehoz.com/v1/webhooks/jdy/products/batch-update
https://api.pehoz.com/v1/webhooks/jdy/products/batch-status
https://api.pehoz.com/v1/webhooks/jdy/products/batch-low-frequency
https://api.pehoz.com/v1/webhooks/jdy/products/batch-delete
```

## 五、业务和安全不变量

1. 每张简道云申请最多200行。
2. 批次操作必须整批成功或整批回滚。
3. Webhook使用签名、时间戳和`X-JDY-DeliverId`。
4. 相同Deliver ID不得重复修改商品。
5. 日常资料、状态、低频字段及永久删除必须校验版本。
6. 日常停用是软删除，只修改状态。
7. 永久删除使用独立数据库账号，并保存删除前快照。
8. 普通写入账号没有`DELETE`权限。
9. SQL必须参数化。
10. 业务错误回写失败结果并返回2xx；数据库或网络故障返回5xx/503供重试。
11. 日志不得记录数据库密码、Token、Webhook Secret或简道云API Key。
12. 查询HTTP触发器使用“无需认证”，但应用层校验Bearer Token；Webhook在应用层校验简道云签名。

## 六、生产基础设施实际状态

### RDS

已完成：

- 企业RDS已创建并连接；
- 正式结构已建立；
- 正式数据已导入；
- 数量、索引、查询及抽样验收已完成；
- 三类最小权限账号已配置；
- 手动备份已创建；
- 五张简道云维护表已完成基础和批量测试；
- RDS已缩容至30 GB；
- 已开启存储自动扩容：
  - 可用空间不高于20%时触发；
  - 扩容上限100 GB。

### 简道云

已完成：

- 五张正式维护表已创建；
- 正式字段映射已配置；
- 正式数据和基础联调已完成；
- 10行、50行、200行批次测试已完成；
- 整批回滚、幂等和删除审计测试已完成；
- 五条Webhook原配置已开放并可用。

尚未完成：

- 阶段C的五条Webhook自定义域名切换；
- 销售合同查询正式切换及小范围观察。

## 七、FC生产状态

地域：

```text
华东1（杭州）
```

函数：

```text
product-archive-api-test
```

版本和别名：

- 数字版本1：保留为可用回退点；
- 数字版本2：当前正式生产基线，已开启SLS日志；
- `production`别名：100%指向版本2；
- 未开启灰度流量；
- HTTP触发器`defaultTrigger`指向`production`；
- 不得让生产长期使用`LATEST`。

日志验证已完成：

- 请求可通过`X-Fc-Request-Id`定位；
- FC日志显示`production`；
- 实际执行版本为2；
- Start/End日志正常；
- 未发现生产5xx或RDS连接异常。

### 工作日弹性策略

已配置在`production`别名：

```text
时区：Asia/Shanghai
星期：周一至周五
08:55 → 最小实例数 1
18:00 → 最小实例数 0
策略有效期：长期
```

两个时间点位于同一条动态策略中。

业务规模约为：

- 20名销售日常查询；
- 1名采购偶尔查询。

该流量很低，未来可根据实际冷启动体验和CU消耗决定是否改为全程最小实例数0。目前先保留工作日预热策略观察。

## 八、阶段A：FC固化

状态：全部完成。

已完成事项：

- 发布数字版本；
- 创建`production`别名；
- 保留版本1回退点；
- 版本2启用SLS日志；
- `production`切换到版本2；
- 健康检查和商品查询通过；
- 请求ID、日志、版本及RDS访问正常。

## 九、阶段B：自定义域名和HTTPS

状态：全部通过。

### ICP与证书

- ICP管局审核已通过；
- 备案号：`滇ICP备2026019383号-1`；
- 域名：`api.pehoz.com`；
- SSL证书有效期至：2026-11-16；
- 已在个人日历创建证书到期事件，并设置提前5天提醒。

### DNS和FC域名

CNAME：

```text
api.pehoz.com
→ 1518700349663540.cn-hangzhou.fc.aliyuncs.com
```

DNS中的`_dnsauth.api` TXT是证书DNS验证记录，不与`api` CNAME冲突，应保留。

FC自定义域名设置：

- 域名认证：无需认证；
- Web应用防火墙：暂不启用；
- CDN：不启用；
- 路由：`/*`指向`product-archive-api-test`的`production`；
- HTTPS：已启用；
- HTTP强制跳转HTTPS：已启用；
- DNS IP健康检查：不启用。

### 阶段B验收结果

以下项目均已通过：

- CNAME解析正确；
- HTTPS证书有效且覆盖`api.pehoz.com`；
- HTTP请求返回301；
- `Location`指向`https://api.pehoz.com/...`；
- 带Token的健康检查通过；
- 未带Token的健康检查被应用拒绝；
- 不存在件号查询正确；
- 唯一商品查询正确；
- 多品牌候选及品牌二次查询正确；
- 维护查询的数据范围正确；
- FC日志确认请求由`production`版本2处理；
- 未发现路由、证书、RDS或5xx异常。

CORS预检验证：

```text
OPTIONS https://api.pehoz.com/v1/products/lookup
Origin: https://www.jiandaoyun.com
Access-Control-Request-Method: POST
Access-Control-Request-Headers: authorization,content-type
```

实际响应：

```text
204 No Content
Access-Control-Allow-Origin: https://www.jiandaoyun.com
Access-Control-Allow-Methods: POST, OPTIONS
Access-Control-Allow-Headers: Content-Type, Authorization
Access-Control-Allow-Credentials: true
Access-Control-Max-Age: 3600
```

204和空响应体是代码设计的正确行为。Apifox如果提示“接口定义预期200 JSON”，是Apifox契约定义错误，不是服务端错误，不应为此修改生产代码。

## 十、当前下一阶段：阶段C

阶段C尚未执行，目标是将简道云业务流量切换到：

```text
https://api.pehoz.com
```

执行前必须先记录：

- 五张维护表当前Webhook完整旧地址；
- 销售合同现有前端事件代码及旧地址；
- 当前`CORS_ALLOW_ORIGIN`；
- 切换前FC错误率、RDS连接数及简道云推送状态。

不要记录或复制五个Webhook Secret。

### 五条Webhook切换顺序

一次只切换一张：

1. 批量新增商品；
2. 批量修改商品资料；
3. 批量维护商品状态；
4. 批量修改低频字段；
5. 商品永久删除。

每张表只替换URL：

- 不重新生成Secret；
- 不修改推送JSON；
- 使用受控测试商品完成单条测试；
- 核对结果字段回写；
- 核对`product_sync_events`；
- 核对相同Deliver ID只处理一次；
- 当前一张完全通过后才处理下一张。

永久删除必须使用专门测试商品，不得使用正式业务商品。

### 销售合同切换

五条Webhook通过后：

1. 复制整个正式应用作为配置备份，并单独导出`4.3销售合同`数据；
2. 在商品明细新增`FC查询零件号`；普通公司修改该字段时自动查询，无查询按钮，结果回填原`Product No.`和现有商品资料字段；
3. 两家公司继续使用原`选择商品`；公司仅控制字段显隐，不传给FC，FC不做公司过滤；
4. 将查询基地址改为`https://api.pehoz.com`，请求体的`product_no`取当前行`FC查询零件号`；
5. 保持接口路径、Token来源、迟到响应保护和提交校验；
6. 验证不存在件号、唯一件号、多品牌、品牌二次查询；
7. 验证两家公司继续使用原`选择商品`且不会调用FC；
8. 先小范围开放；
9. 观察30～60分钟后再全量开放。

当前CORS值应为：

```text
https://www.jiandaoyun.com
```

不要填写`api.pehoz.com`。

### 阶段C回退

如果发生故障：

- 将受影响的Webhook URL改回原FC公网地址；
- 将销售合同恢复为备份的旧前端事件；
- 不删除幂等或审计记录；
- 新版本故障时将`production`指回版本1；
- 域名故障时保持FC版本不变，只修复DNS、证书或域名路由。

## 十一、公安联网备案

状态：尚未提交。

已确认结论：

- ICP备案与公安联网备案是两个不同手续；
- 服务正式开通后，应按30日内提交公安备案的保守口径执行；
- 公安网站备案通常按一级域名办理；
- 计划备案域名应为`pehoz.com`，不是单独备案`api.pehoz.com`；
- 没有找到API-only服务当然豁免公安备案的依据。

当前主要阻塞：

```text
https://pehoz.com/
```

尚未确认具备可供审核人员访问的公开说明页面及根域名证书。

推荐目标：

```text
https://pehoz.com/           极简公开服务说明页
https://api.pehoz.com/...    鉴权API和简道云Webhook
```

公开页应展示：

- 服务用途；
- ICP主体准确名称；
- 长期有效的公开联系方式；
- ICP备案号及工信部查询链接；
- 公安备案通过后追加公安备案编号和图标。

公开页不得展示：

- 数据库地址和网络拓扑；
- Token、Secret、API Key或证书私钥；
- 简道云Entry ID、字段ID；
- 业务数据或写入接口示例。

创建根域名页面、申请证书、绑定DNS/FC或提交公安备案，都需要用户另行明确确认。

## 十二、测试状态

最近一次完整本地测试结果：

```text
共发现62个测试
53个实际通过
9个因未配置外部隔离MySQL 8环境而跳过
总体结果：OK
```

跳过项是会创建和删除随机测试数据库的MySQL集成测试，不得对生产数据库账号运行。

代码修改后至少执行：

```text
python -m py_compile app.py
python -m unittest discover -s tests -v
```

优先使用：

```text
product-api/.venv/bin/python
```

## 十三、文档状态提醒

以下文件仍含有落后于实际生产状态的描述：

```text
README.md
上线剩余待办.md
公安备案前置条件与待办.md
```

例如：

- `README.md`仍写着“尚未连接或改动企业资源”；
- `上线剩余待办.md`仍把FC固化、ICP和自定义域名列为未完成；
- 公安备案文档未反映阶段B已完成。

接手AI必须以本文档和用户最近确认的实际操作结果为准，不能机械执行旧待办。更新这些文档前仍需用户确认。

## 十四、其他环境注意事项

用户本机代理脚本曾误把`api.pehoz.com`判断为境外目标，已经修复：

- `pehoz.com`和阿里云FC域名走直连；
- `dig`、`nslookup`、`host`不触发HTTP代理；
- MiniMax API Key已从`.zshrc`明文迁移到macOS Keychain。

但MiniMax Key的轮换目前明确暂缓，因为多个Agent可能依赖该Key。未经用户确认：

- 不得撤销或轮换该Key；
- 不得批量修改Agent配置；
- 如未来处理，先盘点所有使用者和自动化任务。

## 十五、接手后最合理的下一步

等待用户确认后，按以下顺序推进：

1. 更新项目状态文档，使其与阶段A、B已完成的实际状态一致；
2. 执行阶段C1，受控记录旧地址和切换前指标；
3. 逐张切换并验证五条简道云Webhook；
4. 切换销售合同查询；
5. 小范围观察30～60分钟；
6. 全量开放；
7. 确定正式开通日期；
8. 准备`pehoz.com`公开说明页及根域名证书；
9. 在正式开通后30日内提交公安联网备案。

任何生产变更都应在用户逐步确认后执行。
