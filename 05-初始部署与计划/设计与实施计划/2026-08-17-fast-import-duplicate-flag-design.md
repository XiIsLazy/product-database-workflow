# 首次商品档案快速导入的重复标记方案

## 已确认方案

约169万行首次导入采用临时快速方案：`promote_product_archive_import` 在插入正式表时将 `is_duplicate_product_no` 固定写入 `0`，删除导入过程中的Product No聚合、既有记录重复标记更新以及插入后的重复标记重算。

## 适用边界

- 仅适用于本次DMS首次大批量导入。
- 保留 `product_archive.is_duplicate_product_no` 字段、索引和约束，不做表结构变更。
- 保留FC日常新增、资料修改和永久删除后的按件号重算逻辑。
- 当前查询匹配、候选品牌、状态校验、批量写入校验和简道云结果映射均不以该字段作业务判断。
- 维护查询内部虽然会读取完整记录，但没有根据该字段决定查询、写入或校验结果。

## 事务保证

存储过程仍在一个事务内锁定批次、检查全部记录为VALID、检查 `(brand, product_no)` 与正式表无冲突、批量插入、核对写入数量并提交。任何SQL异常或数量不一致均整批回滚。

## 验收与后续

- `inserted_count` 必须等于批次VALID数量。
- 正式表增量必须等于 `inserted_count`。
- `(brand, product_no)` 重复检查必须为0行。
- `created_by='dms_initial_import'` 的记录应全部满足 `is_duplicate_product_no=0`。
- 如果未来业务需要直接使用重复标记，应另行安排一次离线重算并在测试库验证后执行；不要在本次大事务尾部恢复全表UPDATE。
