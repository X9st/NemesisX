import { cn } from '@/components/ui/cn'

interface SwitchProps {
  checked: boolean
  onChange: (checked: boolean) => void
  label: string
  disabled?: boolean
  title?: string
}

/** Accessible on/off switch used for enable toggles (skills, MCP, tools). */
export function Switch({ checked, onChange, label, disabled = false, title }: SwitchProps) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={label}
      title={title ?? label}
      disabled={disabled}
      onClick={() => onChange(!checked)}
      className={cn(
        'relative inline-flex h-6 w-11 shrink-0 items-center rounded-full border transition-colors duration-150 disabled:cursor-not-allowed disabled:opacity-45',
        checked ? 'border-accent bg-accent/80' : 'border-line-strong bg-panel-raised',
      )}
    >
      <span
        aria-hidden="true"
        className={cn(
          'inline-block size-4 transform rounded-full shadow-sm transition-transform duration-150',
          checked ? 'translate-x-5 bg-accent-ink' : 'translate-x-1 bg-ink-subtle',
        )}
      />
    </button>
  )
}
