import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import { SlideDrawer } from '@/components/ui/SlideDrawer'

describe('SlideDrawer', () => {
  it('打开时渲染标题、内容与底部操作栏，关闭按钮触发 onClose', () => {
    const onClose = vi.fn()
    render(
      <SlideDrawer
        open
        title="新建渗透任务"
        description="填写任务基础信息"
        onClose={onClose}
        footer={<button type="button">确认创建</button>}
      >
        <div>抽屉内容</div>
      </SlideDrawer>,
    )

    const dialog = screen.getByRole('dialog', { name: '新建渗透任务' })
    expect(dialog).toBeInTheDocument()
    expect(dialog).toHaveClass('sm:w-[70vw]', 'workbench-light')
    expect(screen.getByText('填写任务基础信息')).toBeInTheDocument()
    expect(screen.getByText('抽屉内容')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '确认创建' })).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: '关闭抽屉' }))
    expect(onClose).toHaveBeenCalledTimes(1)
  })

  it('按 Esc 关闭，关闭状态不渲染', () => {
    const onClose = vi.fn()
    const { rerender } = render(
      <SlideDrawer open title="导入任务包" onClose={onClose}>
        <div>内容</div>
      </SlideDrawer>,
    )
    fireEvent.keyDown(document, { key: 'Escape' })
    expect(onClose).toHaveBeenCalledTimes(1)

    rerender(
      <SlideDrawer open={false} title="导入任务包" onClose={onClose}>
        <div>内容</div>
      </SlideDrawer>,
    )
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })
})
