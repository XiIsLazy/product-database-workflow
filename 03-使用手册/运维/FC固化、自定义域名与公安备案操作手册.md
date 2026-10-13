# FC固化、自定义域名与公安备案操作手册

更新日期：2026-08-24

适用地域：阿里云华东1（杭州）

适用函数：`product-archive-api-test`

计划域名：`api.pehoz.com`

## 一、结论和执行顺序

公安机关联网备案不要求在FC固化和域名绑定之前完成。正确顺序是：

```text
确认当前LATEST健康
→ 发布不可变的FC正式版本
→ 创建production别名
→ 将HTTP触发器关联到production
→ 验证原FC地址
→ 添加api.pehoz.com自定义域名
→ 配置公网CNAME和HTTPS证书
→ 将自定义域名路由到production
→ 验证HTTPS、查询和跨域
→ 分批替换简道云回调及销售查询地址
→ 记录正式开通日期
→ 尽快提交pehoz.com公安联网备案，最迟不超过正式开通后30日
```

不要等待30日临近才提交公安备案。域名和服务验收通过后，应立即准备并提交。

## 二、当前已确认状态

| 项目 | 当前状态 |
|---|---|
| ICP备案 | 已于2026-08-21通过管局审核 |
| ICP备案号 | `滇ICP备2026019383号-1` |
| SSL证书 | `api.pehoz.com`证书已签发，有效期至2026-11-16 |
| FC函数 | `product-archive-api-test` |
| FC地域 | 华东1（杭州） |
| FC当前目标 | `LATEST` |
| 已发布FC版本 | 0条 |
| FC别名 | 0条，不存在`production` |
| 正式数据和维护表测试 | 已完成正式导入、10/50/200行、回滚、幂等和删除审计测试 |
| RDS备份 | 已创建手动备份 |
| RDS存储 | 30GB，剩余空间≤20%时自动扩容，上限100GB |

当前没有独立于`LATEST`的FC回退点。第一优先级是固化当前已验收状态。

## 三、全程安全规则

1. 不修改代码、环境变量、数据库、函数规格、VPC和RDS白名单。
2. 不删除`LATEST`、已发布版本、别名、旧触发器或旧DNS记录。
3. 不在截图、文档、聊天或命令历史中保存数据库密码、API Key、Webhook Secret和`READ_API_TOKEN`。
4. 每次只改一个层级：先FC版本，再触发器，再DNS和域名，最后简道云地址。
5. 每一步验收失败立即停止，不带着未解释的问题继续下一步。
6. 变更期间保留原FC公网地址和原简道云配置记录，直到自定义域名完成观察。
7. 公安备案是网站/国际联网备案，不等同于网络安全等级保护备案。

### 请求示例约定（Apifox）

本项目的人工接口验证和后续文档中的请求示例，默认使用Apifox，不再以`curl`作为主要操作方式。阿里云控制台检查、DNS检查和浏览器证书检查仍按对应步骤执行。

1. 在Apifox创建仅自己可见的环境，例如“商品档案-生产验收”。
2. 创建环境变量`base_url`，切换前填写原FC公网地址，绑定完成后改为`https://api.pehoz.com`；地址末尾不要带`/`。
3. 创建私密或本地变量`read_api_token`，值从公司密码管理器临时读取。不要把真实Token保存到共享环境、示例值、文档、截图或导出的Apifox项目中。
4. 需要应用鉴权的请求，在“Auth”中选择“Bearer Token”，填写`{{read_api_token}}`。
5. JSON请求在“Body”中选择“JSON”，由Apifox设置`Content-Type: application/json`。
6. 每次验收保存HTTP状态码、关键响应字段、响应头中的请求ID和FC版本信息；保存记录前遮盖Token和业务敏感数据。

## 四、变更记录表

开始前在公司密码管理器或受控运维记录中填写，不要把密钥填入本文件。

| 项目 | 记录值 |
|---|---|
| 操作日期和开始时间 |  |
| 操作人 |  |
| 原FC公网地址 |  |
| HTTP触发器名称 |  |
| 触发器原关联版本或别名 | `LATEST`（操作时再次确认） |
| 触发器请求方法 |  |
| 触发器认证方式 |  |
| LATEST上次修改时间 | 2026-08-17 16:57:35（操作时再次确认） |
| 发布后的版本号 |  |
| `production`指向版本 |  |
| FC提供的公网CNAME |  |
| DNS记录生效时间 |  |
| 自定义域名创建时间 |  |
| 正式服务开通时间 |  |
| 公安备案最迟提交日 | 正式开通日期+30日 |
| 公安备案提交时间 |  |
| 公安备案号 |  |

## 五、阶段A：固化FC生产回退点

### A1. 在变更前验证LATEST

1. 打开阿里云控制台。
2. 进入“函数计算FC”。
3. 选择“云函数”→“函数列表”。
4. 地域选择“华东1（杭州）”。
5. 打开函数`product-archive-api-test`。
6. 确认页面顶部“版本或别名”为`LATEST`。
7. 进入“配置”，只读核对：
   - 运行环境为自定义运行时Debian 11、Python 3.10；
   - 启动命令为`gunicorn -b 0.0.0.0:9000 app:app`；
   - 监听端口为9000；
   - 超时为10秒；
   - 规格为0.35 vCPU、512MB内存；
   - 单实例并发度为1；
   - VPC、日志和环境变量均处于当前已验收状态。
8. 进入“触发器”，记录当前HTTP触发器名称、请求方法、认证方式、公网地址和关联目标。
9. 使用现有FC公网地址完成以下检查：
   - `/health`返回数据库已连接；
   - 使用一个正式已知件号完成唯一命中查询；
   - 使用一个不存在件号确认返回0条；
   - 查看FC日志没有新增5xx、数据库连接错误或密钥输出。

Apifox健康检查：

1. 将当前环境的`base_url`设为原FC公网地址。
2. 新建HTTP请求，方法选择`GET`，地址填写`{{base_url}}/health`。
3. 在“Auth”中选择“Bearer Token”，填写`{{read_api_token}}`。
4. 发送请求，核对HTTP状态码、数据库连接状态、请求ID和响应头；响应不得暴露数据库地址或凭据。

Apifox唯一件号查询：

1. 新建HTTP请求，方法选择`POST`，地址填写`{{base_url}}/v1/products/lookup`。
2. 使用与健康检查相同的Bearer Token鉴权。
3. 在“Body”→“JSON”中填写：

```json
{
  "product_no": "<正式已知唯一件号>"
}
```

4. 发送后确认只返回预期的唯一启用商品，不包含停用记录或无关商品。
5. 复制该请求，将`product_no`改为一个确认不存在的测试值，验证返回0条。

#### A1放行条件

- [ ] 当前页面明确显示`LATEST`；
- [ ] `/health`成功；
- [ ] 0条和唯一命中查询结果正确；
- [ ] FC日志无新增异常；
- [ ] 已记录原触发器设置和公网地址。

任何一项失败都不要发布版本，先查清现有环境为什么与已验收状态不一致。

### A2. 发布第一个正式版本

1. 在函数详情页选择“版本管理”。
2. 再次确认列表当前为0条。
3. 单击“发布版本”。
4. 版本描述填写：

```text
production baseline <实际执行日期YYYY-MM-DD>; verified product_archive workflow
```

5. 检查弹窗只是在发布当前`LATEST`快照，没有代码或配置编辑项。
6. 单击“确定”发布。
7. 等待列表出现系统自动分配的数字版本号，通常第一个版本为`1`，但必须以控制台实际显示为准。
8. 把版本号和创建时间填入“变更记录表”。

注意：FC版本固化代码和函数配置，但不包含触发器、异步任务配置及弹性策略。因此发布版本不会自动让现有HTTP请求使用该版本。

#### A2放行条件

- [ ] 版本列表不再是0条；
- [ ] 新版本描述和创建时间正确；
- [ ] 已记录实际版本号；
- [ ] 没有删除或修改`LATEST`。

### A3. 创建production别名

1. 进入“别名管理”。
2. 单击“创建别名”。
3. 按下表填写：

| 配置项 | 填写值 |
|---|---|
| 名称 | `production` |
| 描述 | `Production traffic; no canary` |
| 主版本 | A2实际发布的版本号 |
| 启用灰度版本 | 关闭 |

4. 确认没有灰度版本和灰度权重。
5. 单击“确定”。
6. 返回别名列表，确认`production`的主版本正确、灰度版本为空。

#### A3放行条件

- [ ] `production`存在；
- [ ] 主版本指向A2发布的版本；
- [ ] 没有灰度版本；
- [ ] 没有百分比流量配置。

### A4. 将HTTP触发器关联到production

1. 回到函数详情页。
2. 在顶部“版本或别名”下拉列表选择当前触发器所在的`LATEST`。
3. 打开“触发器”。
4. 找到现有HTTP触发器，单击“编辑”。
5. 除“版本或别名”外，不改变其他设置：
   - 版本或别名：改为`production`；
   - 请求方法：保持原值，至少应包含`GET`、`POST`、`OPTIONS`；
   - 认证方式：保持“无需认证”；应用本身继续校验Bearer Token和简道云签名；
   - “禁用公网访问URL”：保持当前状态，不在这一步改变；
   - 不修改触发器名称。
6. 单击“确定”保存。
7. 返回触发器列表，确认关联目标为`production`。
8. 确认原FC公网地址是否保持不变；若控制台显示地址变化，先记录新旧地址，不要修改简道云。

官方限制是每个版本或别名最多有一个HTTP触发器。如果控制台不允许直接把现有触发器从`LATEST`改为`production`，不要删除现有触发器，也不要凭感觉创建重复触发器；停止并确认控制台提示后再决定。

### A5. 验证production

1. 在Apifox中保持A1使用的`base_url`和请求不变，重新执行`/health`、0条和唯一命中查询。
2. 在Apifox“响应头”中检查`x-fc-invocation-function-version`；应显示A2发布的数字版本，而不是`LATEST`。
3. 查看FC日志，确认请求的qualifier或版本信息对应`production`及其主版本。
4. 观察5～10分钟，确认没有5xx、超时和RDS连接异常。

#### A5完成标准

- [ ] 原FC公网地址仍可用，或新地址已明确记录；
- [ ] `/health`和查询结果与切换前一致；
- [ ] 实际执行的是`production`指向的数字版本；
- [ ] FC日志无新增异常。

### A阶段回退

如果关联`production`后出现异常：

1. 立即把HTTP触发器的“版本或别名”改回`LATEST`；
2. 不删除`production`别名和已发布版本；
3. 使用原FC地址重新验证`/health`；
4. 记录异常时间、HTTP状态码和请求ID；
5. 查明原因后再安排新的切换窗口。

## 六、阶段B：绑定api.pehoz.com并启用HTTPS

### B1. 开始添加自定义域名并获取CNAME

1. 在函数计算FC左侧导航选择“云函数”→“域名管理”。
2. 地域选择“华东1（杭州）”。
3. 单击“添加自定义域名”。
4. 自定义域名填写：

```text
api.pehoz.com
```

5. 页面会显示该账号和地域对应的“公网CNAME”。复制并记录控制台实际值。
6. 保持该页面打开，先不要单击最终“创建”。

不要根据文档示例手工拼接账号ID；必须复制控制台为当前账号生成的公网CNAME。

### B2. 在云解析DNS添加CNAME

1. 新开阿里云“云解析DNS”控制台。
2. 进入“公网权威解析”→`pehoz.com`→“解析设置”。
3. 搜索主机记录`api`，确认当前是否已有A、AAAA或CNAME记录。
4. 如果已有任何冲突记录，停止，不删除、不覆盖，先确认其用途。
5. 如果没有冲突，单击“添加记录”，填写：

| 配置项 | 填写值 |
|---|---|
| 记录类型 | `CNAME` |
| 主机记录 | `api` |
| 解析请求来源 | 默认 |
| 记录值 | B1复制的FC公网CNAME |
| TTL | 10分钟或控制台默认值 |

6. 保存记录。
7. 等待DNS生效。可用以下命令只读检查：

```bash
dig +short CNAME api.pehoz.com
```

返回值应与FC控制台给出的公网CNAME一致。不同网络的DNS缓存可能需要更长时间，不要因短时未生效反复修改记录。

### B3. 配置FC域名路由

1. 回到FC“添加自定义域名”页面。
2. 在“路由配置”中添加一条兜底路由：

| 配置项 | 填写值 |
|---|---|
| 路径 | `/*` |
| 函数名称 | `product-archive-api-test` |
| 版本或别名 | `production` |
| 重写策略 | 不启用 |

3. 不额外添加精确路径，当前所有健康检查、查询和Webhook都由同一个Flask应用处理。
4. 再次确认`production`已经存在并指向正确数字版本。

如果页面无法选择函数，先检查地域；如果创建后访问返回`TriggerNotFound`，检查`production`下是否存在HTTP触发器。

### B4. 配置HTTPS证书

1. 开启“HTTPS”。
2. 开启“强制HTTPS”，让HTTP请求重定向到HTTPS。
3. 证书类型选择“阿里云SSL证书”。
4. 在证书列表选择覆盖`api.pehoz.com`、有效期至2026-11-16的已签发证书。
5. TLS协议至少选择TLS 1.2；如控制台支持，可同时开启TLS 1.3。
6. 加密套件先保持兼容性默认值，避免简道云客户端因套件不兼容无法回调。
7. 确认证书域名、有效期和当前日期正确。
8. 单击“创建”完成自定义域名添加。

不要在本地文档、部署包或聊天中复制证书私钥。已有阿里云SSL证书时优先直接从证书列表选择。

### B5. 自定义域名基础验收

先不修改简道云，单独测试新域名。

1. 未带Token请求`/health`，应被应用拒绝，不能返回数据库信息。
2. 带正确Token请求`/health`，应返回数据库已连接。
3. 完成销售查询0条、唯一命中和多品牌三类测试。
4. 完成维护查询一次，确认启用和停用数据边界正确。
5. 检查HTTP访问是否跳转到HTTPS。
6. 检查证书域名为`api.pehoz.com`且浏览器无证书警告。
7. 检查跨域预检`OPTIONS`返回允许的Origin、方法和Header。
8. 检查响应头或FC日志，确认实际执行`production`指向的版本。

Apifox验证方式：

1. 将当前环境的`base_url`改为`https://api.pehoz.com`，重新运行A1保存的健康检查和商品查询请求。
2. 新建未鉴权的`GET {{base_url}}/health`请求，确认应用拒绝访问且不返回数据库信息。
3. 验证HTTPS跳转时，新建`GET http://api.pehoz.com/health`请求，并在该请求设置中临时关闭“自动跟随重定向”；确认返回重定向状态码，且`Location`响应头指向`https://api.pehoz.com/health`。完成后恢复原设置。
4. 验证跨域预检时，新建HTTP请求：
   - 方法：`OPTIONS`；
   - 地址：`{{base_url}}/v1/products/lookup`；
   - 不添加Bearer Token；
   - Header `Origin`：`https://www.jiandaoyun.com`（Origin不带路径和末尾斜杠）；
   - Header `Access-Control-Request-Method`：`POST`；
   - Header `Access-Control-Request-Headers`：`authorization,content-type`。
5. 发送预检请求，在Apifox响应头中确认`Access-Control-Allow-Origin`为`https://www.jiandaoyun.com`，并确认允许的方法和Header与正式销售合同页面一致。
6. 在Apifox响应头中检查FC数字版本和请求ID，并结合FC日志确认请求由`production`处理。

#### B阶段完成标准

- [ ] `api.pehoz.com`的CNAME指向FC公网CNAME；
- [ ] HTTPS证书有效且覆盖`api.pehoz.com`；
- [ ] HTTP自动跳转HTTPS；
- [ ] `/*`路由指向`product-archive-api-test`的`production`别名；
- [ ] 鉴权、健康检查、0/1/多品牌查询和维护查询通过；
- [ ] `OPTIONS`跨域预检通过；
- [ ] 日志无5xx、证书、路由或RDS异常。

### B阶段回退

如果自定义域名验证失败：

1. 不修改简道云现有回调地址；
2. 继续使用原FC公网地址；
3. 保留`production`别名和已发布版本；
4. 根据错误分别检查CNAME、证书、域名路由或HTTP触发器；
5. 不通过删除函数、删除版本或扩大数据库白名单解决域名问题。

## 七、阶段C：将业务地址切换到自定义域名

只有B阶段全部通过后才执行。

### C1. 记录旧地址

在受控运维记录中保存：

- 五张维护表当前Webhook完整URL；
- 销售合同现有前端事件代码和请求URL；
- 当前`CORS_ALLOW_ORIGIN`值；
- 切换前FC错误率、RDS连接数和简道云推送状态。

不要记录或复制五个Webhook Secret。

### C2. 逐张替换五条Webhook

按以下顺序一次只改一张表：

1. 批量新增商品；
2. 批量修改商品资料；
3. 批量维护商品状态；
4. 批量修改低频字段；
5. 商品永久删除。

新地址分别为：

```text
https://api.pehoz.com/v1/webhooks/jdy/products/batch-create
https://api.pehoz.com/v1/webhooks/jdy/products/batch-update
https://api.pehoz.com/v1/webhooks/jdy/products/batch-status
https://api.pehoz.com/v1/webhooks/jdy/products/batch-low-frequency
https://api.pehoz.com/v1/webhooks/jdy/products/batch-delete
```

每张表：

1. 只替换URL，不重新生成Secret，不修改推送JSON结构；
2. 保存后使用受控测试商品完成单条测试；
3. 确认同步状态、成功数量和同步时间正确回写；
4. 查看`product_sync_events`和FC日志，确认同一Deliver ID只处理一次；
5. 通过后再改下一张。

永久删除测试必须使用专门测试商品并保留删除审计，不得使用正式业务商品。

### C3. 切换销售合同查询

1. 复制整个正式应用作为配置备份，并单独导出`4.3销售合同`数据。
2. 在商品明细新增`FC查询零件号`；普通公司由该字段变化自动查询，不设置查询按钮，FC结果回填原`Product No.`及商品资料字段。
3. 两家公司继续使用原`选择商品`；公司仅控制简道云字段显隐，不传给FC，也不在FC做公司过滤。
4. 将查询基地址替换为：

```text
https://api.pehoz.com
```

5. 保持接口路径和Bearer Token来源不变；请求体中的`product_no`改取当前行`FC查询零件号`，并保留迟到响应和提交校验保护。
6. 用正式数据完成：
   - 不存在件号；
   - 唯一启用件号；
   - 多品牌件号及品牌二次查询；
   - 两家公司继续使用原`选择商品`且不会调用FC。
7. 先向小范围用户开放，观察30～60分钟。
8. 观察期内无持续错误后再全量开放。

`CORS_ALLOW_ORIGIN`应填写`https://www.jiandaoyun.com`（不带路径和末尾斜杠），而不是`api.pehoz.com`。只有销售合同页面Origin发生变化时才需要调整。

### C阶段回退

1. 将出现故障的简道云Webhook URL改回原FC公网地址；
2. 将销售合同恢复为备份的原前端事件；
3. 不删除`product_sync_events`和`product_change_logs`；
4. 若问题来自新版本，将`production`主版本改回已知正常版本；
5. 若问题来自域名，保持FC版本不动，单独修复DNS、证书或域名路由。

## 八、阶段D：公安机关联网备案

### D1. 确定正式开通日期

将以下最早发生且可以证明服务已经对外正式使用的日期作为保守起算点：

- `api.pehoz.com`完成HTTPS验收并正式使用；
- 五张简道云Webhook开始使用`api.pehoz.com`；
- 销售合同前端开始使用`api.pehoz.com`。

在“变更记录表”中填写该日期，并计算最迟提交日。不要把ICP备案通过日机械地当作公安备案起算日，但也不要以内部系统为由无限延期。

### D2. 提交前准备

公安机关会审核实际网站内容。当前系统主要提供受鉴权的API，提交前应准备：

- 主办单位证件；
- 网站负责人、安全负责人、应急联络人信息及平台要求的证件材料；
- `pehoz.com`域名证书；
- ICP备案号和备案主体信息；
- 阿里云接入服务商、FC地域及服务器/接入信息；
- 网站名称、用途和服务说明；
- 可供审核人员访问的公开说明页面；
- 网络安全保护和应急联系人信息。

公安机关公开口径通常以一级域名办理，因此计划提交`pehoz.com`，不是单独提交`api.pehoz.com`。由于本项目只有API子域名，提交前先通过备案平台咨询或属地网安部门确认以下两点：

1. 审核人员应访问哪个公开页面；
2. 公安备案标识应展示在`pehoz.com`说明页还是API服务说明页。

如果属地要求公开说明页，不要把API密钥、接口鉴权细节、数据库信息或内部简道云结构展示在页面上。

### D3. 在线申请

1. 打开全国互联网安全管理服务平台：<https://beian.mps.gov.cn/>。
2. 使用单位主体账号登录。
3. 进入“业务办理”→“网站业务”→“新办网站申请”。
4. 核对或新增开办主体信息。
5. 按平台实际字段填写网站基本信息、域名、接入服务商、服务类型和负责人信息。
6. 一级域名填写`pehoz.com`；不要自行把`api.pehoz.com`当作另一独立网站重复提交。
7. 上传平台要求的有效材料。
8. 提交前逐项核对主体名称、域名、ICP号、联系方式和开通日期。
9. 提交后保存受理编号和提交日期，不在Git或公开聊天中保存身份证照片。

### D4. 审核通过后

1. 在平台下载公安备案编号和图标。
2. 按平台提供的HTML代码在公开说明页底部展示公安备案号和图标，并链接到公安备案查询页面。
3. 保留工信部ICP号及其查询链接。
4. 使用公网浏览器确认备案标识可见、链接正确。
5. 在受控运维记录中填写公安备案号和通过日期。

## 九、上线观察清单

域名切换后首小时每10～15分钟检查：

- FC 5xx、超时、冷启动和执行时间；
- `production`别名实际指向版本；
- RDS CPU、连接数、慢SQL和锁等待；
- 简道云推送失败和自动重试；
- `product_sync_events`是否长期停留`processing`；
- 是否出现同一Deliver ID重复业务变更；
- HTTPS证书和CORS错误；
- 销售查询的0/1/多品牌结果。

观察30～60分钟后再决定是否全量开放销售查询。

## 十、以后发布新版本的固定方法

首次完成本手册后，后续不要直接让生产长期使用`LATEST`：

1. 在`LATEST`开发和验证；
2. 发布新的不可变数字版本；
3. 在数字版本下完成测试；
4. 将`production`从旧版本切到新版本；
5. 不启用灰度流量，除非另有经过审核的灰度方案；
6. 验证失败时只需把`production`指回上一个正常版本；
7. 至少保留当前生产版本和上一个正常版本，不删除仍被别名或触发器引用的版本。

## 十一、证书续期

当前证书有效期至2026-11-16。建议至少设置以下提醒：

- 2026-10-16：检查是否支持自动续签及新证书签发状态；
- 2026-11-02：如果尚未续签，进入人工处理；
- 新证书部署后：从公网检查证书序列号、域名和新有效期。

证书续期不会自动保证FC自定义域名已切换到新证书，必须在FC域名管理中确认实际绑定证书。

## 十二、官方参考

- [阿里云函数计算：版本管理](https://help.aliyun.com/zh/functioncompute/fc-3-0/user-guide/manage-versions)
- [阿里云函数计算：别名管理](https://help.aliyun.com/zh/functioncompute/manage-aliases)
- [阿里云函数计算：配置HTTP触发器](https://help.aliyun.com/zh/functioncompute/fc-3-0/user-guide/configure-an-http-trigger-for-a-function-and-invoke-the-function-by-using-http-requests)
- [阿里云函数计算：HTTP触发器概述](https://help.aliyun.com/zh/functioncompute/http-triggers-overview)
- [阿里云函数计算：配置自定义域名](https://help.aliyun.com/zh/functioncompute/configure-custom-domain-names)
- [阿里云云解析DNS：添加网站解析](https://help.aliyun.com/zh/dns/pubz-add-website-parsing)
- [公安部令第33号相关法规原文](https://www.beijing.gov.cn/zhengce/zhengcefagui/qtwj/201902/t20190226_780840.html)
- [全国互联网安全管理服务平台](https://beian.mps.gov.cn/)
- [公安机关关于网站开通后30日内备案的说明](https://ga.sz.gov.cn/ZT/HLWSYSQ/CJWT/content/post_11490792.html)
- [公安机关关于二级域名备案口径的说明](https://ga.sz.gov.cn/ZT/HLWSYSQ/CJWT/content/post_12064899.html)
- [云南省公安厅行政规范性文件](https://gonganting.yn.gov.cn/upload/20240904/2024090415230192.PDF)
