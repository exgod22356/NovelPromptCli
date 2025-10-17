# 模板编写指南

本指南介绍如何在 NovelPromptCli 中创建与维护提示模板，帮助你快速在项目或全局范围内复用高质量的写作工作流。

## 模板结构

模板文件存放在以下目录之一：

- 项目模板：`project/<project_id>/templates/`
- 全局模板：`~/.novelpromptcli/templates/`

每个模板都是一份 UTF-8 编码的 JSON，示例如下：

```jsonc
{
  "id": "scene_expand",
  "name": "场景扩写",
  "description": "根据简要提纲扩写成完整场景",
  "model": "gpt-4o-mini",
  "parameters": {
    "protagonist": {
      "type": "string",
      "required": true,
      "desc": "主角姓名"
    },
    "plot": {
      "type": "string",
      "required": true,
      "desc": "剧情概述"
    },
    "tone": {
      "type": "string",
      "required": false,
      "default": "温暖"
    }
  },
  "prompt": "请根据以下信息写一个场景 ..."
}
```

### 必填字段

- **`id`**：模板命令名，REPL 中可直接输入该 `id` 运行，或通过 `novel run <id>` 调用。
- **`prompt`**：Jinja2 模板字符串，最终会发送给模型。

### 可选字段

- **`name` / `description`**：用于展示的名称与说明。
- **`model`**：覆盖默认模型。
- **`parameters`**：参数声明，支持以下属性：
  - `type`：`string`、`number`、`boolean` 或 `enum`
  - `required`：是否必填
  - `default`：默认值
  - `desc`：帮助文案
  - `choices`：枚举类型可选值
- **`tags`、`save_as`、`streamable`**：高级设置。

## 使用命令行创建模板

工具提供两种命令：

- `novel create-template`：默认保存到当前项目，若未选择项目则保存到全局。
- `novel create-global-template`：强制保存到全局模板目录。

可选参数如下：

| 参数 | 说明 |
| ---- | ---- |
| `--content/-c "..."` | 直接提供文本片段，可多次指定。 |
| `--file/-f 路径` | 附加一个或多个文件，内容将被完整读取。 |
| `--no-history` | 不使用当前 REPL 聊天记录（默认会包含历史上下文）。 |

### 流程概览

1. **收集上下文**：命令会合并历史会话、`--content` 文本以及文件内容，拼接成一个完整提示。
2. **调用模型**：使用配置的默认模型生成模板草稿，要求返回合法 JSON。
3. **校验循环**：CLI 校验 JSON 结构，若不符合要求可选择重试或退出。
4. **确认命令名**：检查生成的 `id` 是否与现有命令/别名冲突。如有冲突，可手动输入新名称；若留空则会再次请求模型给出不冲突的建议名。
5. **保存文件**：将最终模板写入目标目录，命令行会打印文件路径，方便后续手动微调。

## 手动写作建议

- 保持提示语清晰、结构化，尽量通过参数传递变量信息。
- 善用 Jinja2 过滤器对字符串进行格式化，如 `{{ tone | upper }}`。
- 使用统一的命名前缀组织参数，例如 `world_`、`character_`。
- 配合变量（variables）与别名（aliases）形成完整生产链。
- 项目之间共享模板时，可直接复制 JSON 或使用后续的导入导出工具。

## 常见问题

- **命令名冲突**：提示已存在时，换一个 `id` 或删除旧模板。
- **模型返回非法 JSON**：尝试精简输入、调整说明后重试。
- **参数校验失败**：确保 `type` 与 `choices` 定义完整，枚举选项不得为空。
- **未配置默认模型**：先执行 `novel config set default_model <model>` 或设置环境变量。

## 更多资料

- `README.md` – 项目概览与快速上手。
- `docs/templates_guide.md` – 英文版指南。
- `tests/test_templates.py` – 模板校验相关的测试示例。
