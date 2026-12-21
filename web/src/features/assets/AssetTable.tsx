import { useEffect, useRef, type ReactNode } from 'react'
import { CornerDownRight, Pencil, Trash2 } from 'lucide-react'

import type { AssetDimension, AssetOut } from '@/api/types'
import { cn } from '@/components/ui/cn'
import {
  tableBodyRowClass,
  tableCellClass,
  tableClass,
  tableHeadCellClass,
  tableHeadRowClass,
} from '@/components/ui/tableStyles'
import { assetDimensionLabel } from '@/features/assets/assetDimensions'
import { assetSourceLabel, assetTypeLabel } from '@/lib/labels'

interface ColumnDef {
  key: string
  label: string
  className?: string
  render: (asset: AssetOut) => ReactNode
}

const TEXT_ACTION =
  'inline-flex h-7 items-center gap-1 rounded-md px-1.5 text-[13px] font-normal text-slate-600 transition-colors duration-150 hover:bg-slate-100 hover:text-slate-900'

function Chip({ children, mono = false }: { children: ReactNode; mono?: boolean }) {
  return (
    <span
      className={cn(
        'inline-flex items-center rounded-md bg-slate-100 px-2 py-0.5 text-[12px] font-normal whitespace-nowrap text-slate-600',
        mono && 'font-mono',
      )}
    >
      {children}
    </span>
  )
}

function TechAndTags({ asset }: { asset: AssetOut }) {
  const values = [...asset.tech_stack, ...asset.tags]
  if (values.length === 0) {
    return <span className="text-[13px] text-slate-400">—</span>
  }
  const visible = values.slice(0, 4)
  const rest = values.length - visible.length
  return (
    <div className="flex flex-wrap items-center gap-1">
      {visible.map((value, index) => (
        <Chip key={`${value}-${index}`} mono={index < asset.tech_stack.length}>
          {value}
        </Chip>
      ))}
      {rest > 0 ? <span className="text-[12px] text-slate-500">+{rest}</span> : null}
    </div>
  )
}

function RiskCell({ score }: { score: number }) {
  return (
    <span
      className={cn(
        'font-mono text-[13px] tabular-nums',
        score >= 7
          ? 'font-medium text-red-600'
          : score >= 4
            ? 'text-amber-600'
            : 'text-slate-700',
      )}
    >
      {score.toFixed(1)}
    </span>
  )
}

function SelectAllCheckbox({
  items,
  selectedIds,
  onToggleAll,
}: {
  items: readonly AssetOut[]
  selectedIds: ReadonlySet<string>
  onToggleAll: () => void
}) {
  const ref = useRef<HTMLInputElement>(null)
  const selectedCount = items.filter((item) => selectedIds.has(item.id)).length
  const allSelected = items.length > 0 && selectedCount === items.length
  const someSelected = selectedCount > 0 && !allSelected
  useEffect(() => {
    if (ref.current) {
      ref.current.indeterminate = someSelected
    }
  }, [someSelected])
  return (
    <input
      ref={ref}
      type="checkbox"
      aria-label="选择全部资产"
      checked={allSelected}
      disabled={items.length === 0}
      onChange={onToggleAll}
      className="size-4 cursor-pointer accent-slate-900 disabled:cursor-not-allowed"
    />
  )
}

interface AssetTableProps {
  items: readonly AssetOut[]
  dimension: AssetDimension
  canWrite: boolean
  selectedIds: ReadonlySet<string>
  onToggleRow: (assetId: string) => void
  onToggleAll: () => void
  onOpen: (asset: AssetOut) => void
  onEdit: (asset: AssetOut) => void
  onDelete: (asset: AssetOut) => void
}

export function AssetTable({
  items,
  dimension,
  canWrite,
  selectedIds,
  onToggleRow,
  onToggleAll,
  onOpen,
  onEdit,
  onDelete,
}: AssetTableProps) {
  const identifierColumn: Record<AssetDimension, string> = {
    root_domain: '根域名',
    subdomain: '子域名',
    ip: 'IP / 网段',
    app: '应用',
    service: '服务地址',
    api: '接口路由',
  }
  const secondaryColumn =
    dimension === 'service'
      ? '端口'
      : dimension === 'api'
        ? '所属主机'
        : '主机'
  const tertiaryColumn =
    dimension === 'ip' ? '端口 / 标签' : dimension === 'service' ? '协议 / 技术栈' : '技术栈 / 标签'

  const columns: ColumnDef[] = [
    {
      key: 'identifier',
      label: identifierColumn[dimension],
      className: 'min-w-[220px]',
      render: (asset) => (
        <div className="min-w-0">
          <span
            className="block max-w-[280px] truncate font-mono text-[13px] font-medium text-slate-900"
            title={asset.identifier}
          >
            {asset.identifier}
          </span>
          <span className="mt-1 block text-[12px] font-normal text-slate-500">
            {assetTypeLabel(asset.asset_type)}
          </span>
        </div>
      ),
    },
    {
      key: 'secondary',
      label: secondaryColumn,
      className: 'w-[150px]',
      render: (asset) =>
        dimension === 'service' ? (
          <span className="font-mono text-[13px] text-slate-700">
            {asset.port ?? '—'}
          </span>
        ) : (
          <span
            className="block max-w-[150px] truncate font-mono text-[13px] text-slate-600"
            title={asset.normalized_host}
          >
            {asset.normalized_host || '—'}
          </span>
        ),
    },
    {
      key: 'tertiary',
      label: tertiaryColumn,
      className: 'min-w-[180px]',
      render: (asset) =>
        dimension === 'ip' ? (
          <div className="flex flex-wrap items-center gap-1">
            <Chip mono>{asset.port ?? '—'}</Chip>
            {asset.tags.slice(0, 2).map((tag) => (
              <Chip key={tag}>{tag}</Chip>
            ))}
          </div>
        ) : (
          <TechAndTags asset={asset} />
        ),
    },
    {
      key: 'risk',
      label: '风险',
      className: 'w-[84px]',
      render: (asset) => <RiskCell score={asset.risk_score} />,
    },
    {
      key: 'source',
      label: '来源',
      className: 'w-[112px]',
      render: (asset) => (
        <Chip>{assetSourceLabel(asset.source)}</Chip>
      ),
    },
  ]

  const columnCount = columns.length + 1 + (canWrite ? 1 : 0)

  return (
    <div className="overflow-x-auto">
      <table className={cn(tableClass, 'min-w-[1080px]')}>
        <thead>
          <tr className={tableHeadRowClass}>
            {canWrite ? (
              <th className={cn(tableHeadCellClass, 'w-10 px-4')}>
                <SelectAllCheckbox
                  items={items}
                  selectedIds={selectedIds}
                  onToggleAll={onToggleAll}
                />
              </th>
            ) : null}
            {columns.map((column) => (
              <th key={column.key} className={cn(tableHeadCellClass, column.className)}>
                {column.label}
              </th>
            ))}
            <th className={cn(tableHeadCellClass, 'w-[190px] text-right')}>操作</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-slate-100">
          {items.length === 0 ? (
            <tr>
              <td
                colSpan={columnCount}
                className="px-4 py-14 text-center text-[13px] text-slate-500"
              >
                当前「{assetDimensionLabel(dimension)}」维度暂无资产
              </td>
            </tr>
          ) : (
            items.map((asset) => (
              <tr
                key={asset.id}
                data-testid="asset-row"
                onClick={() => onOpen(asset)}
                className={cn(tableBodyRowClass, 'cursor-pointer')}
              >
                {canWrite ? (
                  <td
                    className={cn(tableCellClass, 'w-10 px-4')}
                    onClick={(event) => event.stopPropagation()}
                  >
                    <input
                      type="checkbox"
                      aria-label={`选择资产 ${asset.identifier}`}
                      checked={selectedIds.has(asset.id)}
                      onChange={() => onToggleRow(asset.id)}
                      className="size-4 cursor-pointer accent-slate-900"
                    />
                  </td>
                ) : null}
                {columns.map((column) => (
                  <td key={column.key} className={cn(tableCellClass, column.className)}>
                    {column.render(asset)}
                  </td>
                ))}
                <td
                  className={cn(tableCellClass, 'w-[190px] text-right whitespace-nowrap')}
                  onClick={(event) => event.stopPropagation()}
                >
                  <div className="flex items-center justify-end gap-0.5">
                    {canWrite ? (
                      <button
                        type="button"
                        aria-label={`编辑 ${asset.identifier}`}
                        title="编辑资产"
                        onClick={() => onEdit(asset)}
                        className={TEXT_ACTION}
                      >
                        <Pencil className="size-3.5" aria-hidden="true" />
                        编辑
                      </button>
                    ) : null}
                    <button
                      type="button"
                      aria-label={`下钻 ${asset.identifier}`}
                      title="查看资产画像与关联漏洞"
                      onClick={() => onOpen(asset)}
                      className={TEXT_ACTION}
                    >
                      <CornerDownRight className="size-3.5" aria-hidden="true" />
                      下钻
                    </button>
                    {canWrite ? (
                      <button
                        type="button"
                        aria-label={`删除 ${asset.identifier}`}
                        title="删除资产"
                        onClick={() => onDelete(asset)}
                        className="inline-flex size-7 items-center justify-center rounded-md text-slate-500 transition-colors duration-150 hover:bg-red-50 hover:text-red-600"
                      >
                        <Trash2 className="size-3.5" aria-hidden="true" />
                      </button>
                    ) : null}
                  </div>
                </td>
              </tr>
            ))
          )}
        </tbody>
      </table>
    </div>
  )
}
