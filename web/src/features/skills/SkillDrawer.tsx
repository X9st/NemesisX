import { useEffect, useState, type FormEvent } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { Copy, Save } from 'lucide-react'

import { createSkill, updateSkill } from '@/api/extensions'
import type { SkillOut } from '@/api/types'
import { MonacoEditor } from '@/components/MonacoEditor'
import { Button } from '@/components/ui/Button'
import { Field, Input, Textarea } from '@/components/ui/Field'
import { Notice } from '@/components/ui/Notice'
import { SlideDrawer } from '@/components/ui/SlideDrawer'
import { Switch } from '@/components/ui/Switch'
import { errorMessage } from '@/lib/errors'
import { useLayoutStore } from '@/stores/layoutStore'
import { toast } from '@/stores/toastStore'

export type SkillDrawerMode = 'create' | 'edit' | 'copy' | 'view'

interface SkillDrawerProps {
  open: boolean
  workspaceId: string
  skill: SkillOut | null
  mode?: SkillDrawerMode
  onClose: () => void
  onCopy?: (skill: SkillOut) => void
}

function parseTags(text: string): string[] {
  const seen = new Set<string>()
  const tags: string[] = []
  for (const raw of text.split(/[,，]/)) {
    const tag = raw.trim().replace(/^#/, '')
    if (tag && !seen.has(tag)) {
      seen.add(tag)
      tags.push(tag)
    }
  }
  return tags
}

export function SkillDrawer({
  open,
  workspaceId,
  skill,
  mode,
  onClose,
  onCopy,
}: SkillDrawerProps) {
  const queryClient = useQueryClient()
  const theme = useLayoutStore((state) => state.theme)
  const resolvedMode: SkillDrawerMode = mode ?? (skill ? 'edit' : 'create')
  const editing = resolvedMode === 'edit'
  const copying = resolvedMode === 'copy'
  const viewing = resolvedMode === 'view'
  const [name, setName] = useState('')
  const [description, setDescription] = useState('')
  const [tagsText, setTagsText] = useState('')
  const [content, setContent] = useState('')
  const [isEnabled, setIsEnabled] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [pending, setPending] = useState(false)

  useEffect(() => {
    if (!open) {
      return
    }
    setError(null)
    if ((editing || viewing) && skill) {
      setName(skill.name)
      setDescription(skill.description)
      setTagsText(skill.tags.join(', '))
      setContent(skill.content)
      setIsEnabled(skill.is_enabled)
    } else if (copying && skill) {
      setName(`${skill.name}（副本）`.slice(0, 160))
      setDescription(skill.description)
      setTagsText(skill.tags.join(', '))
      setContent(skill.content)
      setIsEnabled(true)
    } else {
      setName('')
      setDescription('')
      setTagsText('')
      setContent('')
      setIsEnabled(true)
    }
  }, [open, skill, editing, viewing, copying])

  const close = (): void => {
    if (!pending) {
      setError(null)
      onClose()
    }
  }

  const onSubmit = async (event: FormEvent<HTMLFormElement>): Promise<void> => {
    event.preventDefault()
    if (viewing) {
      return
    }
    setError(null)
    if (!name.trim()) {
      setError('请输入技能名称')
      return
    }
    if (!content.trim()) {
      setError('请输入技能正文（Markdown 方法论）')
      return
    }
    const tags = parseTags(tagsText)
    setPending(true)
    try {
      if (editing && skill) {
        await updateSkill(workspaceId, skill.id, {
          name: name.trim(),
          description: description.trim(),
          tags,
          content,
          is_enabled: isEnabled,
        })
        toast.success(`技能「${name.trim()}」已更新`)
      } else {
        await createSkill(workspaceId, {
          name: name.trim(),
          description: description.trim(),
          tags,
          content,
          is_enabled: isEnabled,
        })
        toast.success(
          copying
            ? `已复制为自定义技能「${name.trim()}」`
            : `技能「${name.trim()}」已创建`,
        )
      }
      await queryClient.invalidateQueries({ queryKey: ['skills', workspaceId] })
      onClose()
    } catch (err) {
      setError(errorMessage(err, editing ? '更新技能失败' : '创建技能失败'))
    } finally {
      setPending(false)
    }
  }

  const title = viewing
    ? '技能详情'
    : copying
      ? '复制为自定义技能'
      : editing
        ? '编辑技能'
        : '新建技能'
  const descriptionText = viewing
    ? '内置技能的完整方法论内容；可复制为自定义技能后按团队需要修改。'
    : copying
      ? '基于内置技能创建可编辑的自定义副本，保存后出现在技能库中并可按需修改。'
      : '技能正文将在任务启动时注入规划与执行 Agent 的系统提示词，作为渗透方法论参考。'
  const canCopyFromView = viewing && skill?.source_type === 'builtin' && Boolean(onCopy)

  return (
    <SlideDrawer
      open={open}
      title={title}
      description={descriptionText}
      onClose={close}
      widthClassName="sm:w-[640px] sm:max-w-[52vw] sm:min-w-[480px]"
      footer={
        viewing ? (
          <>
            <Button onClick={close}>关闭</Button>
            {canCopyFromView && skill ? (
              <Button
                variant="primary"
                icon={<Copy className="size-3.5" aria-hidden="true" />}
                onClick={() => onCopy?.(skill)}
              >
                复制为自定义技能
              </Button>
            ) : null}
          </>
        ) : (
          <>
            <Button onClick={close} disabled={pending}>
              取消
            </Button>
            <Button
              variant="primary"
              type="submit"
              form="skill-form"
              loading={pending}
              icon={
                copying ? (
                  <Copy className="size-3.5" aria-hidden="true" />
                ) : (
                  <Save className="size-3.5" aria-hidden="true" />
                )
              }
            >
              {copying ? '创建副本' : editing ? '保存更改' : '创建技能'}
            </Button>
          </>
        )
      }
    >
      <form id="skill-form" onSubmit={onSubmit} className="flex flex-col gap-4" noValidate>
        <Field label="技能名称" htmlFor="skill-name">
          <Input
            id="skill-name"
            value={name}
            onChange={(event) => setName(event.target.value)}
            placeholder="例如：IDOR 越权测试方法论"
            disabled={viewing}
            autoFocus={!viewing}
          />
        </Field>
        <Field label="技能描述" htmlFor="skill-description" hint="简述该技能的适用场景与目标">
          <Textarea
            id="skill-description"
            rows={2}
            value={description}
            onChange={(event) => setDescription(event.target.value)}
            placeholder="例如：针对订单类接口的越权检查步骤与判定依据"
            disabled={viewing}
          />
        </Field>
        <Field label="标签" htmlFor="skill-tags" hint="多个标签用逗号分隔，例如：idor, authorization, api">
          <Input
            id="skill-tags"
            value={tagsText}
            onChange={(event) => setTagsText(event.target.value)}
            placeholder="idor, authorization"
            disabled={viewing}
          />
        </Field>
        <div className="flex items-center justify-between gap-3 rounded-lg border border-line bg-canvas/60 px-3 py-2.5">
          <div className="min-w-0">
            <p className="text-xs font-medium text-ink">启用技能</p>
            <p className="mt-0.5 text-[13px] text-ink-subtle">
              {viewing ? '可在技能列表中直接切换启停状态' : '启用后新建渗透任务默认挂载该技能'}
            </p>
          </div>
          <Switch
            checked={isEnabled}
            onChange={setIsEnabled}
            label={isEnabled ? '停用技能' : '启用技能'}
            disabled={viewing}
          />
        </div>
        <Field
          label="技能正文（Markdown）"
          htmlFor="skill-content"
          hint={
            viewing
              ? '只读预览：内置技能不可直接编辑，可复制为自定义技能后调整'
              : '支持离线 Monaco 编辑器；内容将按结构化片段注入 Agent 上下文'
          }
        >
          <div className="h-[340px] overflow-hidden rounded-md border border-line bg-canvas">
            <MonacoEditor
              height="100%"
              language="markdown"
              theme={theme === 'dark' ? 'vs-dark' : 'light'}
              value={content}
              onChange={(next) => {
                if (!viewing) {
                  setContent(next ?? '')
                }
              }}
              options={{
                readOnly: viewing,
                minimap: { enabled: false },
                fontSize: 14,
                lineNumbers: 'on',
                scrollBeyondLastLine: false,
                wordWrap: 'on',
                automaticLayout: true,
                tabSize: 2,
                padding: { top: 10, bottom: 10 },
              }}
            />
          </div>
        </Field>
        {error ? <Notice tone="danger">{error}</Notice> : null}
      </form>
    </SlideDrawer>
  )
}
