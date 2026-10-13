# 阿里云DMS执行migration003操作手册

更新时间：2026-09-16  
适用范围：已经存在正式`product_catalog.product_archive`的阿里云RDS MySQL 8.0。

本手册只用于执行[`product-api/migration_003_product_lookup_search_keys.sql`](../../product-api/migration_003_product_lookup_search_keys.sql)。不要在既有正式库重新执行完整`schema.sql`。

## 一、执行结果

本次迁移会：

1. 为`product_archive`补齐4个内部检索字段；
2. 创建插入、更新各1个永久触发器；
3. 按`product_id`每1万行提交一次回填；
4. 校验全部检索值；
5. 将检索字段设置为非空；
6. 创建或修复4个检索索引；
7. 返回最终校验结果。

脚本支持失败后整份重新执行，但其中的DDL不能通过普通事务整体回滚。

## 二、执行前

### 1. 创建最新RDS手动备份

1. 进入阿里云RDS控制台；
2. 打开目标正式实例；
3. 点击页面右上角“备份实例”；
4. 创建手动备份；
5. 等待任务状态为“执行成功”、进度为100%；
6. 记录备份完成时间和操作人。

不要在备份仍执行时开始数据库结构变更。

### 2. 固定上线状态

- `production`继续指向旧FC正式版本；
- 不上传、不发布、不切换新版FC；
- 选择低使用量时间；
- 尽量暂停商品新增、资料修改、状态维护和永久删除；
- 确认RDS CPU、IOPS、可用空间和连接数正常。

### 3. 执行账号权限

执行账号至少需要：

```text
SELECT
UPDATE
ALTER
INDEX
TRIGGER
CREATE ROUTINE
EXECUTE
```

不要把`SHOW GRANTS`结果、数据库密码或其他凭据复制到聊天、截图或Git文件中。

## 三、调整DMS执行超时

DMS的默认单条SQL执行超时可能不足以完成170万行规模的回填和索引创建。

进入：

```text
实例管理 → 更多 → 编辑实例 → 高级信息
```

建议临时把SQL执行超时时间设置为：

```text
1800秒
```

迁移完成后可按原设置恢复。如果没有修改权限，由DMS管理员或DBA处理。

## 四、确认目标数据库

1. 登录DMS；
2. 选择“SQL窗口 → SQL窗口”；
3. 选择正式RDS实例；
4. 数据库选择`product_catalog`；
5. 先单独执行：

```sql
SELECT DATABASE() AS current_database,
       VERSION() AS mysql_version;

SELECT COUNT(*) AS product_row_count
FROM product_catalog.product_archive;

SHOW GRANTS;
```

必须确认：

- `current_database`为`product_catalog`；
- MySQL为8.0；
- `product_archive`行数符合正式库规模；
- 当前账号具备迁移权限。

任一项不符合时停止执行。

## 五、整份执行脚本

1. 打开[`product-api/migration_003_product_lookup_search_keys.sql`](../../product-api/migration_003_product_lookup_search_keys.sql)；
2. 复制文件全部内容；
3. 粘贴到新的DMS SQL窗口；
4. 不删除`DELIMITER $$`和`DELIMITER ;`；
5. 不点击格式化；
6. 确认编辑器中没有选中文字，避免只执行局部；
7. 点击“执行”或按`F8`；
8. 如果出现SQL审核或高风险DDL确认，再次核对目标库为`product_catalog`后提交；
9. 如果出现“忽略执行错误”，必须保持关闭；
10. 执行期间不要关闭窗口，同时观察RDS负载。

## 六、成功标准

DMS可能显示多个结果集。必须同时看到：

```text
migration_status = SUCCESS
valid_lookup_index_count = 4
valid_lookup_trigger_count = 2
```

以下五项必须全部为`0`：

```text
invalid_compact_count = 0
compact_mismatch_count = 0
no_hyphen_mismatch_count = 0
reverse_mismatch_count = 0
inner_mismatch_count = 0
```

索引结果必须包含4行：

```text
idx_product_lookup_compact
idx_product_lookup_no_hyphen
idx_product_lookup_reverse
idx_product_lookup_inner
```

触发器结果必须包含2行：

```text
trg_product_archive_lookup_keys_bi | BEFORE | INSERT
trg_product_archive_lookup_keys_bu | BEFORE | UPDATE
```

保存执行结果截图，记录执行时间、操作人、备份时间及正式库行数。只有全部满足后，才能继续部署新版FC。

## 七、中断和报错处理

### 1. DMS超时、断开或不确定是否仍在运行

在另一个SQL窗口执行：

```sql
SELECT IS_USED_LOCK(
    'product_catalog.product_lookup_search_keys_v3'
) AS migration_connection_id;
```

- 返回连接编号：迁移仍在执行，继续等待，不要重复运行；
- 返回`NULL`：当前没有迁移占锁；如果没有看到成功结果，可以整份重新执行脚本。

### 2. 常见错误

- 权限不足：换高权限账号或由DBA补齐权限；
- `Lock wait timeout`：停止操作，换更低使用量时间后整份重跑；
- `DELIMITER`附近语法错误：确认使用DMS SQL窗口批量执行、脚本复制完整且没有只选中局部；
- “仍有N行检索值为空或不一致”：停止上线，保存完整错误和结果，不要手工改数据；
- DMS安全规则拒绝DDL：不要绕过审批，让管理员或DBA审批同一份脚本。

不要手工删除迁移新增的字段、触发器或索引，也不要通过猜测性的`UPDATE`、`DELETE`修复。DDL已经执行的部分不能依靠`ROLLBACK`恢复；如出现不可接受的正式业务影响，应先停止FC及相关写入，再按备份恢复方案处理。

## 八、官方参考

- [DMS SQL窗口介绍](https://help.aliyun.com/zh/dms/overview-3/)
- [DMS批量执行多条SQL](https://help.aliyun.com/zh/dms/open-a-blank-sql-window)
- [使用DELIMITER解决存储过程创建报错](https://help.aliyun.com/zh/dms/handle-stored-procedure-creation-errors-in-dms)
- [RDS MySQL全量及手动备份](https://help.aliyun.com/zh/rds/apsaradb-rds-for-mysql/full-backup)

