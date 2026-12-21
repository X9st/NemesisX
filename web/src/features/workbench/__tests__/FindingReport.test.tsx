import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

vi.mock('@/api/engagements', () => ({
  replayRequest: vi.fn(),
}))

vi.mock('@/components/MonacoEditor', async () => {
  const { createElement } = await import('react')
  return {
    MonacoEditor: ({ value }: { value?: string }) =>
      createElement('pre', { 'data-testid': 'monaco-editor-mock' }, value ?? ''),
  }
})

import { FindingReportTab } from '@/features/workbench/components/FindingReportTab'
import { TrafficReplayTab } from '@/features/workbench/components/TrafficReplayTab'
import {
  buildFindingReplayRequest,
  buildFindingReportMarkdown,
} from '@/features/workbench/findingReport'
import { makeCheckpoint, makeFinding } from '@/test/fixtures'

const FULL_REPORT = `## 漏洞描述
订单查询接口存在 SQL 注入漏洞，参数 \`id\` 可被拼接注入。

## 前置条件
无需登录，攻击者可匿名访问目标接口。

## 复现步骤
1. 将下方请求粘贴到 Burp Suite Repeater 并发送。
2. 确认响应返回异常 SQL 信息。

### 原始 HTTP 请求包（可直接复制到 Burp Suite Repeater）
\`\`\`http
POST /api/orders HTTP/1.1
Host: target.example
Content-Type: application/json

{"id":"1'"}
\`\`\`

### curl 验证命令
\`\`\`bash
curl -sS -X POST 'https://target.example/api/orders' -H 'Content-Type: application/json' --data-raw '{"id":"1\\'"}'
\`\`\`

## 危害
攻击者可读取、篡改数据库中的业务数据，造成敏感信息泄露。

## 修复与建议
使用参数化查询，禁止字符串拼接 SQL。`

const finding = makeFinding({
  id: 'f-report',
  title: '订单查询接口存在 SQL 注入',
  report_md: FULL_REPORT,
  evidence_request: {
    method: 'POST',
    url: 'https://target.example/api/orders',
    headers: { 'Content-Type': 'application/json' },
    body: '{"id":"1"}',
    status_code: 500,
    evidence_sha256: 'e'.repeat(64),
  },
})

describe('漏洞报告展示与代码块复制', () => {
  it('完整渲染五个标准中文模块与标题，并为代码块提供一键复制按钮', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined)
    Object.defineProperty(navigator, 'clipboard', {
      value: { writeText },
      configurable: true,
    })
    render(<FindingReportTab finding={finding} />)
    expect(screen.getByTestId('finding-report')).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: '订单查询接口存在 SQL 注入' })).toBeInTheDocument()
    for (const heading of ['漏洞描述', '前置条件', '复现步骤', '危害', '修复与建议']) {
      expect(screen.getByRole('heading', { name: heading })).toBeInTheDocument()
    }
    const blocks = screen.getAllByTestId('markdown-code-block')
    expect(blocks).toHaveLength(2)
    const copyButtons = screen.getAllByRole('button', { name: '复制代码' })
    expect(copyButtons).toHaveLength(2)

    fireEvent.click(copyButtons[0])
    await waitFor(() =>
      expect(writeText).toHaveBeenCalledWith(
        expect.stringContaining('POST /api/orders HTTP/1.1'),
      ),
    )
    expect(
      await screen.findByRole('button', { name: '已复制代码' }),
    ).toBeInTheDocument()
  })

  it('旧漏洞缺少 report_md 时自动拼装五段式中文报告并附带真实请求包', () => {
    const legacy = makeFinding({
      report_md: null,
      description_md: '订单接口返回了其他用户的手机号，存在越权访问。',
      remediation_md: '在服务端增加对象归属校验。',
      evidence_request: {
        method: 'GET',
        url: 'https://target.example/api/orders/10086',
        headers: { Cookie: 'sid=abc' },
        body: '',
        status_code: 200,
        evidence_sha256: null,
      },
    })
    const report = buildFindingReportMarkdown(legacy)
    for (const heading of ['漏洞描述', '前置条件', '复现步骤', '危害', '修复与建议']) {
      expect(report).toContain(`## ${heading}`)
    }
    expect(report).toContain('GET /api/orders/10086 HTTP/1.1')
    expect(report).toContain('Cookie: sid=abc')
    expect(report).toContain('curl -sS -X GET')
    expect(report).toContain('https://target.example/api/orders/10086')
  })

  it('解析重放请求时优先使用 evidence_request，并可回退到检查点参数且不产生空 url', () => {
    expect(buildFindingReplayRequest(finding)?.url).toBe(
      'https://target.example/api/orders',
    )
    const checkpoint = makeCheckpoint({
      id: 'cp-tool',
      node_type: 'TOOL_CALL',
      payload: {
        arguments: {
          method: 'DELETE',
          url: 'https://target.example/api/orders/1',
          headers: { 'X-Test': '1' },
        },
      },
    })
    const fallback = buildFindingReplayRequest(
      makeFinding({ evidence_request: null, report_md: null, description_md: '暂无' }),
      checkpoint,
    )
    expect(fallback?.method).toBe('DELETE')
    expect(fallback?.url).toBe('https://target.example/api/orders/1')
    expect(fallback?.headers).toEqual({ 'X-Test': '1' })
    expect(buildFindingReplayRequest(makeFinding({ evidence_request: null, report_md: null }))).toBeNull()
  })

  it('HTTP 流量重放 Tab 自动回填漏洞真实触发请求，而非空 url', async () => {
    const checkpoint = makeCheckpoint({ id: 'cp-finding', node_type: 'FINDING_DISCOVERY' })
    const { rerender } = render(
      <TrafficReplayTab
        engagementId="eng-1"
        checkpoint={checkpoint}
        evidenceRequest={finding.evidence_request}
        canReplay
      />,
    )
    const editor = await screen.findByTestId('monaco-editor-mock')
    expect(editor.textContent).toContain('"method": "POST"')
    expect(editor.textContent).toContain('"url": "https://target.example/api/orders"')
    expect(editor.textContent).toContain('"Content-Type": "application/json"')
    expect(editor.textContent).toContain('"body": "{\\"id\\":\\"1\\"}"')
    expect(editor.textContent).not.toContain('"url": ""')

    rerender(
      <TrafficReplayTab
        engagementId="eng-1"
        checkpoint={checkpoint}
        evidenceRequest={null}
        canReplay
      />,
    )
    const notice = await screen.findByText(/当前未记录可重放的 HTTP 请求/)
    expect(notice).toBeInTheDocument()
    expect(screen.queryByTestId('monaco-editor-mock')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: '发送 / 重放' })).toBeDisabled()
  })
})
