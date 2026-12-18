import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import { AssetDslInput, validateAssetDsl } from '@/features/assets/AssetDslInput'

describe('validateAssetDsl', () => {
  it('拒绝空表达式、未闭合引号、未闭合括号与尾随运算符', () => {
    expect(validateAssetDsl('   ')).toBe('检索表达式不能为空')
    expect(validateAssetDsl('asset_type = "WEB_APP')).toContain('引号未闭合')
    expect(validateAssetDsl('(asset_type = "WEB_APP"')).toContain('括号未闭合')
    expect(validateAssetDsl('asset_type = "WEB_APP")')).toContain('多余的右括号')
    expect(validateAssetDsl('asset_type = "WEB_APP" &&')).toContain('运算符结尾')
  })

  it('接受合法表达式', () => {
    expect(validateAssetDsl('asset_type = WEB_APP && tags contains "prod"')).toBeNull()
    expect(validateAssetDsl('(risk_score >= 7 || tags contains "critical") && source = MANUAL')).toBeNull()
  })
})

describe('AssetDslInput', () => {
  it('语法错误时就地提示且不提交', () => {
    const onSubmit = vi.fn()
    render(<AssetDslInput onSubmit={onSubmit} />)

    fireEvent.click(screen.getByRole('button', { name: '检索' }))
    expect(screen.getByRole('alert')).toHaveTextContent('不能为空')
    expect(onSubmit).not.toHaveBeenCalled()

    const textarea = screen.getByLabelText('资产检索 DSL')
    fireEvent.change(textarea, { target: { value: 'asset_type = "WEB_APP' } })
    fireEvent.click(screen.getByRole('button', { name: '检索' }))
    expect(screen.getByRole('alert')).toHaveTextContent('引号未闭合')
    expect(onSubmit).not.toHaveBeenCalled()
  })

  it('合法表达式点击检索触发回调', () => {
    const onSubmit = vi.fn()
    render(<AssetDslInput onSubmit={onSubmit} />)
    const textarea = screen.getByLabelText('资产检索 DSL')
    const query = 'asset_type = WEB_APP && tags contains "prod"'
    fireEvent.change(textarea, { target: { value: query } })
    fireEvent.click(screen.getByRole('button', { name: '检索' }))
    expect(onSubmit).toHaveBeenCalledWith(query)
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })

  it('Ctrl+Enter 快捷提交', () => {
    const onSubmit = vi.fn()
    render(<AssetDslInput onSubmit={onSubmit} />)
    const textarea = screen.getByLabelText('资产检索 DSL')
    fireEvent.change(textarea, { target: { value: 'risk_score >= 7' } })
    fireEvent.keyDown(textarea, { key: 'Enter', ctrlKey: true })
    expect(onSubmit).toHaveBeenCalledWith('risk_score >= 7')
  })

  it('点击字段提示芯片追加到表达式', () => {
    const onSubmit = vi.fn()
    render(<AssetDslInput onSubmit={onSubmit} />)
    const textarea = screen.getByLabelText('资产检索 DSL') as HTMLTextAreaElement
    fireEvent.click(screen.getByRole('button', { name: 'asset_type' }))
    expect(textarea.value).toBe('asset_type')
    fireEvent.click(screen.getByRole('button', { name: '=' }))
    expect(textarea.value).toBe('asset_type =')
  })
})
