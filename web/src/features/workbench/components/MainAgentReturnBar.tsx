import { MessageSquare } from 'lucide-react'

interface MainAgentReturnBarProps {
  label: string
  onReturn: () => void
}

export function MainAgentReturnBar({ label, onReturn }: MainAgentReturnBarProps) {
  return (
    <div
      data-testid="main-agent-return-bar"
      className="flex shrink-0 items-center justify-between gap-3 border-b border-slate-200/70 px-4 py-2"
    >
      <span className="min-w-0 truncate text-[12px] text-slate-600">{label}</span>
      <button
        type="button"
        data-testid="go-main-agent-button"
        onClick={onReturn}
        className="inline-flex shrink-0 items-center gap-1.5 rounded-md border border-slate-200 bg-white px-2 py-1 text-[12px] font-medium text-slate-700 transition-colors duration-150 hover:bg-slate-50 hover:text-slate-900"
      >
        <MessageSquare className="size-3.5" aria-hidden="true" />
        去主 Agent 干预
      </button>
    </div>
  )
}
