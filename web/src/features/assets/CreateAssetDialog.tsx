import { useState, type FormEvent } from 'react'
import { Plus } from 'lucide-react'

import { createAsset } from '@/api/assets'
import type { AssetCreate, AssetOut } from '@/api/types'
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
  onClose: () => void
  onCreated?: (asset: AssetOut) => void
}

function splitList(text: string): string[] {
  return text
    .split(/[,\n]/)
    .map((item) => item.trim())
    .filter((item) => item.length > 0)
}

export function CreateAssetDialog({ open, workspaceId, onClose, onCreated }: CreateAssetDialogProps) {
  const [assetType, setAssetType] = useState<AssetType>('WEB_APP')
  const [identifier, setIdentifier] = useState('')
  const [techStack, setTechStack] = useState('')
  const [tags, setTags] = useState('')
  const [riskScore, setRiskScore] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [pending, setPending] = useState(false)

  const reset = (): void => {
    setAssetType('WEB_APP')
    setIdentifier('')
    setTechStack('')
    setTags('')
    setRiskScore('')
    setError(null)
  }

  const close = (): void => {
    reset()
    onClose()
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
    const body: AssetCreate = {
      asset_type: assetType,
      identifier: identifier.trim(),
      tech_stack: splitList(techStack),
      tags: splitList(tags),
      risk_score: risk,
    }
    setPending(true)
    try {
      const created = await createAsset(workspaceId, body)
      toast.success(`资产已创建：${created.identifier}`)
      reset()
      onCreated?.(created)
      onClose()
    } catch (err) {
      setError(errorMessage(err, '创建资产失败'))
    } finally {
      setPending(false)
    }
  }

  return (
    <SlideDrawer
      open={open}
      title="新建资产"
      description="录入需要纳入测试范围的域名、IP、Web 应用或 API 接口，便于在任务中统一引用。"
      onClose={close}
      footer={
        <>
          <Button onClick={close}>取消</Button>
          <Button
            variant="primary"
            type="submit"
            form="create-asset-form"
            loading={pending}
            icon={<Plus className="size-3.5" aria-hidden="true" />}
          >
            创建资产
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
