# NovelPromptCli

AI 驱动的小说写作命令行助手，支持一次性命令与交互式会话，基于 OpenAI 兼容接口生成、扩展或润色文本片段。

## 功能亮点

- **两种使用模式**：一次性命令 (`novel run ...`) 与交互式 REPL (`novel interactive`)，交互模式内置命令和参数补全，并自动保留会话上下文。
- **模板驱动**：模板存放于当前目录的 `./.novelpromptcli/templates/`，支持参数声明、默认值、枚举与布尔类型，自动校验必填参数。
- **流式输出与多轮上下文**：支持 OpenAI Chat Completions/Completions 接口的流式输出，可在 REPL 中实时查看生成进度。
- **结构化日志**：按天写入 `~/.novelpromptcli/logs/YYYY-MM-DD.log`，记录命令、模板、参数、用户输入、模型输出与 API 原始响应，并在默认 30 天后自动清理，可通过 `novel logs` 查询。
- **快捷保存**：使用 `novel save` 将最近一次生成的文本保存为 Markdown 或纯文本，自动生成安全的文件名。
- **配置管理**：`novel config show/set` 管理全局配置（API 端点、默认模型、输出目录等），API Key 支持环境变量覆盖，展示时自动掩码。

## 安装

```bash
# 克隆项目后在根目录执行
pip install -e .
```

> 需要 Python 3.10+。依赖项包括 `typer`, `prompt_toolkit`, `rich`, `httpx`, `pydantic`, `jinja2`, `anyio`, `python-dotenv` 等，`pip install -e .` 会自动安装。

## 快速开始

1. **准备 API Key**（推荐使用环境变量）

   - PowerShell：
     ```powershell
     setx NOVELPROMPT_API_KEY "sk-your-key"
     ```
   - Bash：
     ```bash
     export NOVELPROMPT_API_KEY=sk-your-key
     ```

   如需写入配置文件，可运行 `novel config set api_key sk-your-key`（注意安全风险）。
2. **检查配置**

   ```powershell
   novel config show
   ```

   默认模板目录为当前目录下的 `./.novelpromptcli/templates/`，日志位于 `~/.novelpromptcli/logs/`。
3. **查看模板**

   ```powershell
   novel list-templates
   novel show-template scene_expand
   ```
4. **执行生成**

   ```powershell
   novel run scene_expand --protagonist "李明" --plot "图书馆的争执" --tone "紧张"
   ```

   若模板声明了必填参数而未提供，在交互式模式中会提示补全；一次性命令会直接报错。
5. **进入交互式模式**

   ```powershell
   novel interactive
   ```

  - 提示符为 `novel>`，支持自动补全命令、模板 ID 与参数名。
  - 默认保留多轮上下文，可使用 `clear` 重置。
  - 可以直接输入模板 ID 调用，如 `scene_expand --protagonist "李明" --plot "图书馆的争执"`，等同于 `run scene_expand ...`。
  - 使用 `run`, `list-templates`, `show-template`, `config set` 等与命令行一致。
  - 如果想直接与模型对话，请在输入前加上 `/`，如 `/帮我继续写一段`。其他未识别的输入将不再触发对话，而是提示未知命令。
  - 输入 `exit` 或 `quit` 退出。
6. **保存与查看日志**

   ```powershell
   novel save --format md           # 保存最近一次生成
   novel logs --recent 10           # 查看最近 10 条日志
   novel logs --date 2025-10-17     # 查看指定日期日志
   ```

## 变量管理

支持项目和全局变量，自动注入到模板参数：

- 设置项目变量：
  ```powershell
  novel set-variable background "校园"
  novel unset-variable background
  novel show-variables
  ```
- 设置全局变量：
  ```powershell
  novel set-global-variable background "幻想世界"
  novel unset-global-variable background
  novel show-global-variables
  ```
- 冲突处理：项目变量优先于全局变量，若同名变量存在，命令行会警告并在日志中标记。
- 模板参数与变量同名时自动注入，可通过命令行参数覆盖。

## 别名命令

支持项目和全局别名，简化常用命令：

- 创建项目别名：
  ```powershell
  novel alias quick-scene run scene_expand --tone calm
  novel list-aliases
  novel remove-alias quick-scene
  ```
- 创建全局别名：
  ```powershell
  novel global-alias polish run text_polishing --reference_text "范文"
  novel list-global-aliases
  novel remove-global-alias polish
  ```
- 别名支持参数补全，优先使用项目别名，命名冲突时会提示并拒绝创建。

## 模板说明

- 存放路径：`./.novelpromptcli/templates/<template_id>.json`
- 必填字段：`id`, `prompt`
- 可选字段：`name`, `description`, `model`, `parameters`, `tags`, `save_as`, `streamable`
- 详细教程：参见 [Template Authoring Guide](docs/templates_guide.md) 与 [模板编写指南（中文）](docs/templates_guide_zh.md)
- 参数声明示例：
  ```json
  {
    "id": "scene_expand",
    "model": "gpt-4o-mini",
    "parameters": {
      "protagonist": {"type": "string", "required": true, "desc": "主角名字"},
      "plot": {"type": "string", "required": true, "desc": "情节简述"},
      "tone": {"type": "string", "required": false, "default": "抒情"}
    },
    "prompt": "请根据以下设定写一段小说场景：主角：{{ protagonist }}；情节：{{ plot }}；基调：{{ tone }}。"
  }
  ```
- 新增模板：`novel add-template path/to/file.json`
- 编辑模板：`novel edit-template scene_expand`
- 删除模板：`novel remove-template scene_expand`

## 配置项

配置文件默认位于 `~/.novelpromptcli/config.json`，支持的键包括：

| 键名              | 说明                                                       |
| ----------------- | ---------------------------------------------------------- |
| `api_key`       | （可选）API 密钥；建议使用环境变量 `NOVELPROMPT_API_KEY` |
| `api_base`      | API Endpoint，默认 `https://api.openai.com/v1`           |
| `default_model` | 默认模型名，可被模板或命令行覆盖                           |
| `timeout`       | 请求超时时间（秒），默认 60                                |
| `templates_dir` | 自定义模板目录                                             |
| `logs_dir`      | 日志目录，默认 `~/.novelpromptcli/logs/`                 |
| `outputs_dir`   | `save` 命令输出目录，默认 `./novel_outputs/`           |
| `save_full_log` | 是否在日志中保存完整生成文本（为兼容保留，现已默认写入） |
| `log_level`     | 控制台日志级别，默认 `INFO`                              |
| `stream`        | 是否默认启用流式输出                                       |
| `log_retention_days` | 日志保留天数，默认 `30`，到期自动删除旧日志            |

示例命令：

```powershell
novel config set default_model gpt-4o-mini
novel config set logs_dir D:\Logs\NovelPrompt
```

### 配置文件示例

默认配置文件位于 `~/.novelpromptcli/config.json`。若文件不存在，可在任意目录运行以下步骤：

1. 创建目录：`mkdir ~/.novelpromptcli`
2. 写入示例配置（根据需要修改）：

```json
{
  "api_key": "",
  "api_base": "https://dashscope.aliyuncs.com/compatible-mode/v1",
  "default_model": "deepseek-v3.1",
  "timeout": 60,
  "templates_dir": "./.novelpromptcli/templates",
  "logs_dir": "~/.novelpromptcli/logs",
  "outputs_dir": "./novel_outputs",
  "save_full_log": false,
  "log_level": "INFO",
  "stream": true
}

```

> `api_key` 建议继续通过环境变量提供以保证安全，配置文件中的字段可以留空。

## 安全建议

- **优先使用环境变量** 存储 API Key（PowerShell 使用 `setx`，Bash 使用 `export`）。
- 避免将包含 API Key、日志或配置的目录提交到公共仓库。
- `config show` 会自动掩码 API Key。
- 使用 `--no-log` 可以跳过单次命令的日志写入，`--quiet` 可抑制状态提示。

## 日志结构

日志文件为 JSON Lines，每行字段包括：

- `timestamp`: ISO8601 时间戳
- `session_id`: 会话 ID（REPL 复用）
- `command`: 执行的命令（如 `run`）
- `template_id`, `model`, `parameters`
- `user_input`: 发送给模型的原始文本或模板渲染内容
- `output_preview`: 文本摘要
- `output_full`: 完整文本内容（默认始终记录，为兼容保留 `save_full_log` 开关）
- `command_args`: 实际执行的命令参数（列表形式）
- `api_request`: 调用大模型时发送的 JSON 负载
- `api_response`: 非流式调用返回的完整 JSON
- `api_stream`: 流式调用的每个分片原始 JSON（如适用）
- `error`: 错误信息（如有）

> 日志文件会按照 `log_retention_days` (默认 30 天) 自动清理过期文件。

## 开发与测试

```bash
pip install -e .[dev]
pytest
```

### 单元测试范围

- 模板解析与参数校验
- Prompt 渲染的占位符替换与安全过滤
- 日志写入与读取
- 文件名生成与保存策略
- 配置加载与环境变量覆盖

## 常见问题

- **Missing API key**：确保设置环境变量或在配置中写入 `api_key`。
- **参数缺失**：在 REPL 中会提示补全；一次性命令需要显式提供，例如 `--protagonist "李明"`。
- **日志过多**：可定期清理 `~/.novelpromptcli/logs/`，或在命令中使用 `--no-log`。
- **Shell 补全**：交互式 REPL 已内置补全，`novel completion install-shell` 仅提示无需额外安装。
- **ModuleNotFoundError: prompt_toolkit**：如果首次运行 `novel interactive` 出现缺少 `prompt_toolkit`，在虚拟环境内执行 `pip install prompt_toolkit`（或重新执行 `pip install -e .`），随后再次运行。
- **命令找不到**：确认已激活虚拟环境（PowerShell：`D:\Project\NovelPromptCli\.venv\Scripts\activate`），或使用绝对路径 `D:\Project\NovelPromptCli\.venv\Scripts\novel.exe` 调用。

准备好之后，执行 `novel interactive` 与模型一起开始创作吧！
