import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Check, Pencil, Trash2, X } from 'lucide-react'

import {
  createEngagementScopeRule,
  deleteEngagementScopeRule,
  listEngagementScopeRules,
  updateEngagementScopeRule,
} from '@/api/engagements'
import type { EngagementScopeRuleOut } from '@/api/types'
import { Badge } from '@/components/ui/Badge'
import { Button } from '@/components/ui/Button'
import { Field, Input, Select } from '@/components/ui/Field'
import { IconButton } from '@/components/ui/IconButton'
import {
  MATCH_TYPE_LABEL,
  scopeEffectLabel,
} from '@/features/workbench/components/planningPanelUtils'
import { errorMessage } from '@/lib/errors'
import { toast } from '@/stores/toastStore'

interface PlanningScopeSectionProps {
  engagementId: string
}

export function PlanningScopeSection({ engagementId }: PlanningScopeSectionProps) {
  const queryClient = useQueryClient()
  const query = useQuery({
    queryKey: ['engagement-scope-rules', engagementId],
    queryFn: () => listEngagementScopeRules(engagementId),
    enabled: Boolean(engagementId),
  })
  const [effect, setEffect] = useState<EngagementScopeRuleOut['effect']>('ALLOW')
  const [matchType, setMatchType] =
    useState<EngagementScopeRuleOut['match_type']>('DOMAIN_WILDCARD')
  const [pattern, setPattern] = useState('')
  const [editingId, setEditingId] = useState<string | null>(null)
  const [editEffect, setEditEffect] = useState<EngagementScopeRuleOut['effect']>('ALLOW')
  const [editMatchType, setEditMatchType] =
    useState<EngagementScopeRuleOut['match_type']>('DOMAIN_WILDCARD')
  const [editPattern, setEditPattern] = useState('')

  const refresh = async () => {
    await queryClient.invalidateQueries({ queryKey: ['engagement-scope-rules', engagementId] })
    await queryClient.invalidateQueries({ queryKey: ['engagement', engagementId] })
  }

  const createMutation = useMutation({
    mutationFn: () =>
      createEngagementScopeRule(engagementId, {
        effect,
        match_type: matchType,
        pattern: pattern.trim(),
      }),
    onSuccess: () => {
      setPattern('')
      toast.success('范围规则已生效')
      void refresh()
    },
    onError: (err) => toast.error(errorMessage(err, '新增范围规则失败')),
  })
  const updateMutation = useMutation({
    mutationFn: (ruleId: string) =>
      updateEngagementScopeRule(engagementId, ruleId, {
        effect: editEffect,
        match_type: editMatchType,
        pattern: editPattern.trim(),
      }),
    onSuccess: () => {
      setEditingId(null)
      toast.success('范围规则已更新并生效')
      void refresh()
    },
    onError: (err) => toast.error(errorMessage(err, '更新范围规则失败')),
  })
  const convertMutation = useMutation({
    mutationFn: (ruleId: string) =>
      updateEngagementScopeRule(engagementId, ruleId, { effect: 'DENY' }),
    onSuccess: () => {
      toast.success('已转为拦截规则并生效')
      void refresh()
    },
    onError: (err) => toast.error(errorMessage(err, '转为拦截规则失败')),
  })
  const removeMutation = useMutation({
    mutationFn: (ruleId: string) => deleteEngagementScopeRule(engagementId, ruleId),
    onSuccess: () => {
      toast.success('范围规则已删除并生效')
      void refresh()
    },
    onError: (err) => toast.error(errorMessage(err, '删除范围规则失败')),
  })

  const rules = query.data ?? []
  const startEdit = (rule: EngagementScopeRuleOut) => {
    setEditingId(rule.id)
    setEditEffect(rule.effect)
    setEditMatchType(rule.match_type)
    setEditPattern(rule.pattern)
  }

  return (
    <section
      aria-label="任务级资产拦截与允许"
      className="flex flex-col gap-2.5 border-t border-slate-200/70 pt-4"
    >
      <div className="flex items-start justify-between gap-3">
        <div className="flex flex-col gap-0.5">
          <h3 className="text-[13px] font-semibold tracking-wide text-slate-900">
            任务级资产拦截 / 允许
          </h3>
          <p className="text-[12px] leading-relaxed text-slate-600">
            增删改后立即同步到 SafetyGateway 热生效；DENY 始终优先于 ALLOW。
          </p>
        </div>
        <span className="shrink-0 text-[12px] text-slate-600 tabular-nums">
          共 {rules.length} 条
        </span>
      </div>

      <div className="flex flex-col gap-2 rounded-lg border border-slate-200 bg-slate-50/70 p-3 lg:flex-row lg:items-end">
        <Field label="规则效果" htmlFor="scope-new-effect" className="w-full lg:w-28">
          <Select
            id="scope-new-effect"
            aria-label="新增范围规则效果"
            value={effect}
            onChange={(event) =>
              setEffect(event.target.value as EngagementScopeRuleOut['effect'])
            }
          >
            <option value="ALLOW">允许</option>
            <option value="DENY">拦截</option>
          </Select>
        </Field>
        <Field label="匹配方式" htmlFor="scope-new-match-type" className="w-full lg:w-36">
          <Select
            id="scope-new-match-type"
            aria-label="新增范围规则匹配方式"
            value={matchType}
            onChange={(event) =>
              setMatchType(event.target.value as EngagementScopeRuleOut['match_type'])
            }
          >
            <option value="DOMAIN_WILDCARD">域名通配</option>
            <option value="CIDR">CIDR</option>
            <option value="URL_REGEX">URL 正则</option>
            <option value="PORT_RANGE">端口范围</option>
          </Select>
        </Field>
        <Field
          label="规则内容"
          htmlFor="scope-new-pattern"
          className="min-w-0 flex-1"
          hint="域名通配支持 .gov.cn 或 *.example.edu.cn"
        >
          <Input
            id="scope-new-pattern"
            value={pattern}
            onChange={(event) => setPattern(event.target.value)}
            placeholder="如 .gov.cn / *.example.edu.cn / 10.0.0.0/8"
          />
        </Field>
        <Button
          variant="primary"
          size="sm"
          loading={createMutation.isPending}
          disabled={!pattern.trim()}
          onClick={() => createMutation.mutate()}
        >
          添加范围规则
        </Button>
      </div>

      {query.isPending ? (
        <p className="text-[13px] text-slate-600">正在加载范围规则…</p>
      ) : query.isError ? (
        <p className="text-[13px] text-red-600">
          {errorMessage(query.error, '加载范围规则失败')}
        </p>
      ) : rules.length === 0 ? (
        <p className="rounded-lg border border-dashed border-slate-200 bg-white px-3.5 py-3 text-[13px] text-slate-600">
          尚未配置任务级范围规则（空允许列表时网关默认拒绝所有请求）。
        </p>
      ) : (
        <div className="flex flex-col gap-2">
          {rules.map((rule) => {
            const editing = editingId === rule.id
            return (
              <div
                key={rule.id}
                data-testid="scope-rule-row"
                className="rounded-lg border border-slate-200 bg-white px-3 py-2.5"
              >
                {editing ? (
                  <div className="flex flex-col gap-2.5">
                    <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
                      <Field label="编辑规则效果" htmlFor={`scope-edit-effect-${rule.id}`}>
                        <Select
                          id={`scope-edit-effect-${rule.id}`}
                          aria-label="编辑范围规则效果"
                          value={editEffect}
                          onChange={(event) =>
                            setEditEffect(
                              event.target.value as EngagementScopeRuleOut['effect'],
                            )
                          }
                        >
                          <option value="ALLOW">允许</option>
                          <option value="DENY">拦截</option>
                        </Select>
                      </Field>
                      <Field label="编辑匹配方式" htmlFor={`scope-edit-match-type-${rule.id}`}>
                        <Select
                          id={`scope-edit-match-type-${rule.id}`}
                          aria-label="编辑范围规则匹配方式"
                          value={editMatchType}
                          onChange={(event) =>
                            setEditMatchType(
                              event.target.value as EngagementScopeRuleOut['match_type'],
                            )
                          }
                        >
                          <option value="DOMAIN_WILDCARD">域名通配</option>
                          <option value="CIDR">CIDR</option>
                          <option value="URL_REGEX">URL 正则</option>
                          <option value="PORT_RANGE">端口范围</option>
                        </Select>
                      </Field>
                      <Field label="编辑规则内容" htmlFor={`scope-edit-pattern-${rule.id}`}>
                        <Input
                          id={`scope-edit-pattern-${rule.id}`}
                          value={editPattern}
                          onChange={(event) => setEditPattern(event.target.value)}
                        />
                      </Field>
                    </div>
                    <div className="flex items-center gap-1.5">
                      <Button
                        variant="primary"
                        size="sm"
                        loading={updateMutation.isPending}
                        disabled={!editPattern.trim()}
                        icon={<Check className="size-3.5" aria-hidden="true" />}
                        onClick={() => updateMutation.mutate(rule.id)}
                      >
                        保存范围规则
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
                      <Badge tone={rule.effect === 'DENY' ? 'danger' : 'ok'}>
                        {scopeEffectLabel(rule.effect)}
                      </Badge>
                      {rule.source === 'AUTO' ? <Badge tone="accent">自动</Badge> : null}
                      <Badge tone="neutral">{MATCH_TYPE_LABEL[rule.match_type]}</Badge>
                      <span
                        className="min-w-0 break-all font-mono text-[12px] text-slate-900"
                        title={`优先级 ${rule.priority}`}
                      >
                        {rule.pattern}
                      </span>
                    </div>
                    <div className="flex shrink-0 items-center gap-0.5">
                      {rule.source === 'AUTO' && rule.effect === 'ALLOW' ? (
                        <Button
                          variant="ghost"
                          size="sm"
                          className="h-7 px-2 text-[12px]"
                          aria-label={`转为拦截 ${rule.pattern}`}
                          disabled={convertMutation.isPending}
                          onClick={() => convertMutation.mutate(rule.id)}
                        >
                          转为拦截
                        </Button>
                      ) : null}
                      <IconButton
                        icon={Pencil}
                        label={`编辑范围规则 ${rule.pattern}`}
                        onClick={() => startEdit(rule)}
                      />
                      <IconButton
                        icon={Trash2}
                        tone="danger"
                        label={`删除范围规则 ${rule.pattern}`}
                        disabled={removeMutation.isPending}
                        onClick={() => removeMutation.mutate(rule.id)}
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
