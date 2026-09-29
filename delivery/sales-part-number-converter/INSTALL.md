# 安装给销售同事

1. 解压 `sales-part-number-converter.zip`。
2. 将解压后的 `sales-part-number-converter` 文件夹放入本机的 `~/.codex/skills/` 目录。
3. 重新打开 Codex，或新建一个任务。
4. 例如直接输入：`原始零件号 1234567，品质 DCEC，转换新版零件号。`

## 使用边界

- 已内置的品质规则见 `references/quality-to-part-number.md`。
- 找不到品质或规则不唯一时，Skill 会要求核对，不会猜测新版零件号。
- 如需新增品质规则，由商品/采购负责人确认后统一更新该映射文件，并重新发放压缩包。
