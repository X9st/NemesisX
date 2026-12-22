import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Check, Pencil, Trash2, X } from 'lucide-react'

import {
  createEngagementConstraint,
  deleteEngagementConstraint,
  listEngagementConstraints,
  updateEngagementConstraint,
} from '@/api/engagements'
import type { EngagementConstraintOut } from '@/api/types'
import { Badge } from '@/components/ui/Badge'
import { Button } from '@/components/ui/Button'
import { Field, Input, Select } from '@/components/ui/Field'
import { IconButton } from '@/components/ui/IconButton'
import { cn } from '@/components/ui/cn'
import {
  CONSTRAINT_CATEGORY_LABEL,
  CONSTRAINT_EFFECT_LABEL,
} from '@/features/workbench/components/planningPanelUtils'
import { errorMessage } from '@/lib/errors'
import { toast } from '@/stores/toastStore'

interface PlanningConstraintSectionProps {
  engagementId: string
}

export function PlanningConstraintSection({ engagementId }: PlanningConstraintSectionProps) {
  const queryClient = useQueryClient()
  const query = useQuery({
    queryKey: ['engagement-constraints', engagementId],
    queryFn: () => listEngagementConstraints(engagementId),
    enabled: Boolean(engagementId),
  })
  const [effect, setEffect] = useState<EngagementConstraintOut['effect']>('ALLOW')
  const [category, setCategory] =
    useState<EngagementConstraintOut['category']>('general')
  const [content, setContent] = useState('')
  const [editingId, setEditingId] = useState<string | null>(null)
  const [editEffect, setEditEffect] = useState<EngagementConstraintOut['effect']>('ALLOW')
  const [editCategory, setEditCategory] =
    useState<EngagementConstraintOut['category']>('general')
  const [editContent, setEditContent] = useState('')

  const refresh = () =>
    queryClient.invalidateQueries({ queryKey: ['engagement-constraints', engagementId] })

  const createMutation = useMutation({
    mutationFn: () =>
      createEngagementConstraint(engagementId, {
        effect,
        category,
        content: content.trim(),
      }),
    onSuccess: () => {
      setContent('')
      toast.success('已新增操作约束')
      void refresh()
    },
    onError: (err) => toast.error(errorMessage(err, '新增操作约束失败')),
  })
  const updateMutation = useMutation({
    mutationFn: (payload: {
      id: string
      body: {
        effect?: EngagementConstraintOut['effect']
        category?: EngagementConstraintOut['category']
        content?: string
        enabled?: boolean
      }
    }) => updateEngagementConstraint(engagementId, payload.id, payload.body),
    onSuccess: () => {
      toast.success('操作约束已更新')
      setEditingId(null)
      void refresh()
    },
    onError: (err) => toast.error(errorMessage(err, '更新操作约束失败')),
  })
  const removeMutation = useMutation({
    mutationFn: (constraintId: string) =>
      deleteEngagementConstraint(engagementId, constraintId),
    onSuccess: () => {
      toast.success('操作约束已删除')
      void refresh()
    },
    onError: (err) => toast.error(errorMessage(err, '删除操作约束失败')),
  })

  const constraints = query.data ?? []
  const startEdit = (constraint: EngagementConstraintOut) => {
    setEditingId(constraint.id)
    setEditEffect(constraint.effect)
    setEditCategory(constraint.category)
    setEditContent(constraint.content)
  }

  return (
    <section
      aria-label="操作约束"
      className="flex flex-col gap-2.5 border-t border-slate-200/70 pt-4"
    >
      <div className="flex items-start justify-between gap-3">
        <div className="flex flex-col gap-0.5">
          <h3 className="text-[13px] font-semibold tracking-wide text-slate-900">操作约束</h3>
          <p className="text-[12px] leading-relaxed text-slate-600">
            仅已启用的允许 / 禁止约束会注入 Planner 与 Worker 提示词；修改或启用将在下一轮规划生效。
          </p>
        </div>
        <span className="shrink-0 text-[12px] text-slate-600 tabular-nums">
          共 {constraints.length} 条
        </span>
      </div>

      <div className="flex flex-col gap-2 rounded-lg border border-slate-200 bg-slate-50/70 p-3 lg:flex-row lg:items-end">
        <Field label="允许 / 禁止" htmlFor="constraint-new-effect" className="w-full lg:w-28">
          <Select
            id="constraint-new-effect"
            aria-label="新增约束效果"
            value={effect}
            onChange={(event) =>
              setEffect(event.target.value as EngagementConstraintOut['effect'])
            }
          >
            <option value="ALLOW">允许</option>
            <option value="DENY">禁止</option>
          </Select>
        </Field>
        <Field label="约束类别" htmlFor="constraint-new-category" className="w-full lg:w-32">
          <Select
            id="constraint-new-category"
            aria-label="新增约束类别"
            value={category}
            onChange={(event) =>
              setCategory(event.target.value as EngagementConstraintOut['category'])
            }
          >
            <option value="general">通用</option>
            <option value="scope">范围</option>
            <option value="vuln_rule">漏洞规则</option>
            <option value="quota">配额</option>
            <option value="auth">认证</option>
          </Select>
        </Field>
        <Field label="约束内容" htmlFor="constraint-new-content" className="min-w-0 flex-1">
          <Input
            id="constraint-new-content"
            value={content}
            onChange={(event) => setContent(event.target.value)}
            placeholder="例如：禁止测绘医院与企业域名"
          />
        </Field>
        <Button
          variant="primary"
          size="sm"
          loading={createMutation.isPending}
          disabled={!content.trim()}
          onClick={() => createMutation.mutate()}
        >
          添加约束
        </Button>
      </div>

      {query.isPending ? (
        <p className="text-[13px] text-slate-600">正在加载操作约束…</p>
      ) : query.isError ? (
        <p className="text-[13px] text-red-600">
          {errorMessage(query.error, '加载操作约束失败')}
        </p>
      ) : constraints.length === 0 ? (
        <p className="rounded-lg border border-dashed border-slate-200 bg-white px-3.5 py-3 text-[13px] text-slate-600">
          尚未登记操作约束。
        </p>
      ) : (
        <div className="flex flex-col gap-2">
          {constraints.map((constraint) => {
            const editing = editingId === constraint.id
            return (
              <div
                key={constraint.id}
                data-testid="constraint-row"
                className={cn(
                  'rounded-lg border border-slate-200 bg-white px-3 py-2.5',
                  !constraint.enabled && 'opacity-60',
                )}
              >
                {editing ? (
                  <div className="flex flex-col gap-2.5">
                    <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                      <Field label="编辑约束效果" htmlFor={`constraint-edit-effect-${constraint.id}`}>
                        <Select
                          id={`constraint-edit-effect-${constraint.id}`}
                          aria-label="编辑约束效果"
                          value={editEffect}
                          onChange={(event) =>
                            setEditEffect(
                              event.target.value as EngagementConstraintOut['effect'],
                            )
                          }
                        >
                          <option value="ALLOW">允许</option>
                          <option value="DENY">禁止</option>
                        </Select>
                      </Field>
                      <Field
                        label="编辑约束类别"
                        htmlFor={`constraint-edit-category-${constraint.id}`}
                      >
                        <Select
                          id={`constraint-edit-category-${constraint.id}`}
                          aria-label="编辑约束类别"
                          value={editCategory}
                          onChange={(event) =>
                            setEditCategory(
                              event.target.value as EngagementConstraintOut['category'],
                            )
                          }
                        >
                          <option value="general">通用</option>
                          <option value="scope">范围</option>
                          <option value="vuln_rule">漏洞规则</option>
                          <option value="quota">配额</option>
                          <option value="auth">认证</option>
                        </Select>
                      </Field>
                      <Field
                        label="编辑约束内容"
                        htmlFor={`constraint-edit-content-${constraint.id}`}
                        className="sm:col-span-2"
                      >
                        <Input
                          id={`constraint-edit-content-${constraint.id}`}
                          value={editContent}
                          onChange={(event) => setEditContent(event.target.value)}
                        />
                      </Field>
                    </div>
                    <div className="flex items-center gap-1.5">
                      <Button
                        variant="primary"
                        size="sm"
                        loading={updateMutation.isPending}
                        disabled={!editContent.trim()}
                        icon={<Check className="size-3.5" aria-hidden="true" />}
                        onClick={() =>
                          updateMutation.mutate({
                            id: constraint.id,
                            body: {
                              effect: editEffect,
                              category: editCategory,
                              content: editContent.trim(),
                            },
                          })
                        }
                      >
                        保存约束
                      </Button>
                      <Button
                        size="sm"
                        icon={<X className="size-3.5" aria-hidden="true" />}
                        onClick={() => setEditingId(null)}
                      >
                        取消编辑
                      </Button>
                    </div>
                  </div>
                ) : (
                  <div className="flex items-start gap-2">
                    <div className="flex min-w-0 flex-1 flex-wrap items-center gap-1.5">
                      <Badge tone={constraint.effect === 'DENY' ? 'danger' : 'ok'}>
                        {CONSTRAINT_EFFECT_LABEL[constraint.effect]}
                      </Badge>
                      <Badge tone="neutral">
                        {CONSTRAINT_CATEGORY_LABEL[constraint.category]}
                      </Badge>
                      <span className="min-w-0 text-[13px] leading-relaxed text-slate-900">
                        {constraint.content}
                      </span>
                    </div>
                    <div className="flex shrink-0 items-center gap-0.5">
                      <Button
                        variant="ghost"
                        size="sm"
                        className="h-7 px-2 text-[12px]"
                        aria-label={`${constraint.enabled ? '停用' : '启用'}约束 ${constraint.content}`}
                        disabled={updateMutation.isPending}
                        onClick={() =>
                          updateMutation.mutate({
                            id: constraint.id,
                            body: { enabled: !constraint.enabled },
                          })
                        }
                      >
                        {constraint.enabled ? '停用' : '启用'}
                      </Button>
                      <IconButton
                        icon={Pencil}
                        label={`编辑约束 ${constraint.content}`}
                        onClick={() => startEdit(constraint)}
                      />
                      <IconButton
                        icon={Trash2}
                        tone="danger"
                        label={`删除约束 ${constraint.content}`}
                        disabled={removeMutation.isPending}
                        onClick={() => removeMutation.mutate(constraint.id)}
                      />
                    </div>
                  </div>
                )}
              </div>
            )
          })}
        </div>
      )}
    </section>
  )
}
