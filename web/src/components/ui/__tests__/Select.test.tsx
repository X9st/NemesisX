import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import { Select } from '@/components/ui/Select'

function renderSelect(overrides: Partial<Parameters<typeof Select>[0]> = {}) {
  const onChange = vi.fn()
  const props: Parameters<typeof Select>[0] = {
    'aria-label': '测试下拉',
    value: 'a',
    onChange,
    children: [
      <option key="a" value="a">
        选项 A
      </option>,
      <option key="b" value="b">
        选项 B
      </option>,
      <option key="c" value="c" disabled>
        选项 C
      </option>,
    ],
    ...overrides,
  }
  render(<Select {...props} />)
  return { onChange }
}

describe('Select 自定义下拉组件', () => {
  it('展示当前值并通过点击选项触发变更', () => {
    const { onChange } = renderSelect()
    const trigger = screen.getByRole('combobox', { name: '测试下拉' })
    expect(trigger).toHaveTextContent('选项 A')
    expect(trigger).toHaveAttribute('aria-expanded', 'false')

    fireEvent.click(trigger)
    expect(screen.getByRole('listbox', { name: '测试下拉' })).toBeInTheDocument()
    expect(screen.getByRole('option', { name: '选项 A' })).toHaveAttribute(
      'aria-selected',
      'true',
    )

    fireEvent.click(screen.getByRole('option', { name: '选项 B' }))
    expect(onChange).toHaveBeenCalledWith({ target: { value: 'b' } })
    expect(screen.queryByRole('listbox')).not.toBeInTheDocument()
  })

  it('支持键盘上下选择、Enter 确认与 Escape 关闭', () => {
    const { onChange } = renderSelect()
    const trigger = screen.getByRole('combobox', { name: '测试下拉' })
    trigger.focus()
    fireEvent.keyDown(trigger, { key: 'ArrowDown' })
    expect(screen.getByRole('listbox')).toBeInTheDocument()
    fireEvent.keyDown(trigger, { key: 'ArrowDown' })
    fireEvent.keyDown(trigger, { key: 'Enter' })
    expect(onChange).toHaveBeenCalledWith({ target: { value: 'b' } })

    fireEvent.keyDown(trigger, { key: 'ArrowDown' })
    fireEvent.keyDown(trigger, { key: 'Escape' })
    expect(screen.queryByRole('listbox')).not.toBeInTheDocument()
  })

  it('禁用态不展开，点击外部自动关闭', () => {
    renderSelect({ disabled: true })
    const disabledTrigger = screen.getByRole('combobox', { name: '测试下拉' })
    expect(disabledTrigger).toBeDisabled()
    fireEvent.click(disabledTrigger)
    expect(screen.queryByRole('listbox')).not.toBeInTheDocument()
  })

  it('点击组件外部关闭菜单', () => {
    renderSelect()
    fireEvent.click(screen.getByRole('combobox', { name: '测试下拉' }))
    expect(screen.getByRole('listbox')).toBeInTheDocument()
    fireEvent.mouseDown(document.body)
    expect(screen.queryByRole('listbox')).not.toBeInTheDocument()
  })
})
