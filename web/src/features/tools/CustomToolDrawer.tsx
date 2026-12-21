import { useEffect, useState, type FormEvent } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { Save } from 'lucide-react'

import { createCustomTool, updateCustomTool } from '@/api/extensions'
import type { CustomToolOut } from '@/api/types'
import { Button } from '@/components/ui/Button'
import { Field, Input, Textarea } from '@/components/ui/Field'
import { Notice } from '@/components/ui/Notice'
import { SlideDrawer } from '@/components/ui/SlideDrawer'
import { Switch } from '@/components/ui/Switch'
import { errorMessage } from '@/lib/errors'
import { toast } from '@/stores/toastStore'

interface CustomToolDrawerProps {
  open: boolean
  workspaceId: string
  tool: CustomToolOut | null
  onClose: () => void
}

const DEFAULT_SCHEMA = JSON.stringify(
  {
    type: 'object',
    properties: {
      target: { type: 'string', description: '目标 URL' },
    },
    required: ['target'],
  },
  null,
  2,
)

function parseSchema(text: string): Record<string, unknown> | null {
  try {
    const parsed: unknown = JSON.parse(text)
    if (typeof parsed !== 'object' || parsed === null || Array.isArray(parsed)) {
      return null
    }
    return parsed as Record<string, unknown>
  } catch {
    return null
  }
}

export function CustomToolDrawer({
  open,
  workspaceId,
  tool,
  onClose,
}: CustomToolDrawerProps) {
  const queryClient = useQueryClient()
  const editing = Boolean(tool)
  const [name, setName] = useState('')
  const [description, setDescription] = useState('')
  const [schemaText, setSchemaText] = useState(DEFAULT_SCHEMA)
  const [commandTemplate, setCommandTemplate] = useState('')
  const [requiresActiveMode, setRequiresActiveMode] = useState(true)
  const [isEnabled, setIsEnabled] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [pending, setPending] = useState(false)

  useEffect(() => {
    if (!open) {
      return
    }
    setError(null)
    if (tool) {
      setName(tool.name)
      setDescription(tool.description)
      setSchemaText(JSON.stringify(tool.parameters_schema ?? {}, null, 2))
      setCommandTemplate(tool.command_template)
      setRequiresActiveMode(tool.requires_active_mode)
      setIsEnabled(tool.is_enabled)
    } else {
      setName('')
      setDescription('')
      setSchemaText(DEFAULT_SCHEMA)
      setCommandTemplate('')
      setRequiresActiveMode(true)
      setIsEnabled(true)
    }
  }, [open, tool])

  const close = (): void => {
    if (!pending) {
      setError(null)
      onClose()
    }
  }

  const onSubmit = async (event: FormEvent<HTMLFormElement>): Promise<void> => {
    event.preventDefault()
    setError(null)
    if (!name.trim()) {
      setError('请输入工具名称')
      return
    }
    if (!/^[A-Za-z][A-Za-z0-9_.-]*$/.test(name.trim())) {
      setError('工具名称需以字母开头，只能包含字母、数字、点、下划线与连字符')
      return
    }
    const schema = parseSchema(schemaText)
    if (schema === null) {
      setError('参数 Schema 必须是合法的 JSON 对象')
      return
    }
    if (!commandTemplate.trim()) {
      setError('请输入命令模板，例如：nuclei -u {{target}}')
      return
    }
    setPending(true)
    try {
      if (tool) {
        await updateCustomTool(workspaceId, tool.id, {
          name: name.trim(),
          description: description.trim(),
          parameters_schema: schema,
          command_template: commandTemplate.trim(),
          requires_active_mode: requiresActiveMode,
          is_enabled: isEnabled,
        })
        toast.success(`自定义工具「${name.trim()}」已更新`)
      } else {
        await createCustomTool(workspaceId, {
          name: name.trim(),
          description: description.trim(),
          parameters_schema: schema,
          command_template: commandTemplate.trim(),
          requires_active_mode: requiresActiveMode,
          is_enabled: isEnabled,
        })
        toast.success(`自定义工具「${name.trim()}」已创建`)
      }
      await queryClient.invalidateQueries({ queryKey: ['custom-tools', workspaceId] })
      onClose()
    } catch (err) {
      setError(errorMessage(err, editing ? '更新自定义工具失败' : '创建自定义工具失败'))
    } finally {
      setPending(false)
    }
  }

  return (
    <SlideDrawer
      open={open}
      title={editing ? '编辑自定义工具' : '新建自定义工具'}
      description="自定义工具在 nemesis-node 隔离沙箱内按 argv 模板执行；所有出站流量仍强制经由 SafetyGateway 网关，且不经过 Shell 解释。"
      onClose={close}
      widthClassName="sm:w-[620px] sm:max-w-[50vw] sm:min-w-[480px]"
      footer={
        <>
          <Button onClick={close} disabled={pending}>
            取消
          </Button>
          <Button
            variant="primary"
            type="submit"
            form="custom-tool-form"
            loading={pending}
            icon={<Save className="size-3.5" aria-hidden="true" />}
          >
            {editing ? '保存更改' : '创建工具'}
          </Button>
        </>
      }
    >
      <form id="custom-tool-form" onSubmit={onSubmit} className="flex flex-col gap-4" noValidate>
        <Field
          label="工具名称"
          htmlFor="custom-tool-name"
          hint="将作为工具名暴露给 Agent，不能与内置工具或 mcp.* 命名空间冲突"
        >
          <Input
            id="custom-tool-name"
            value={name}
            onChange={(event) => setName(event.target.value)}
            placeholder="例如：nuclei_scan"
            className="font-mono"
            autoFocus
          />
        </Field>
        <Field label="描述" htmlFor="custom-tool-description">
          <Textarea
            id="custom-tool-description"
            rows={2}
            value={description}
            onChange={(event) => setDescription(event.target.value)}
            placeholder="说明工具的用途、输入与输出（将展示给 Agent 辅助选择）"
          />
        </Field>
        <Field
          label="参数 Schema（JSON Schema）"
          htmlFor="custom-tool-schema"
          hint="必须为 type=object 的 JSON Schema；required 字段在调用前强制校验"
        >
          <Textarea
            id="custom-tool-schema"
            rows={7}
            value={schemaText}
            onChange={(event) => setSchemaText(event.target.value)}
            spellCheck={false}
            className="text-[13px]"
          />
        </Field>
        <Field
          label="命令模板"
          htmlFor="custom-tool-template"
          hint="以空格分隔的 argv 模板，使用 {{参数名}} 引用 Schema 中的参数；不支持 Shell 元字符与 sh/bash 解释器，示例：nuclei -u {{target}} -severity {{severity}}"
        >
          <Textarea
            id="custom-tool-template"
            rows={3}
            value={commandTemplate}
            onChange={(event) => setCommandTemplate(event.target.value)}
            placeholder="nuclei -u {{target}} -severity {{severity}}"
            spellCheck={false}
            className="text-[13px]"
          />
        </Field>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <div className="flex items-center justify-between gap-3 rounded-lg border border-line bg-canvas/60 px-3 py-2.5">
            <div className="min-w-0">
              <p className="text-xs font-medium text-ink">仅主动验证模式可用</p>
              <p className="mt-0.5 text-[13px] text-ink-subtle">开启后 READ_ONLY 任务自动屏蔽</p>
            </div>
            <Switch
              checked={requiresActiveMode}
              onChange={setRequiresActiveMode}
              label={requiresActiveMode ? '设为只读也可用' : '设为仅主动验证模式可用'}
            />
          </div>
          <div className="flex items-center justify-between gap-3 rounded-lg border border-line bg-canvas/60 px-3 py-2.5">
            <div className="min-w-0">
              <p className="text-xs font-medium text-ink">启用工具</p>
              <p className="mt-0.5 text-[13px] text-ink-subtle">启用后新任务默认挂载</p>
            </div>
            <Switch
              checked={isEnabled}
              onChange={setIsEnabled}
              label={isEnabled ? '停用自定义工具' : '启用自定义工具'}
            />
          </div>
        </div>
        {error ? <Notice tone="danger">{error}</Notice> : null}
      </form>
    </SlideDrawer>
  )
}
