import { useEffect, useState } from 'react'
import Editor from '@monaco-editor/react'
import { Save } from 'lucide-react'

import { updatePlaybook } from '@/api/playbooks'
import type { PlaybookOut } from '@/api/types'
import { Badge } from '@/components/ui/Badge'
import { Button } from '@/components/ui/Button'
import { Notice } from '@/components/ui/Notice'
import { errorMessage } from '@/lib/errors'
import { formatDateTime, shortId } from '@/lib/format'
import { useLayoutStore } from '@/stores/layoutStore'
import { toast } from '@/stores/toastStore'

interface PlaybookEditorProps {
  playbook: PlaybookOut
  canEdit: boolean
  onSaved: (updated: PlaybookOut) => void
}

export function PlaybookEditor({ playbook, canEdit, onSaved }: PlaybookEditorProps) {
  const theme = useLayoutStore((state) => state.theme)
  const [value, setValue] = useState(playbook.script_content)
  const [pending, setPending] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)

  useEffect(() => {
    setValue(playbook.script_content)
    setError(null)
  }, [playbook.id, playbook.version, playbook.script_content])

  useEffect(() => {
    setNotice(null)
  }, [playbook.id])

  const dirty = value !== playbook.script_content

  const onSave = async (): Promise<void> => {
    setPending(true)
    setError(null)
    setNotice(null)
    try {
      const updated = await updatePlaybook(playbook.id, { script_content: value })
      onSaved(updated)
      toast.success(`剧本已保存为 v${updated.version}`)
      setNotice(`已保存为 v${updated.version}，验证状态已重置，请重新执行复测以恢复验证。`)
    } catch (err) {
      setError(errorMessage(err, '保存剧本失败'))
    } finally {
      setPending(false)
    }
  }

  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="flex flex-wrap items-center gap-2 border-b border-line px-3 py-2">
        <div className="min-w-0">
          <p className="truncate text-xs font-medium text-ink">
            剧本 {shortId(playbook.id, 12)}
          </p>
          <p className="mt-0.5 font-mono text-[10px] text-ink-subtle">
            finding {shortId(playbook.finding_id, 12)} · {playbook.format}
          </p>
        </div>
        <div className="ml-auto flex flex-wrap items-center gap-1.5">
          <Badge tone="neutral" mono>
            v{playbook.version}
          </Badge>
          <Badge tone={playbook.is_verified ? 'ok' : 'warn'}>
            {playbook.is_verified ? '已验证' : '未验证'}
          </Badge>
          <Button
            variant="primary"
            size="sm"
            loading={pending}
            disabled={!canEdit || !dirty}
            title={
              !canEdit
                ? '需要 playbook:execute_retest 权限'
                : !dirty
                  ? '内容未修改'
                  : '保存并递增版本号'
            }
            icon={<Save className="size-3" aria-hidden="true" />}
            onClick={() => void onSave()}
          >
            保存
          </Button>
        </div>
      </div>

      <div className="min-h-0 flex-1 overflow-hidden">
        <Editor
          height="100%"
          language="yaml"
          theme={theme === 'dark' ? 'vs-dark' : 'light'}
          value={value}
          onChange={(next) => setValue(next ?? '')}
          options={{
            readOnly: !canEdit,
            minimap: { enabled: false },
            fontSize: 12,
            lineNumbers: 'on',
            scrollBeyondLastLine: false,
            wordWrap: 'on',
            automaticLayout: true,
            tabSize: 2,
            padding: { top: 10, bottom: 10 },
          }}
        />
      </div>

      <div className="shrink-0 border-t border-line bg-panel px-3 py-2">
        {error ? (
          <div className="mb-2">
            <Notice tone="danger">{error}</Notice>
          </div>
        ) : null}
        {notice ? (
          <div className="mb-2">
            <Notice tone="ok">{notice}</Notice>
          </div>
        ) : null}
        <dl className="grid grid-cols-2 gap-x-4 gap-y-1 text-[11px] sm:grid-cols-4">
          <div>
            <dt className="text-ink-subtle">格式</dt>
            <dd className="font-mono text-ink-muted">{playbook.format}</dd>
          </div>
          <div>
            <dt className="text-ink-subtle">上次运行</dt>
            <dd className="font-mono text-ink-muted">{playbook.last_run_status ?? '—'}</dd>
          </div>
          <div>
            <dt className="text-ink-subtle">创建时间</dt>
            <dd className="font-mono text-ink-muted">{formatDateTime(playbook.created_at)}</dd>
          </div>
          <div>
            <dt className="text-ink-subtle">更新时间</dt>
            <dd className="font-mono text-ink-muted">{formatDateTime(playbook.updated_at)}</dd>
          </div>
        </dl>
      </div>
    </div>
  )
}
