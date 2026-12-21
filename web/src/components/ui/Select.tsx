import {
  Children,
  isValidElement,
  useEffect,
  useId,
  useRef,
  useState,
  type KeyboardEvent,
  type ReactNode,
} from 'react'
import { createPortal } from 'react-dom'
import { Check, ChevronDown } from 'lucide-react'

import { cn } from '@/components/ui/cn'

interface OptionElementProps {
  value?: string | number
  disabled?: boolean
  children?: ReactNode
}

export interface SelectOption {
  value: string
  label: string
  disabled: boolean
}

export interface SelectChangeEvent {
  target: { value: string }
}

interface SelectProps {
  id?: string
  className?: string
  value?: string | number
  onChange?: (event: SelectChangeEvent) => void
  disabled?: boolean
  children?: ReactNode
  'aria-label'?: string
  placeholder?: string
  title?: string
}

function collectOptions(children: ReactNode): SelectOption[] {
  const result: SelectOption[] = []
  Children.forEach(children, (child) => {
    if (Array.isArray(child)) {
      result.push(...collectOptions(child))
      return
    }
    if (!isValidElement<OptionElementProps>(child)) {
      return
    }
    if (child.type === 'option') {
      const { value, disabled, children: label } = child.props
      const text =
        typeof label === 'string' || typeof label === 'number'
          ? String(label)
          : Children.toArray(label)
              .map((item) => (typeof item === 'string' || typeof item === 'number' ? String(item) : ''))
              .join('')
      result.push({
        value: value === undefined ? text : String(value),
        label: text,
        disabled: Boolean(disabled),
      })
      return
    }
    // Flatten fragments / wrappers that only contain option children.
    if (isValidElement<{ children?: ReactNode }>(child) && child.props.children) {
      result.push(...collectOptions(child.props.children))
    }
  })
  return result
}

/** Themeable accessible dropdown that replaces native <select> everywhere. */
export function Select({
  id,
  className,
  value,
  onChange,
  disabled = false,
  children,
  'aria-label': ariaLabel,
  placeholder = '请选择',
  title,
}: SelectProps) {
  const generatedId = useId()
  const buttonId = id ?? generatedId
  const listboxId = `${buttonId}-listbox`
  const [open, setOpen] = useState(false)
  const [activeIndex, setActiveIndex] = useState(0)
  const [menuPosition, setMenuPosition] = useState<{
    top: number
    left: number
    width: number
  } | null>(null)
  const rootRef = useRef<HTMLDivElement>(null)
  const menuRef = useRef<HTMLDivElement>(null)
  const buttonRef = useRef<HTMLButtonElement>(null)
  const options = collectOptions(children)
  const selectedValue = value === undefined ? '' : String(value)
  const selected = options.find((option) => option.value === selectedValue)
  const selectedIndex = Math.max(
    0,
    options.findIndex((option) => option.value === selectedValue),
  )

  useEffect(() => {
    if (!open) {
      return
    }
    const positionMenu = (): void => {
      const rect = buttonRef.current?.getBoundingClientRect()
      if (!rect) {
        return
      }
      const width = Math.max(rect.width, 144)
      const left = Math.max(8, Math.min(rect.left, window.innerWidth - width - 8))
      setMenuPosition({ top: rect.bottom + 6, left, width })
    }
    positionMenu()
    const onMouseDown = (event: MouseEvent): void => {
      const target = event.target as Node
      if (rootRef.current?.contains(target) || menuRef.current?.contains(target)) {
        return
      }
      setOpen(false)
    }
    window.addEventListener('resize', positionMenu)
    window.addEventListener('scroll', positionMenu, true)
    document.addEventListener('mousedown', onMouseDown)
    return () => {
      window.removeEventListener('resize', positionMenu)
      window.removeEventListener('scroll', positionMenu, true)
      document.removeEventListener('mousedown', onMouseDown)
    }
  }, [open])

  useEffect(() => {
    if (disabled) {
      setOpen(false)
    }
  }, [disabled])

  const openMenu = (): void => {
    if (disabled) {
      return
    }
    const rect = buttonRef.current?.getBoundingClientRect()
    if (rect) {
      const width = Math.max(rect.width, 144)
      setMenuPosition({
        top: rect.bottom + 6,
        left: Math.max(8, Math.min(rect.left, window.innerWidth - width - 8)),
        width,
      })
    }
    setActiveIndex(selectedIndex)
    setOpen(true)
  }

  const choose = (option: SelectOption): void => {
    if (option.disabled) {
      return
    }
    onChange?.({ target: { value: option.value } })
    setOpen(false)
    buttonRef.current?.focus()
  }

  const onKeyDown = (event: KeyboardEvent<HTMLButtonElement>): void => {
    if (disabled) {
      return
    }
    if (!open) {
      if (['ArrowDown', 'ArrowUp', 'Enter', ' '].includes(event.key)) {
        event.preventDefault()
        openMenu()
      }
      return
    }
    if (event.key === 'Escape') {
      event.preventDefault()
      setOpen(false)
      return
    }
    if (event.key === 'ArrowDown') {
      event.preventDefault()
      setActiveIndex((index) => Math.min(options.length - 1, index + 1))
      return
    }
    if (event.key === 'ArrowUp') {
      event.preventDefault()
      setActiveIndex((index) => Math.max(0, index - 1))
      return
    }
    if (event.key === 'Home') {
      event.preventDefault()
      setActiveIndex(0)
      return
    }
    if (event.key === 'End') {
      event.preventDefault()
      setActiveIndex(Math.max(0, options.length - 1))
      return
    }
    if (event.key === 'Enter' || event.key === ' ') {
      event.preventDefault()
      const option = options[activeIndex]
      if (option) {
        choose(option)
      }
    }
  }

  return (
    <div ref={rootRef} className={cn('relative w-full', className)}>
      <button
        ref={buttonRef}
        id={buttonId}
        type="button"
        role="combobox"
        aria-label={ariaLabel}
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-controls={open ? listboxId : undefined}
        disabled={disabled}
        title={title}
        onClick={() => {
          if (open) {
            setOpen(false)
          } else {
            openMenu()
          }
        }}
        onKeyDown={onKeyDown}
        className={cn(
          'flex h-9 w-full items-center justify-between gap-2 rounded-lg border border-slate-200 bg-white px-3 text-left text-[13px] font-normal text-slate-900 transition-colors duration-150 hover:border-slate-300 focus:border-slate-400 focus:outline-none disabled:cursor-not-allowed disabled:bg-slate-50 disabled:text-slate-400',
          open && 'border-slate-400',
        )}
      >
        <span className={cn('min-w-0 flex-1 truncate', !selected && 'text-slate-500')}>
          {selected ? selected.label : placeholder}
        </span>
        <ChevronDown
          className={cn(
            'size-3.5 shrink-0 text-slate-500 transition-transform duration-150',
            open && 'rotate-180',
          )}
          aria-hidden="true"
        />
      </button>

      {open && menuPosition
        ? createPortal(
            <div
              ref={menuRef}
              id={listboxId}
              role="listbox"
              aria-label={ariaLabel}
              style={{
                position: 'fixed',
                top: menuPosition.top,
                left: menuPosition.left,
                width: menuPosition.width,
              }}
              className="z-[120] max-h-64 overflow-y-auto rounded-xl border border-slate-200 bg-white p-1 shadow-[0_16px_40px_-16px_rgba(15,23,42,0.28)]"
            >
          {options.length === 0 ? (
            <p className="px-2.5 py-2 text-[12px] text-slate-500">暂无可选项</p>
          ) : (
            options.map((option, index) => {
              const isSelected = option.value === selectedValue
              return (
                <button
                  key={`${option.value}-${index}`}
                  type="button"
                  role="option"
                  aria-selected={isSelected}
                  disabled={option.disabled}
                  onMouseEnter={() => setActiveIndex(index)}
                  onClick={() => choose(option)}
                  className={cn(
                    'flex w-full items-center justify-between gap-2 rounded-lg px-2.5 py-2 text-left text-[13px] transition-colors duration-100 disabled:cursor-not-allowed disabled:opacity-40',
                    isSelected
                      ? 'bg-slate-100 font-medium text-slate-900'
                      : index === activeIndex
                        ? 'bg-slate-50 text-slate-900'
                        : 'text-slate-700 hover:bg-slate-50',
                  )}
                >
                  <span className="min-w-0 flex-1 truncate">{option.label}</span>
                  {isSelected ? (
                    <Check className="size-3.5 shrink-0 text-slate-900" aria-hidden="true" />
                  ) : null}
                </button>
              )
            })
          )}
            </div>,
            document.body,
          )
        : null}
    </div>
  )
}
