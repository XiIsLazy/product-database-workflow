# 本机 MySQL 8.0 测试环境

本目录仅保存可提交 Git/GitHub 的配置、管理脚本和说明，不含数据库文件或密码。保留 MySQL 服务端，测试后仅清理本次创建的随机测试库；不自动升级 8.4，不连接或修改云端 RDS。

## 固定配置

| 项目 | 值 |
|---|---|
| 程序 | Homebrew `mysql@8.0`，Apple Silicon `/opt/homebrew/opt/mysql@8.0` |
| TCP | 仅 `127.0.0.1:3307`，MySQL X 协议关闭 |
| 启动 | 手动，不使用 `brew services start`，不注册开机启动 |
| 数据/日志/套接字 | 当前用户 `Library/Application Support/product-archive-mysql80/`，目录权限700，在仓库之外 |
| 钥匙串项目 | `product-archive-local-mysql-test` |
| 钥匙串账户 | `root`（仅本机socket管理）、`product_test`（仅本机TCP测试） |
| 认证 | 随机64位十六进制密码，MySQL8默认 `caching_sha2_password` |

管理脚本通过标准输入向macOS钥匙串保存密码，再私下回读核对；不通过命令行参数传递密码。不会覆盖同名钥匙串项目或已有数据目录。需要系统授权时按提示操作；读取失败即停止，不假定成功。

## 初始化与手动启停

以下命令从仓库根目录执行：

```bash
# 已安装过不要重复执行安装或init。
HOMEBREW_NO_AUTO_UPDATE=1 brew install --skip-post-install mysql@8.0
product-api/.venv/bin/python -m pip install -r product-api/local-mysql/requirements.txt
product-api/.venv/bin/python product-api/local-mysql/manage.py init

# 后续日常操作
product-api/.venv/bin/python product-api/local-mysql/manage.py status
product-api/.venv/bin/python product-api/local-mysql/manage.py verify
product-api/.venv/bin/python product-api/local-mysql/manage.py stop
product-api/.venv/bin/python product-api/local-mysql/manage.py start
```

`init`首次初始化期间关闭TCP，仅使用权限受控的本机socket；完成账号设密后停止，再以正式本机配置启动。`start/status/stop/test`会核验实际版本、端口和数据目录，目标不符拒绝操作。

Homebrew对macOS27显示预发布系统支持警告；本机可用性以启动及连接检查为准。MySQL8.0已经被Homebrew标记弃用，本次按用户指定用于现有项目测试；不代表建议新建8.0生产环境。未来升级8.4须单独备份、验证，不自动执行。

### 2026-10-26 实际安装记录

- 已安装Homebrew MySQL8.0.46（8.0.46_6、arm64）。仅127.0.0.1:3307监听，33060无监听；Homebrew服务状态为none（无开机服务）。
- 两个随机密码写入钥匙串并读回一致；无匿名或未设密账号，错误密码被1045拒绝。
- 专用测试账号成功创建临时冒烟库，验证InnoDB插入回滚，再删除该库；手动停止和启动均成功。此项是安装验收，不是15项项目集成测试。
- 主程序目录约304MiB，初始专用数据目录约222MiB；不含依赖、下载缓存和未来测试数据。
- 常规Homebrew安装两次遇到依赖规划自锁，无其他安装进程持锁。实际采用`--skip-post-install --ignore-dependencies`先安装主程序，再安装缺少的`libevent libcbor libfido2 protobuf zlib-ng-compat`，最后核对实际启动。
- 前置依赖处理还新增abseil、OpenSSL4和ca-certificates新版本；原OpenSSL3保持不变。OpenSSL4文件完整但缺opt链接，核对文件及安装记录后补建该链接，未替换默认openssl命令。**不建议在其他机器盲目照搬跳过依赖选项**；正常安装成功时无需此绕行。
- 项目虚拟环境新增本机RSA认证依赖cryptography/cffi/pycparser，不修改FC部署依赖或代码包。

`verify`会再建一个准确随机命名的本机冒烟库并删除，检查账号和事务基本可用；不会清理其他测试库。`status`仅查询，不创建数据。

## 运行数据库集成测试

```bash
product-api/.venv/bin/python product-api/local-mysql/manage.py test
```

脚本先核对目标，只将本机127.0.0.1:3307的测试凭据注入子进程内存，覆盖继承的数据库目标配置，不加载`.env`；仅发现并运行`test_*mysql.py`三组测试。不要在终端打印密码或复制生产连接变量。

测试账号只对下列三种前缀的库授予库级权限，无全局管理权限、无授权转授能力，无法操作其他业务库：

- `codex_bulk_`：上传集成测试。
- `codex_product_app_`：原维护事务测试。
- `codex_product_schema_`：结构及DMS导入测试。

这些测试会在本机新建、写入、删除随机测试库。正常结束由测试代码删除；异常退出可能残留，先列出准确库名、核对属于本次测试，再逐个处理。管理脚本没有“清空全部数据库”或递归删除数据目录功能。

**删除测试库不等于清空整个MySQL数据目录。** 系统库、账号、钥匙串密码和MySQL服务端继续保留。停止服务也不删除它们。InnoDB及日志可能保留已分配磁盘空间，不承诺删库后全部空间立即归还系统。

## 验收边界

安装和连接检查通过，只能证明本机环境就绪；数据库集成测试需另有运行结果。即使15项全部通过，也不代表FC部署、简道云附件回写或10万条容量验收完成。

Git仅包含本目录的非敏感配置/脚本/说明及安装计划。原有未提交业务代码不因本次同步自动提交；其他机器不能仅凭这次提交获得完整最新业务实现，也不能读取本机钥匙串。
