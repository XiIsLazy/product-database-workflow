-- 商品档案隔离测试数据
-- 使用前提：已在 DMS 选择隔离测试库，并已执行 schema.sql。
-- 本脚本只使用 TEST- 前缀编号，适用于空的隔离测试库。
-- 不要在企业正式商品库执行。

INSERT INTO `product_archive` (
    `category_l1`, `category_l2`, `brand`, `product_no`,
    `product_no_compact`, `product_no_no_hyphen`, `product_no_reverse`, `product_no_inner`,
    `replace_no`, `product_name_en`, `product_name_zh`,
    `minimum_order_qty`, `unit`, `equipment_model`, `equipment_serial_no`,
    `engine_model`, `sales_order_no`, `engine_serial_no`, `origin`, `remark`,
    `is_duplicate_product_no`, `product_status`, `version`
)
VALUES
    ('零件', '其他', '测试品牌A', 'TEST-MULTI-001', 'TEST-MULTI-001', 'TESTMULTI001', '100-ITLUM-TSET', 'EST-MULTI-00', 'REP-001',
           'Test Multi A', '多品牌测试商品A', 1, '件', NULL, NULL,
           NULL, NULL, NULL, '中国', '用于验证同 Product No 多品牌查询', 1, 'active', 1),
    ('零件', '其他', '测试品牌B', 'TEST-MULTI-001', 'TEST-MULTI-001', 'TESTMULTI001', '100-ITLUM-TSET', 'EST-MULTI-00', 'REP-002',
           'Test Multi B', '多品牌测试商品B', 1, '件', NULL, NULL,
           NULL, NULL, NULL, '中国', '用于验证同 Product No 多品牌查询', 1, 'active', 1),
    ('设备', '发电机组', '测试品牌C', 'TEST-UNIQUE-001', 'TEST-UNIQUE-001', 'TESTUNIQUE001', '100-EUQINU-TSET', 'EST-UNIQUE-00', NULL,
           'Test Unique', '唯一命中测试商品', 2, '件', 'TEST-GEN-01', NULL,
           NULL, NULL, NULL, '中国', '用于验证唯一商品查询和资料修改', 0, 'active', 1),
    ('发动机', '泵用发动机', '测试品牌D', 'TEST-INACTIVE-001', 'TEST-INACTIVE-001', 'TESTINACTIVE001', '100-EVITCANI-TSET', 'EST-INACTIVE-00', NULL,
           'Test Inactive', '停用商品测试', 1, '件', NULL, NULL,
           'TEST-ENGINE-01', NULL, NULL, '中国', '用于验证维护查询可查到停用商品', 0, 'inactive', 1);
