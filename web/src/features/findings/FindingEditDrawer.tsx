import { useEffect, useState, type FormEvent } from 'react'
import { Save } from 'lucide-react'

import { updateFinding } from '@/api/findings'
import type { FindingOut, FindingUpdate } from '@/api/types'
import { Button } from '@/components/ui/Button'
import { Field, Input, Select, Textarea } from '@/components/ui/Field'
import { Notice } from '@/components/ui/Notice'
import { SlideDrawer } from '@/components/ui/SlideDrawer'
import { errorMessage } from '@/lib/errors'
import { SEVERITIES, type Severity } from '@/lib/enums'
import { SEVERITY_LABEL } from '@/lib/findingStatus'
import { toast } from '@/stores/toastStore'

interface FindingEditDrawerProps {
  open: boolean
  finding: FindingOut
  onClose: () => void
  onSaved?: (finding: FindingOut) => void
}

export function FindingEditDrawer({
  open,
  finding,
  onClose,
  onSaved,
}: FindingEditDrawerProps) {
  const [title, setTitle] = useState('')
  const [severity, setSeverity] = useState<Severity>('MEDIUM')
  const [cvssScore, setCvssScore] = useState('')
  const [description, setDescription] = useState('')
  const [remediation, setRemediation] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [pending, setPending] = useState(false)

  useEffect(() => {
    if (!open) {
      return
    }
    setTitle(finding.title)
    setSeverity(finding.severity)
    setCvssScore(finding.cvss_score !== null ? String(finding.cvss_score) : '')
    setDescription(finding.description_md ?? '')
    setRemediation(finding.remediation_md ?? '')
    setError(null)
  }, [open, finding])

  const close = (): void => {
    if (!pending) {
      setError(null)
      onClose()
    }
  }

  const onSubmit = async (event: FormEvent<HTMLFormElement>): Promise<void> => {
    event.preventDefault()
    setError(null)
    if (!title.trim()) {
      setError('请输入漏洞标题')
      return
    }
    let cvss: number | null = null
    if (cvssScore.trim()) {
      cvss = Number(cvssScore)
      if (!Number.isFinite(cvss) || cvss < 0 || cvss > 10) {
        setError('CVSS 评分需为 0–10 之间的数字，或留空')
        return
      }
    }
    const body: FindingUpdate = {
      title: title.trim(),
      severity,
      cvss_score: cvss,
      description_md: description.trim() ? description : null,
      remediation_md: remediation.trim() ? remediation : null,
    }
    setPending(true)
    try {
      const updated = await updateFinding(finding.id, body)
      toast.success('漏洞信息已更新')
      onSaved?.(updated)
      onClose()
    } catch (err) {
      setError(errorMessage(err, '更新漏洞信息失败'))
    } finally {
      setPending(false)
    }
  }

  return (
    <SlideDrawer
      open={open}
      title="编辑漏洞信息"
      description="修改漏洞标题、严重等级、CVSS 评分、漏洞描述与修复建议；状态流转请使用详情页中的状态按钮。"
      onClose={close}
      footer={
        <>
          <Button onClick={close} disabled={pending}>
            取消
          </Button>
          <Button
            variant="primary"
            type="submit"
            form="finding-edit-form"
            loading={pending}
            icon={<Save className="size-3.5" aria-hidden="true" />}
          >
            保存更改
          </Button>
        </>
      }
    >
      <form id="finding-edit-form" onSubmit={onSubmit} className="flex flex-col gap-4" noValidate>
        <Field label="漏洞标题" htmlFor="finding-edit-title">
          <Input
            id="finding-edit-title"
            value={title}
            onChange={(event) => setTitle(event.target.value)}
            placeholder="例如：订单查询接口 SQL 注入"
            autoFocus
          />
        </Field>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <Field label="严重等级" htmlFor="finding-edit-severity">
            <Select
              id="finding-edit-severity"
              value={severity}
              onChange={(event) => setSeverity(event.target.value as Severity)}
            >
              {SEVERITIES.map((item) => (
                <option key={item} value={item}>
                  {SEVERITY_LABEL[item]}
                </option>
              ))}
            </Select>
          </Field>
          <Field
            label="CVSS 评分"
            htmlFor="finding-edit-cvss"
            hint="0–10，可留空"
          >
            <Input
              id="finding-edit-cvss"
              type="number"
              min={0}
              max={10}
              step="0.1"
              value={cvssScore}
              onChange={(event) => setCvssScore(event.target.value)}
              placeholder="例如 7.5"
            />
          </Field>
        </div>
        <Field label="漏洞描述（Markdown）" htmlFor="finding-edit-description">
          <Textarea
            id="finding-edit-description"
            rows={5}
            value={description}
            onChange={(event) => setDescription(event.target.value)}
            placeholder="描述漏洞位置、复现步骤与影响范围"
          />
        </Field>
        <Field label="修复建议（Markdown）" htmlFor="finding-edit-remediation">
          <Textarea
            id="finding-edit-remediation"
            rows={4}
            value={remediation}
            onChange={(event) => setRemediation(event.target.value)}
            placeholder="填写修复方案或加固建议"
          />
        </Field>
        {error ? <Notice tone="danger">{error}</Notice> : null}
      </form>
    </SlideDrawer>
  )
}
