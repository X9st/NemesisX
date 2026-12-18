import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import {
  ALL_ASSETS_QUERY,
  AssetDslInput,
  validateAssetDsl,
} from '@/features/assets/AssetDslInput'

describe('validateAssetDsl', () => {
  it('拒绝空表达式、未闭合引号、未闭合括号与尾随运算符', () => {
    expect(validateAssetDsl('   ')).toBe('筛选条件不能为空')
    expect(validateAssetDsl('type = "WEB_APP')).toContain('引号未闭合')
    expect(validateAssetDsl('(type = "WEB_APP"')).toContain('括号未闭合')
    expect(validateAssetDsl('type = "WEB_APP")')).toContain('多余的右括号')
    expect(validateAssetDsl('type = "WEB_APP" AND')).toContain('运算符结尾')
  })

  it('接受合法表达式', () => {
    expect(validateAssetDsl('type = "WEB_APP" AND tech ~ "spring"')).toBeNull()
    expect(validateAssetDsl('(risk >= 7 OR tag ~ "critical") AND source = "MANUAL"')).toBeNull()
    expect(validateAssetDsl('type IN ("WEB_APP", "API_ENDPOINT")')).toBeNull()
  })
})

describe('AssetDslInput', () => {
  it('空条件默认查询全部，语法错误时就地提示且不提交', () => {
    const onSubmit = vi.fn()
    render(<AssetDslInput onSubmit={onSubmit} />)

    fireEvent.click(screen.getByRole('button', { name: '检索' }))
    expect(onSubmit).toHaveBeenCalledWith(ALL_ASSETS_QUERY)
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()

    const textarea = screen.getByLabelText('高级筛选')
    fireEvent.change(textarea, { target: { value: 'type = "WEB_APP' } })
    fireEvent.click(screen.getByRole('button', { name: '检索' }))
    expect(screen.getByRole('alert')).toHaveTextContent('引号未闭合')
    expect(onSubmit).toHaveBeenCalledTimes(1)
  })

  it('合法表达式点击检索触发回调', () => {
    const onSubmit = vi.fn()
    render(<AssetDslInput onSubmit={onSubmit} />)
    const textarea = screen.getByLabelText('高级筛选')
    const query = 'type = "WEB_APP" AND tech ~ "spring"'
    fireEvent.change(textarea, { target: { value: query } })
    fireEvent.click(screen.getByRole('button', { name: '检索' }))
    expect(onSubmit).toHaveBeenCalledWith(query)
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })

  it('Ctrl+Enter 快捷提交', () => {
    const onSubmit = vi.fn()
    render(<AssetDslInput onSubmit={onSubmit} />)
    const textarea = screen.getByLabelText('高级筛选')
    fireEvent.change(textarea, { target: { value: 'risk >= 7' } })
    fireEvent.keyDown(textarea, { key: 'Enter', ctrlKey: true })
    expect(onSubmit).toHaveBeenCalledWith('risk >= 7')
  })

  it('点击高级筛选展开字段与运算符芯片并追加到表达式', () => {
    const onSubmit = vi.fn()
    render(<AssetDslInput onSubmit={onSubmit} />)
    expect(screen.queryByRole('button', { name: 'type' })).not.toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: '高级筛选' }))
    expect(screen.getByRole('button', { name: '收起高级筛选' })).toBeInTheDocument()
    const textarea = screen.getByLabelText('高级筛选') as HTMLTextAreaElement
    fireEvent.click(screen.getByRole('button', { name: 'type' }))
    expect(textarea.value).toBe('type')
    fireEvent.click(screen.getByRole('button', { name: '~' }))
    expect(textarea.value).toBe('type ~')
  })
})
