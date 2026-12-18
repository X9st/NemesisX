import { useId } from 'react'
import { Plus, Trash2 } from 'lucide-react'

import { Button } from '@/components/ui/Button'
import { Input } from '@/components/ui/Field'

export interface KeyValueRow {
  id: string
  key: string
  value: string
}

export interface KeyValueSuggestion {
  label: string
  key: string
  value: string
}

let rowSequence = 0

export function createKeyValueRow(key = '', value = ''): KeyValueRow {
  rowSequence += 1
  return { id: `kv-row-${rowSequence}`, key, value }
}

export function keyValueRowsToRecord(rows: readonly KeyValueRow[]): Record<string, string> {
  const record: Record<string, string> = {}
  for (const row of rows) {
    const key = row.key.trim()
    if (key) {
      record[key] = row.value.trim()
    }
  }
  return record
}

interface KeyValueEditorProps {
  rows: readonly KeyValueRow[]
  onChange: (rows: KeyValueRow[]) => void
  keyPlaceholder?: string
  valuePlaceholder?: string
  addLabel?: string
  keySuggestions?: readonly string[]
  suggestions?: readonly KeyValueSuggestion[]
  disabled?: boolean
  emptyText?: string
}

/** Friendly key/value pair editor replacing hand-written `key=value` textareas. */
export function KeyValueEditor({
  rows,
  onChange,
  keyPlaceholder = '例如：pool',
  valuePlaceholder = '例如：default',
  addLabel = '添加一项',
  keySuggestions = [],
  suggestions = [],
  disabled = false,
  emptyText = '暂无条件，点击下方按钮添加。',
}: KeyValueEditorProps) {
  const listId = `kv-keys-${useId().replace(/[^a-zA-Z0-9_-]/g, '')}`

  const updateRow = (id: string, patch: Partial<Pick<KeyValueRow, 'key' | 'value'>>): void => {
    onChange(rows.map((row) => (row.id === id ? { ...row, ...patch } : row)))
  }

  const removeRow = (id: string): void => {
    onChange(rows.filter((row) => row.id !== id))
  }

  const addEmptyRow = (): void => {
    onChange([...rows, createKeyValueRow()])
  }

  const addSuggestion = (suggestion: KeyValueSuggestion): void => {
    const nonEmpty = rows.filter((row) => row.key.trim() !== '' || row.value.trim() !== '')
    const exists = nonEmpty.some(
      (row) => row.key.trim() === suggestion.key && row.value.trim() === suggestion.value,
    )
    if (exists) {
      return
    }
    onChange([...nonEmpty, createKeyValueRow(suggestion.key, suggestion.value)])
  }

  const pendingSuggestions = suggestions.filter((suggestion) => {
    const exists = rows.some(
      (row) =>
        row.key.trim() === suggestion.key && row.value.trim() === suggestion.value,
    )
    return !exists
  })

  return (
    <div className="flex flex-col gap-2">
      {rows.length === 0 ? (
        <p className="rounded-md border border-dashed border-line px-3 py-2 text-[11px] text-ink-subtle">
          {emptyText}
        </p>
      ) : (
        <div className="flex flex-col gap-1.5">
          {rows.map((row, index) => (
            <div key={row.id} className="flex items-center gap-1.5">
              <Input
                aria-label={`第 ${index + 1} 行键`}
                value={row.key}
                list={keySuggestions.length > 0 ? listId : undefined}
                onChange={(event) => updateRow(row.id, { key: event.target.value })}
                placeholder={keyPlaceholder}
                disabled={disabled}
                className="font-mono"
              />
              <span className="shrink-0 text-ink-subtle" aria-hidden="true">
                =
              </span>
              <Input
                aria-label={`第 ${index + 1} 行值`}
                value={row.value}
                onChange={(event) => updateRow(row.id, { value: event.target.value })}
                placeholder={valuePlaceholder}
                disabled={disabled}
                className="font-mono"
              />
              <button
                type="button"
                onClick={() => removeRow(row.id)}
                disabled={disabled}
                aria-label={`删除第 ${index + 1} 行`}
                className="flex size-8 shrink-0 items-center justify-center rounded-md text-ink-subtle transition-colors duration-150 hover:bg-panel-raised hover:text-danger disabled:opacity-40"
              >
                <Trash2 className="size-3.5" aria-hidden="true" />
              </button>
            </div>
          ))}
        </div>
      )}
      {keySuggestions.length > 0 ? (
        <datalist id={listId}>
          {keySuggestions.map((key) => (
            <option key={key} value={key} />
          ))}
        </datalist>
      ) : null}
      {pendingSuggestions.length > 0 ? (
        <div className="flex flex-wrap items-center gap-1.5">
          <span className="text-[11px] text-ink-subtle">常用标签：</span>
          {pendingSuggestions.map((suggestion) => (
            <button
              key={`${suggestion.key}=${suggestion.value}`}
              type="button"
              disabled={disabled}
              onClick={() => addSuggestion(suggestion)}
              className="rounded border border-line bg-canvas px-1.5 py-0.5 font-mono text-[10px] text-ink-muted transition-colors duration-150 hover:border-line-strong hover:text-ink disabled:opacity-40"
            >
              + {suggestion.label}
            </button>
          ))}
        </div>
      ) : null}
      <Button
        type="button"
        size="sm"
        variant="ghost"
        disabled={disabled}
        icon={<Plus className="size-3" aria-hidden="true" />}
        onClick={addEmptyRow}
        className="self-start"
      >
        {addLabel}
      </Button>
    </div>
  )
}
