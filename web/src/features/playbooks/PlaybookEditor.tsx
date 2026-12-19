import { useEffect, useState } from 'react'
import { MonacoEditor } from '@/components/MonacoEditor'
import { Save, Trash2 } from 'lucide-react'

import { deletePlaybook, updatePlaybook } from '@/api/playbooks'
import type { PlaybookOut } from '@/api/types'
import { Badge } from '@/components/ui/Badge'
import { Button } from '@/components/ui/Button'
import { ConfirmDialog } from '@/components/ui/ConfirmDialog'
import { IconButton } from '@/components/ui/IconButton'
import { Notice } from '@/components/ui/Notice'
import { ShortId } from '@/components/ui/ShortId'
import { errorMessage } from '@/lib/errors'
import { retestResultLabel } from '@/lib/findingStatus'
import { formatDateTime, shortId } from '@/lib/format'
import { playbookFormatLabel } from '@/lib/labels'
import { useLayoutStore } from '@/stores/layoutStore'
import { toast } from '@/stores/toastStore'

interface PlaybookEditorProps {
  playbook: PlaybookOut
  canEdit: boolean
  onSaved: (updated: PlaybookOut) => void
  onDeleted?: () => void
}

export function PlaybookEditor({ playbook, canEdit, onSaved, onDeleted }: PlaybookEditorProps) {
  const theme = useLayoutStore((state) => state.theme)
  const [value, setValue] = useState(playbook.script_content)
  const [pending, setPending] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [deleteOpen, setDeleteOpen] = useState(false)
  const [deleting, setDeleting] = useState(false)
  const [deleteError, setDeleteError] = useState<string | null>(null)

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
      toast.success(`PoC 验证脚本已保存为 v${updated.version}`)
      setNotice(`已保存为 v${updated.version}，验证状态已重置；重新执行一次复测即可恢复「已验证」标记。`)
    } catch (err) {
      setError(errorMessage(err, '保存验证脚本失败'))
    } finally {
      setPending(false)
    }
  }

  const onDelete = async (): Promise<void> => {
    setDeleting(true)
    setDeleteError(null)
    try {
      await deletePlaybook(playbook.id)
      setDeleteOpen(false)
      toast.success('复测脚本已删除')
      onDeleted?.()
    } catch (err) {
      setDeleteError(errorMessage(err, '删除复测脚本失败'))
    } finally {
      setDeleting(false)
    }
  }

  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="flex flex-wrap items-center gap-2 border-b border-line px-3 py-2">
        <div className="min-w-0">
          <p className="flex items-center gap-1.5 truncate text-xs font-medium text-ink">
            PoC 验证脚本
            <ShortId id={playbook.id} label="脚本 ID" />
          </p>
          <p className="mt-0.5 flex items-center gap-1.5 font-mono text-[12px] text-ink-subtle">
            关联漏洞
            <ShortId id={playbook.finding_id} label="漏洞 ID" />
            <span>· {playbookFormatLabel(playbook.format)}</span>
          </p>
        </div>
        <div className="ml-auto flex flex-wrap items-center gap-1.5">
          <Badge tone="neutral" mono>
            v{playbook.version}
          </Badge>
          <Badge tone={playbook.is_verified ? 'ok' : 'warn'}>
            {playbook.is_verified ? '已验证' : '未验证'}
          </Badge>
          {canEdit ? (
            <IconButton
              icon={Trash2}
              tone="danger"
              label="删除复测脚本"
              title="删除复测脚本"
              disabled={pending || deleting}
              onClick={() => {
                setDeleteError(null)
                setDeleteOpen(true)
              }}
            />
          ) : null}
          <Button
            variant="primary"
            size="sm"
            loading={pending}
            disabled={!canEdit || !dirty}
            title={
              !canEdit
                ? '需要复测脚本编辑权限'
                : !dirty
                  ? '内容尚未修改'
                  : '保存并更新脚本版本'
            }
            icon={<Save className="size-3" aria-hidden="true" />}
            onClick={() => void onSave()}
          >
            保存
          </Button>
        </div>
      </div>

      <div className="min-h-0 flex-1 overflow-hidden">
        <MonacoEditor
          height="100%"
          language="yaml"
          theme={theme === 'dark' ? 'vs-dark' : 'light'}
          value={value}
          onChange={(next) => setValue(next ?? '')}
          options={{
            readOnly: !canEdit,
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
        <dl className="grid grid-cols-2 gap-x-4 gap-y-1 text-[13px] sm:grid-cols-4">
          <div>
            <dt className="text-ink-subtle">脚本格式</dt>
            <dd className="text-ink-muted">{playbookFormatLabel(playbook.format)}</dd>
          </div>
          <div>
            <dt className="text-ink-subtle">上次复测结果</dt>
            <dd className="text-ink-muted">
              {playbook.last_run_status ? retestResultLabel(playbook.last_run_status) : '—'}
            </dd>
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
      <ConfirmDialog
        open={deleteOpen}
        title="删除复测脚本"
        description={
          <>
            确定删除复测脚本「v{playbook.version}（关联漏洞{' '}
            <span className="font-mono">{shortId(playbook.finding_id, 8)}</span>）」吗？删除后脚本
            将不再出现在复测脚本库中，历史复测记录保留。
          </>
        }
        confirmLabel="确认删除"
        loading={deleting}
        error={deleteError}
        onConfirm={() => void onDelete()}
        onClose={() => {
          if (!deleting) {
            setDeleteOpen(false)
            setDeleteError(null)
          }
        }}
      />
    </div>
  )
}
