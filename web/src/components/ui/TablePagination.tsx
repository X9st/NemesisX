import { ChevronLeft, ChevronRight } from 'lucide-react'

import { Button } from '@/components/ui/Button'
import { Select } from '@/components/ui/Field'
import { cn } from '@/components/ui/cn'

interface TablePaginationProps {
  page: number
  pageSize: number
  total: number
  onPageChange: (page: number) => void
  pageSizeOptions?: readonly number[]
  onPageSizeChange?: (pageSize: number) => void
  className?: string
}

/** Standard footer for list tables: range summary + previous/next pager. */
export function TablePagination({
  page,
  pageSize,
  total,
  onPageChange,
  pageSizeOptions,
  onPageSizeChange,
  className,
}: TablePaginationProps) {
  const totalPages = Math.max(1, Math.ceil(total / pageSize))
  const safePage = Math.min(Math.max(1, page), totalPages)
  const start = total === 0 ? 0 : (safePage - 1) * pageSize + 1
  const end = Math.min(total, safePage * pageSize)
  return (
    <div
      className={cn(
        'flex flex-wrap items-center justify-between gap-2 border-t border-line bg-panel px-4 py-2.5 text-[13px] font-normal text-ink-subtle',
        className,
      )}
    >
      <div className="flex flex-wrap items-center gap-2.5">
        {pageSizeOptions && onPageSizeChange ? (
          <Select
            aria-label="每页条数"
            value={pageSize}
            onChange={(event) => onPageSizeChange(Number(event.target.value))}
            className="w-24! [&>button]:h-8! [&>button]:text-[12px]!"
          >
            {pageSizeOptions.map((size) => (
              <option key={size} value={size}>
                {size} 条/页
              </option>
            ))}
          </Select>
        ) : null}
        <span className="tabular-nums">
          {pageSizeOptions && onPageSizeChange
            ? `第 ${start}-${end} 条 / 共 ${total} 条`
            : `${pageSize} 条/页 · 第 ${start}-${end} 条 / 共 ${total} 条`}
        </span>
      </div>
      <div className="flex items-center gap-1.5">
        <Button
          size="sm"
          variant="secondary"
          disabled={safePage <= 1}
          onClick={() => onPageChange(safePage - 1)}
        >
          <ChevronLeft className="size-3.5" aria-hidden="true" />
          上一页
        </Button>
        <Button
          size="sm"
          variant="secondary"
          disabled={safePage >= totalPages}
          onClick={() => onPageChange(safePage + 1)}
        >
          下一页
          <ChevronRight className="size-3.5" aria-hidden="true" />
        </Button>
      </div>
    </div>
  )
}
