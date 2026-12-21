import type { ComponentPropsWithRef, ReactNode } from 'react'

import { cn } from '@/components/ui/cn'

export const inputClass =
  'h-10 w-full rounded-lg border border-slate-200 bg-white px-3 text-[13px] font-normal text-slate-900 transition-colors duration-150 placeholder:text-slate-400 hover:border-slate-300 focus:border-slate-400 focus:outline-none disabled:cursor-not-allowed disabled:bg-slate-50 disabled:opacity-60'

export const textareaClass =
  'w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-[13px] leading-relaxed font-normal text-slate-900 transition-colors duration-150 placeholder:text-slate-400 hover:border-slate-300 focus:border-slate-400 focus:outline-none disabled:cursor-not-allowed disabled:bg-slate-50 disabled:opacity-60'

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
      <label htmlFor={htmlFor} className="text-[12px] font-medium text-slate-600">
        {label}
      </label>
      {children}
      {error ? (
        <p role="alert" className="text-[12px] text-red-600">
          {error}
        </p>
      ) : hint ? (
        <p className="text-[12px] leading-relaxed text-slate-500">{hint}</p>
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

export { Select } from '@/components/ui/Select'
