# 仓库提交规范

本仓库的所有提交标题都使用 Conventional Commits，格式为 `<type>(<scope>): <summary>`。省略作用域时写作 `<type>: <summary>`。

- 按变更目的选择类型，例如修复用 `fix`、新增功能用 `feat`、文档用 `docs`、测试用 `test`。
- 作用域使用受影响的模块名，例如 `tts`、`ui` 或 `storage`。
- 摘要沿用仓库现有风格，用简短的英文动词原形开头，说明具体改动，末尾不加句号。

示例：`fix(tts): keep regenerated audio in the original batch directory`
