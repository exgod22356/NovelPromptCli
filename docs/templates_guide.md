# Prompt Template Authoring Guide

This guide explains how to craft NovelPromptCli templates, share them across projects, and iterate quickly with the built-in tooling.

## Template anatomy

Templates live in either the active project directory `project/<project_id>/templates/` or the global template directory `~/.novelpromptcli/templates/`. Each template is a UTF-8 encoded JSON file with the following structure:

```jsonc
{
  "id": "scene_expand",
  "name": "Scene Expansion",
  "description": "Expand a short summary into a vivid scene.",
  "model": "gpt-4o-mini",
  "parameters": {
    "protagonist": {
      "type": "string",
      "required": true,
      "desc": "Name of the main character"
    },
    "plot": {
      "type": "string",
      "required": true,
      "desc": "Brief outline of the scene"
    },
    "tone": {
      "type": "string",
      "required": false,
      "default": "dramatic"
    }
  },
  "prompt": "Write a scene featuring {{ protagonist }} ..."
}
```

### Required fields

- **`id`** – unique command identifier. Users run `novel run <id>` or reference it directly inside the REPL.
- **`prompt`** – Jinja2 template that transforms provided parameters into the final prompt sent to the model.

### Optional fields

- **`name` / `description`** – human-friendly metadata shown in listings.
- **`model`** – overrides the default model for this template.
- **`parameters`** – dictionary describing inputs. Each entry supports:
  - `type`: `string`, `number`, `boolean`, or `enum`
  - `required`: whether the user must supply a value
  - `default`: automatically injected value when the user omits the parameter
  - `desc`: help text displayed in `novel show-template`
  - `choices`: allowed options for `enum` parameters
- **`tags`, `save_as`, `streamable`** – additional advanced controls.

## Creating templates with the CLI

NovelPromptCli provides two assisted flows:

- `novel create-template` – saves under the active project (or global when no project is selected).
- `novel create-global-template` – forces the template to be saved globally.

Both commands accept the following options:

| Option | Description |
| ------ | ----------- |
| `--content/-c "..."` | Inline text used as inspiration for the generated template. May be passed multiple times. |
| `--file/-f PATH` | Attach one or more source files. Contents are read verbatim. |
| `--no-history` | Skip the current REPL conversation history. By default, previous turns are included. |

### Flow overview

1. **Gather context** – The command concatenates conversation history, inline snippets, and file contents into a single prompt for the model.
2. **Model generation** – NovelPromptCli calls the default model (configured via `novel config set default_model`) and asks it to return a valid template JSON payload.
3. **Validation loop** – The CLI validates the returned JSON against the template schema. If validation fails, you can retry generation or abort.
4. **Command name confirmation** – The generated `id` is checked against built-in commands, aliases, and existing templates. If a collision occurs you can type a new `id`, or leave it blank to ask the model for a fresh, non-conflicting suggestion.
5. **Save** – Once confirmed, the template is written to the chosen target directory and the CLI prints the file path for manual refinements.

## Manual authoring tips

- Keep prompts declarative and lean on template parameters instead of hard-coding specific names or settings.
- Use Jinja2 filters to format variables safely, for example `{{ tone | title }}`.
- Group related parameters using consistent prefixes (`world_`, `character_`, etc.).
- Pair templates with variables and aliases for repeatable workflows.
- When sharing templates between projects, copy the JSON file or use the upcoming export tooling.

## Troubleshooting

- **`Template ... already exists`** – choose another `id` or run `novel remove-template` first.
- **Invalid JSON from generator** – retry generation; consider simplifying the source material or providing clearer instructions in `--content`.
- **Parameter validation errors** – ensure that each parameter specifies a `type` and that enums include a non-empty `choices` list.
- **Model missing** – configure `default_model` or set `NOVELPROMPT_DEFAULT_MODEL` before running `create-template`.

## Further reading

- `README.md` – high-level overview and quickstart commands.
- `docs/templates_guide_zh.md` – Chinese version of this document.
- `tests/test_templates.py` – examples of template validation behaviour.
