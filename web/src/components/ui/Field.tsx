import type { ComponentPropsWithRef, ReactNode } from 'react'

import { cn } from '@/components/ui/cn'

export const inputClass =
  'h-10 w-full rounded-md border border-line bg-canvas px-3 text-sm text-ink transition-colors duration-150 placeholder:text-ink-subtle hover:border-line-strong focus:border-accent focus:outline-none disabled:cursor-not-allowed disabled:opacity-50'

export const textareaClass =
  'w-full rounded-md border border-line bg-canvas px-3 py-2 font-mono text-sm leading-relaxed text-ink transition-colors duration-150 placeholder:text-ink-subtle hover:border-line-strong focus:border-accent focus:outline-none disabled:cursor-not-allowed disabled:opacity-50'

export const selectClass =
  'h-10 w-full rounded-md border border-line bg-canvas px-3 text-sm text-ink transition-colors duration-150 hover:border-line-strong focus:border-accent focus:outline-none disabled:cursor-not-allowed disabled:opacity-50'

interface FieldProps {
  label: string
  htmlFor?: string
  error?: string | null
  hint?: string
  children: ReactNode
  className?: string
}

export function Field({ label, htmlFor, error, hint, children, className }: FieldProps) {
  return (
    <div className={cn('flex flex-col gap-1.5', className)}>
      <label htmlFor={htmlFor} className="text-xs font-medium text-ink">
        {label}
      </label>
      {children}
      {error ? (
        <p role="alert" className="text-[13px] text-danger">
          {error}
        </p>
      ) : hint ? (
        <p className="text-[13px] text-ink-subtle">{hint}</p>
      ) : null}
    </div>
  )
}

export function Input({ className, ...rest }: ComponentPropsWithRef<'input'>) {
  return <input className={cn(inputClass, className)} {...rest} />
}

export function Textarea({ className, ...rest }: ComponentPropsWithRef<'textarea'>) {
  return <textarea className={cn(textareaClass, className)} {...rest} />
}

export function Select({ className, children, ...rest }: ComponentPropsWithRef<'select'>) {
  return (
    <select className={cn(selectClass, className)} {...rest}>
      {children}
    </select>
  )
}
