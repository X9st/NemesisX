import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const api = vi.hoisted(() => ({
  listSkills: vi.fn(),
  createSkill: vi.fn(),
  updateSkill: vi.fn(),
  deleteSkill: vi.fn(),
  importSkill: vi.fn(),
  listMcpServers: vi.fn(),
  createMcpServer: vi.fn(),
  updateMcpServer: vi.fn(),
  deleteMcpServer: vi.fn(),
  syncMcpServer: vi.fn(),
  listCustomTools: vi.fn(),
  createCustomTool: vi.fn(),
  updateCustomTool: vi.fn(),
  deleteCustomTool: vi.fn(),
}))
const toastMock = vi.hoisted(() => ({
  toast: { success: vi.fn(), error: vi.fn(), info: vi.fn() },
}))

vi.mock('@/api/extensions', () => api)
vi.mock('@/stores/toastStore', () => toastMock)
vi.mock('@/components/MonacoEditor', async () => {
  const { createElement } = await import('react')
  return {
    MonacoEditor: ({
      value,
      onChange,
    }: {
      value?: string
      onChange?: (next?: string) => void
    }) =>
      createElement('textarea', {
        'aria-label': '技能正文编辑器',
        value: value ?? '',
        onChange: (event: { target: { value: string } }) => onChange?.(event.target.value),
      }),
  }
})

import type { SkillOut } from '@/api/types'
import { SkillsPage } from '@/features/skills/SkillsPage'
import { setAuthRole } from '@/test/fixtures'

const skill: SkillOut = {
  id: 'skill-1',
  workspace_id: 'ws-1',
  name: 'IDOR 测试方法论',
  description: '订单接口越权检查步骤',
  content: '# 方法论\n枚举对象 ID',
  tags: ['idor', 'api'],
  source_type: 'manual',
  is_enabled: true,
  call_count: 2,
  last_used_at: '2026-01-03T00:00:00Z',
  created_at: '2026-01-01T00:00:00Z',
  updated_at: '2026-01-01T00:00:00Z',
}

const builtinSkill: SkillOut = {
  id: 'skill-builtin-1',
  workspace_id: 'ws-1',
  name: 'Web 攻击面测绘与信息收集',
  description: '系统化开展子域、目录、指纹与 JS 接口提取',
  content: '# Web 攻击面测绘\n仅使用只读请求',
  tags: ['web-recon-baseline', '信息收集'],
  source_type: 'builtin',
  is_enabled: true,
  call_count: 5,
  last_used_at: '2026-01-05T00:00:00Z',
  created_at: '2026-01-01T00:00:00Z',
  updated_at: '2026-01-01T00:00:00Z',
}

function renderPage() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  })
  return render(
    <QueryClientProvider client={queryClient}>
      <SkillsPage />
    </QueryClientProvider>,
  )
}

beforeEach(() => {
  vi.clearAllMocks()
  setAuthRole('WORKSPACE_OWNER')
  api.listSkills.mockResolvedValue([builtinSkill, skill])
  api.updateSkill.mockResolvedValue({ ...skill, is_enabled: false })
  api.deleteSkill.mockResolvedValue(undefined)
  api.createSkill.mockResolvedValue({ ...skill, id: 'skill-2', name: '新建技能' })
  api.importSkill.mockResolvedValue({ ...skill, id: 'skill-3', name: '导入技能' })
})

describe('SkillsPage 技能库', () => {
  it('展示技能列表并支持启停与删除确认', async () => {
    renderPage()
    await screen.findByText('IDOR 测试方法论')
    expect(screen.getByText('订单接口越权检查步骤')).toBeInTheDocument()
    expect(screen.getByText('idor')).toBeInTheDocument()
    expect(screen.getByText('手动创建')).toBeInTheDocument()

    fireEvent.click(screen.getByRole('switch', { name: '停用技能 IDOR 测试方法论' }))
    await waitFor(() =>
      expect(api.updateSkill).toHaveBeenCalledWith('ws-1', 'skill-1', { is_enabled: false }),
    )

    fireEvent.click(screen.getByRole('button', { name: '删除技能 IDOR 测试方法论' }))
    const dialog = await screen.findByRole('dialog', { name: '删除技能' })
    expect(dialog).toHaveTextContent('IDOR 测试方法论')
    fireEvent.click(within(dialog).getByRole('button', { name: '确认删除' }))
    await waitFor(() => expect(api.deleteSkill).toHaveBeenCalledWith('ws-1', 'skill-1'))
  })

  it('通过抽屉新建 Markdown 技能并提交标签与正文', async () => {
    renderPage()
    await screen.findByText('IDOR 测试方法论')
    fireEvent.click(screen.getByRole('button', { name: '新建技能' }))
    const drawer = await screen.findByRole('dialog', { name: '新建技能' })
    fireEvent.change(within(drawer).getByLabelText('技能名称'), {
      target: { value: 'SSRF 方法论' },
    })
    fireEvent.change(within(drawer).getByLabelText('技能描述'), {
      target: { value: '内网探测边界' },
    })
    fireEvent.change(within(drawer).getByLabelText('标签'), {
      target: { value: 'ssrf, #network, ssrf' },
    })
    fireEvent.change(within(drawer).getByLabelText('技能正文编辑器'), {
      target: { value: '# SSRF\n检查 URL 参数' },
    })
    fireEvent.click(within(drawer).getByRole('button', { name: '创建技能' }))
    await waitFor(() =>
      expect(api.createSkill).toHaveBeenCalledWith(
        'ws-1',
        expect.objectContaining({
          name: 'SSRF 方法论',
          description: '内网探测边界',
          tags: ['ssrf', 'network'],
          content: '# SSRF\n检查 URL 参数',
          is_enabled: true,
        }),
      ),
    )
  })

  it('导入抽屉支持拖拽区文件选择并上传 .md / .zip', async () => {
    renderPage()
    await screen.findByText('IDOR 测试方法论')
    fireEvent.click(screen.getByRole('button', { name: '导入技能' }))
    const drawer = await screen.findByRole('dialog', { name: '导入技能' })
    const input = within(drawer).getByLabelText('选择技能文件')
    const file = new File(['---\nname: 导入技能\n---\n正文'], 'import-skill.md', {
      type: 'text/markdown',
    })
    fireEvent.change(input, { target: { files: [file] } })
    expect(within(drawer).getByText('import-skill.md')).toBeInTheDocument()
    fireEvent.click(within(drawer).getByRole('button', { name: '开始导入' }))
    await waitFor(() => expect(api.importSkill).toHaveBeenCalledWith('ws-1', file))
    expect(toastMock.toast.success).toHaveBeenCalledWith('已导入技能「导入技能」')

    const bad = new File(['x'], 'tool.exe', { type: 'application/octet-stream' })
    fireEvent.click(screen.getByRole('button', { name: '导入技能' }))
    const drawer2 = await screen.findByRole('dialog', { name: '导入技能' })
    fireEvent.change(within(drawer2).getByLabelText('选择技能文件'), {
      target: { files: [bad] },
    })
    expect(within(drawer2).getByText('仅支持 .md 或 .zip 格式的技能文件')).toBeInTheDocument()
  })

  it('顶部 KPI 概览展示总数、启用数、累计调用与最近活跃技能', async () => {
    renderPage()
    await screen.findByText('IDOR 测试方法论')
    expect(screen.getByRole('group', { name: '技能总数' })).toHaveTextContent('2')
    expect(screen.getByRole('group', { name: '已启用' })).toHaveTextContent('2')
    expect(screen.getByRole('group', { name: '累计调用次数' })).toHaveTextContent('7')
    const recent = screen.getByRole('group', { name: '最近活跃技能' })
    expect(recent).toHaveTextContent('Web 攻击面测绘与信息收集')
  })

  it('内置技能展示内置徽标、调用次数与最近使用时间且不可删除', async () => {
    renderPage()
    await screen.findByRole('button', { name: '查看技能 Web 攻击面测绘与信息收集' })
    expect(screen.getAllByText('内置').length).toBeGreaterThanOrEqual(1)
    expect(screen.getByText('调用 5 次')).toBeInTheDocument()
    expect(screen.getByText('调用 2 次')).toBeInTheDocument()
    expect(screen.getAllByText(/最近使用/).length).toBeGreaterThanOrEqual(2)
    expect(
      screen.queryByRole('button', { name: '删除技能 Web 攻击面测绘与信息收集' }),
    ).not.toBeInTheDocument()
    expect(
      screen.getByRole('button', { name: '查看技能 Web 攻击面测绘与信息收集' }),
    ).toBeInTheDocument()
    expect(
      screen.getByRole('button', { name: '复制为自定义技能 Web 攻击面测绘与信息收集' }),
    ).toBeInTheDocument()
    expect(
      screen.getByRole('switch', { name: '停用技能 Web 攻击面测绘与信息收集' }),
    ).toBeInTheDocument()
  })

  it('内置技能支持只读查看详情并复制为自定义技能', async () => {
    renderPage()
    await screen.findByRole('button', { name: '查看技能 Web 攻击面测绘与信息收集' })
    fireEvent.click(screen.getByRole('button', { name: '查看技能 Web 攻击面测绘与信息收集' }))
    const viewDrawer = await screen.findByRole('dialog', { name: '技能详情' })
    expect(within(viewDrawer).getByLabelText('技能名称')).toHaveValue(
      'Web 攻击面测绘与信息收集',
    )
    expect(within(viewDrawer).getByLabelText('技能名称')).toBeDisabled()
    expect(within(viewDrawer).getByLabelText('技能正文编辑器')).toHaveValue(
      '# Web 攻击面测绘\n仅使用只读请求',
    )
    fireEvent.click(
      within(viewDrawer).getByRole('button', { name: '复制为自定义技能' }),
    )
    const copyDrawer = await screen.findByRole('dialog', { name: '复制为自定义技能' })
    const copyName = within(copyDrawer).getByLabelText('技能名称')
    expect(copyName).toHaveValue('Web 攻击面测绘与信息收集（副本）')
    fireEvent.change(copyName, { target: { value: '团队 Web 测绘技能' } })
    fireEvent.click(within(copyDrawer).getByRole('button', { name: '创建副本' }))
    await waitFor(() =>
      expect(api.createSkill).toHaveBeenCalledWith(
        'ws-1',
        expect.objectContaining({
          name: '团队 Web 测绘技能',
          description: builtinSkill.description,
          tags: builtinSkill.tags,
          content: builtinSkill.content,
          is_enabled: true,
        }),
      ),
    )
    expect(toastMock.toast.success).toHaveBeenCalledWith(
      '已复制为自定义技能「团队 Web 测绘技能」',
    )
  })

  it('SECURITY_AUDITOR 仅只读：隐藏写入按钮并禁用开关', async () => {
    setAuthRole('SECURITY_AUDITOR')
    renderPage()
    await screen.findByText('IDOR 测试方法论')
    expect(screen.queryByRole('button', { name: '新建技能' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: '导入技能' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: '编辑技能 IDOR 测试方法论' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: '删除技能 IDOR 测试方法论' })).not.toBeInTheDocument()
    expect(
      screen.queryByRole('button', { name: '复制为自定义技能 Web 攻击面测绘与信息收集' }),
    ).not.toBeInTheDocument()
    expect(
      screen.getByRole('button', { name: '查看技能 Web 攻击面测绘与信息收集' }),
    ).toBeInTheDocument()
    expect(screen.getByRole('switch', { name: '停用技能 IDOR 测试方法论' })).toBeDisabled()
    expect(
      screen.getByRole('switch', { name: '停用技能 Web 攻击面测绘与信息收集' }),
    ).toBeDisabled()
    expect(screen.getByText(/仅具有只读权限/)).toBeInTheDocument()
  })
})
