import { useEffect, useState, type FormEvent } from 'react'
import { Plus, Save } from 'lucide-react'

import { createAsset, updateAsset } from '@/api/assets'
import type { AssetCreate, AssetOut, AssetUpdate } from '@/api/types'
import { Button } from '@/components/ui/Button'
import { Field, Input, Select } from '@/components/ui/Field'
import { Notice } from '@/components/ui/Notice'
import { SlideDrawer } from '@/components/ui/SlideDrawer'
import { ASSET_TYPES, type AssetType } from '@/lib/enums'
import { errorMessage } from '@/lib/errors'
import { assetTypeLabel } from '@/lib/labels'
import { toast } from '@/stores/toastStore'

interface CreateAssetDialogProps {
  open: boolean
  workspaceId: string
  /** When provided the drawer edits this asset instead of creating a new one. */
  asset?: AssetOut | null
  onClose: () => void
  onCreated?: (asset: AssetOut) => void
}

function splitList(text: string): string[] {
  return text
    .split(/[,\n]/)
    .map((item) => item.trim())
    .filter((item) => item.length > 0)
}

export function CreateAssetDialog({
  open,
  workspaceId,
  asset = null,
  onClose,
  onCreated,
}: CreateAssetDialogProps) {
  const editing = Boolean(asset)
  const [assetType, setAssetType] = useState<AssetType>('WEB_APP')
  const [identifier, setIdentifier] = useState('')
  const [techStack, setTechStack] = useState('')
  const [tags, setTags] = useState('')
  const [riskScore, setRiskScore] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [pending, setPending] = useState(false)

  useEffect(() => {
    if (!open) {
      return
    }
    if (asset) {
      setAssetType(asset.asset_type)
      setIdentifier(asset.identifier)
      setTechStack(asset.tech_stack.join(', '))
      setTags(asset.tags.join(', '))
      setRiskScore(asset.risk_score > 0 ? String(asset.risk_score) : '')
    } else {
      setAssetType('WEB_APP')
      setIdentifier('')
      setTechStack('')
      setTags('')
      setRiskScore('')
    }
    setError(null)
  }, [open, asset])

  const close = (): void => {
    if (!pending) {
      setError(null)
      onClose()
    }
  }

  const onSubmit = async (event: FormEvent<HTMLFormElement>): Promise<void> => {
    event.preventDefault()
    setError(null)
    if (!identifier.trim()) {
      setError('请输入资产标识（域名 / URL / IP / 仓库地址）')
      return
    }
    let risk = 0
    if (riskScore.trim()) {
      risk = Number(riskScore)
      if (!Number.isFinite(risk) || risk < 0 || risk > 10) {
        setError('风险评分需为 0–10 之间的数字')
        return
      }
    }
    const fields = {
      asset_type: assetType,
      identifier: identifier.trim(),
      tech_stack: splitList(techStack),
      tags: splitList(tags),
      risk_score: risk,
    }
    setPending(true)
    try {
      let saved: AssetOut
      if (asset) {
        const body: AssetUpdate = fields
        saved = await updateAsset(workspaceId, asset.id, body)
        toast.success(`资产已更新：${saved.identifier}`)
      } else {
        const body: AssetCreate = fields
        saved = await createAsset(workspaceId, body)
        toast.success(`资产已创建：${saved.identifier}`)
      }
      onCreated?.(saved)
      onClose()
    } catch (err) {
      setError(errorMessage(err, asset ? '更新资产失败' : '创建资产失败'))
    } finally {
      setPending(false)
    }
  }

  return (
    <SlideDrawer
      open={open}
      title={editing ? '编辑资产' : '新建资产'}
      description={
        editing
          ? '修改资产标识、类型、风险评分、技术栈与标签；修改后不会影响已有漏洞记录。'
          : '录入需要纳入测试范围的域名、IP、Web 应用或 API 接口，便于在任务中统一引用。'
      }
      onClose={close}
      footer={
        <>
          <Button onClick={close} disabled={pending}>
            取消
          </Button>
          <Button
            variant="primary"
            type="submit"
            form="create-asset-form"
            loading={pending}
            icon={
              editing ? (
                <Save className="size-3.5" aria-hidden="true" />
              ) : (
                <Plus className="size-3.5" aria-hidden="true" />
              )
            }
          >
            {editing ? '保存更改' : '创建资产'}
          </Button>
        </>
      }
    >
      <form id="create-asset-form" onSubmit={onSubmit} className="flex flex-col gap-4" noValidate>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <Field label="资产类型" htmlFor="asset-type">
            <Select
              id="asset-type"
              value={assetType}
              onChange={(event) => setAssetType(event.target.value as AssetType)}
            >
              {ASSET_TYPES.map((type) => (
                <option key={type} value={type}>
                  {assetTypeLabel(type)}
                </option>
              ))}
            </Select>
          </Field>
          <Field label="风险评分（0–10）" htmlFor="asset-risk" hint="可留空，默认 0">
            <Input
              id="asset-risk"
              type="number"
              min={0}
              max={10}
              step="0.1"
              value={riskScore}
              onChange={(event) => setRiskScore(event.target.value)}
              placeholder="例如 7.5"
            />
          </Field>
        </div>
        <Field label="资产标识" htmlFor="asset-identifier" hint="URL、域名、IP 或代码仓库地址">
          <Input
            id="asset-identifier"
            value={identifier}
            onChange={(event) => setIdentifier(event.target.value)}
            placeholder="https://app.example.com"
            autoFocus
          />
        </Field>
        <Field label="技术栈" htmlFor="asset-tech" hint="多个技术栈用逗号分隔，例如 nginx, spring-boot">
          <Input
            id="asset-tech"
            value={techStack}
            onChange={(event) => setTechStack(event.target.value)}
            placeholder="nginx, spring-boot"
          />
        </Field>
        <Field label="标签" htmlFor="asset-tags" hint="多个标签用逗号分隔，例如 prod, payment">
          <Input
            id="asset-tags"
            value={tags}
            onChange={(event) => setTags(event.target.value)}
            placeholder="prod, payment"
          />
        </Field>
        {error ? <Notice tone="danger">{error}</Notice> : null}
      </form>
    </SlideDrawer>
  )
}
