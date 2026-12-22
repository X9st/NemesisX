import { fireEvent, render, screen, within } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import type { ExplorationBranchOut } from '@/api/types'
import { PlannerStream } from '@/features/workbench/components/PlannerStream'
import { makeCheckpoint } from '@/test/fixtures'

function branch(
  overrides: Partial<ExplorationBranchOut> &
    Pick<ExplorationBranchOut, 'branch_name' | 'title' | 'objective'>,
): ExplorationBranchOut {
  return {
    id: `br-${overrides.branch_name}`,
    engagement_id: 'eng-1',
    source: 'AUTO',
    status: 'COMPLETED',
    priority: 10,
    steps: 1,
    summary: '阶段结论',
    created_at: '2025-01-01T00:00:01Z',
    updated_at: '2025-01-01T00:00:02Z',
    ...overrides,
  }
}

const round1 = makeCheckpoint({
  id: 'cp-round-1',
  node_type: 'PLAN',
  branch_name: 'main',
  created_at: '2025-01-01T00:00:01Z',
  payload: {
    finalized: true,
    plan_round: 1,
    wave: 1,
    wave_review: false,
    summary: '第 1 轮规划：基于首页线索派发方向',
    new_clues: [{ kind: 'js', value: '/assets/app.js' }],
    dispatched_branches: ['前端 JS 路由与接口提取'],
    dispatched_details: [
      {
        title: '前端 JS 路由与接口提取',
        branch_name: 'auto-js',
        objective: '拉取 app.js 提取全部接口',
        wave: 1,
      },
    ],
  },
})
const round2 = makeCheckpoint({
  id: 'cp-round-2',
  node_type: 'PLAN',
  branch_name: 'main',
  created_at: '2025-01-01T00:00:03Z',
  payload: {
    finalized: true,
    plan_round: 2,
    wave: 2,
    wave_review: true,
    converged: false,
    summary: '第 2 轮复盘规划：发现新后台接口，继续派发深挖',
    new_clues: [{ kind: 'api_base', value: 'https://target.example/admin' }],
    dispatched_branches: ['后台接口鉴权排查'],
    dispatched_details: [
      {
        title: '后台接口鉴权排查',
        branch_name: 'auto-admin',
        objective: '验证后台接口未授权访问',
        wave: 2,
      },
    ],
  },
})
const round3 = makeCheckpoint({
  id: 'cp-round-3',
  node_type: 'PLAN',
  branch_name: 'main',
  created_at: '2025-01-01T00:00:05Z',
  payload: {
    finalized: true,
    plan_round: 3,
    wave: 3,
    wave_review: true,
    converged: true,
    convergence_reason: 'NO_OUTPUT_SATURATION',
    summary: '连续 2 个波次无新增线索，攻击面已饱和，任务收敛。',
    new_clues: [],
    dispatched_branches: [],
    dispatched_details: [],
  },
})

const branches = [
  branch({
    branch_name: 'auto-js',
    title: '前端 JS 路由与接口提取',
    objective: '拉取 app.js 提取全部接口',
  }),
  branch({
    branch_name: 'auto-admin',
    title: '后台接口鉴权排查',
    objective: '验证后台接口未授权访问',
  }),
]

describe('PlannerStream 多轮波次展示', () => {
  it('展示 Planner 首轮目标与约束登记摘要', () => {
    const intake = makeCheckpoint({
      id: 'cp-intake',
      node_type: 'PLAN',
      branch_name: 'main',
      created_at: '2025-01-01T00:00:00Z',
      payload: {
        planning_intake: true,
        summary: '已登记 2 条操作约束、3 条最终目标',
        registered_goals: [
          { title: '测绘院校站点', vuln_class: null, status: 'PENDING' },
        ],
      },
    })
    render(
      <PlannerStream
        checkpoints={[intake]}
        branches={[]}
        onSelectBranch={vi.fn()}
      />,
    )
    expect(screen.getByText('规划引擎 · 目标与约束登记')).toBeInTheDocument()
    expect(screen.getByText('已登记 2 条操作约束、3 条最终目标')).toBeInTheDocument()
  })

  it('按波次展示第 N 轮规划/复盘规划、新线索、Worker 链接与收敛结论', () => {
    const onSelectBranch = vi.fn()
    render(
      <PlannerStream
        checkpoints={[round1, round2, round3]}
        branches={branches}
        onSelectBranch={onSelectBranch}
      />,
    )

    expect(screen.getByText('第 1 轮规划')).toBeInTheDocument()
    expect(screen.getByText('第 2 轮复盘规划')).toBeInTheDocument()
    expect(screen.getByText('第 3 轮复盘规划')).toBeInTheDocument()

    const records = screen.getAllByTestId('planner-record')
    expect(records).toHaveLength(3)
    const waveClueSections = screen.getAllByTestId('planner-wave-clues')
    expect(waveClueSections).toHaveLength(2)
    expect(within(records[0]).getByText('js · /assets/app.js')).toBeInTheDocument()
    expect(
      within(records[1]).getByText('api_base · https://target.example/admin'),
    ).toBeInTheDocument()
    expect(within(records[0]).getByText('第 1 波 Workers（1 个探索方向）')).toBeInTheDocument()
    expect(within(records[1]).getByText('第 2 波 Workers（1 个探索方向）')).toBeInTheDocument()

    fireEvent.click(
      within(records[1]).getByRole('button', { name: '进入分支 后台接口鉴权排查' }),
    )
    expect(onSelectBranch).toHaveBeenCalledWith('auto-admin')

    const converged = within(records[2]).getByTestId('planner-converged')
    expect(converged).toHaveTextContent('本轮规划结论：不新增方向（攻击面已收敛）')
    expect(converged).toHaveTextContent(
      '收敛依据：连续 2 个波次无新增漏洞、线索、资产或凭证，攻击面已饱和',
    )
    expect(converged).toHaveTextContent('判定依据：')
    expect(converged).toHaveTextContent('连续 2 个波次无新增线索，攻击面已饱和，任务收敛。')
  })
})
