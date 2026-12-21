/**
 * Offline Monaco Editor wrapper.
 *
 * The editor core, YAML/JSON language support and web workers are bundled by
 * Vite (no CDN / jsDelivr loader), so the workbench stays fully functional in
 * air-gapped networks. Imported only from lazily-loaded feature chunks.
 */
import { useEffect, useRef } from 'react'
import * as monaco from 'monaco-editor/editor/editor.api.js'
import 'monaco-editor/languages/definitions/yaml/register.js'
import 'monaco-editor/languages/definitions/markdown/register.js'
import 'monaco-editor/language/json/monaco.contribution.js'
import EditorWorker from 'monaco-editor/editor/editor.worker.js?worker'
import JsonWorker from 'monaco-editor/language/json/json.worker.js?worker'

interface MonacoEnvironmentConfig {
  getWorker: (workerId: string, label: string) => Worker
}

declare global {
  interface Window {
    MonacoEnvironment?: MonacoEnvironmentConfig
  }
}

if (typeof window !== 'undefined' && window.MonacoEnvironment === undefined) {
  window.MonacoEnvironment = {
    getWorker: (_workerId: string, label: string): Worker => {
      if (label === 'json') {
        return new JsonWorker()
      }
      return new EditorWorker()
    },
  }
}

export interface MonacoEditorProps {
  value: string
  language: string
  theme: string
  height?: string
  className?: string
  onChange?: (value: string) => void
  options?: monaco.editor.IStandaloneEditorConstructionOptions
}

export function MonacoEditor({
  value,
  language,
  theme,
  height = '100%',
  className,
  onChange,
  options,
}: MonacoEditorProps) {
  const containerRef = useRef<HTMLDivElement | null>(null)
  const editorRef = useRef<monaco.editor.IStandaloneCodeEditor | null>(null)
  const onChangeRef = useRef(onChange)
  const applyingValueRef = useRef(false)
  onChangeRef.current = onChange

  // Create the editor once per mount; subsequent props are applied below.
  useEffect(() => {
    const container = containerRef.current
    if (container === null) {
      return
    }
    const editor = monaco.editor.create(container, {
      value,
      language,
      theme,
      automaticLayout: true,
      ...options,
    })
    editorRef.current = editor
    const subscription = editor.onDidChangeModelContent(() => {
      if (!applyingValueRef.current) {
        onChangeRef.current?.(editor.getValue())
      }
    })
    return () => {
      subscription.dispose()
      editor.dispose()
      editorRef.current = null
    }
    // Initial construction only: value/language/theme/options are synchronised
    // by the effects below.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  useEffect(() => {
    const editor = editorRef.current
    if (editor === null) {
      return
    }
    if (editor.getValue() !== value) {
      applyingValueRef.current = true
      editor.setValue(value)
      applyingValueRef.current = false
    }
  }, [value])

  useEffect(() => {
    const model = editorRef.current?.getModel()
    if (model !== null && model !== undefined) {
      monaco.editor.setModelLanguage(model, language)
    }
  }, [language])

  useEffect(() => {
    monaco.editor.setTheme(theme)
  }, [theme])

  useEffect(() => {
    editorRef.current?.updateOptions(options ?? {})
  }, [options])

  return <div ref={containerRef} className={className} style={{ height, width: '100%' }} />
}
