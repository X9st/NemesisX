import { Link } from '@tanstack/react-router'
import { ArrowLeft } from 'lucide-react'

import { EmptyState } from '@/components/ui/EmptyState'
import { errorMessage, isForbidden, isNotFound } from '@/lib/errors'

export function WorkbenchError({ error }: { error: unknown }) {
  const forbidden = isForbidden(error)
  const notFound = isNotFound(error)
  return (
    <div className="flex h-full items-center justify-center p-6">
      <div className="w-full px-6">
        <EmptyState
          title={notFound ? '任务不存在' : forbidden ? '无权访问该任务' : '任务加载失败'}
          description={
            notFound
              ? '该任务可能已被删除，或不属于当前工作空间。'
              : forbidden
                ? '当前工作空间角色没有查看权限。'
                : errorMessage(error, '请确认控制面服务是否已启动')
          }
          action={
            <Link
              to="/engagements"
              className="inline-flex items-center gap-1.5 text-xs text-accent hover:underline"
            >
              <ArrowLeft className="size-3.5" aria-hidden="true" />
              返回任务列表
            </Link>
          }
        />
      </div>
    </div>
  )
}
