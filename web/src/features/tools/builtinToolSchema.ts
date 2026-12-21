/** Structured view helpers for JSON Schema parameter definitions (no raw JSON dump). */

export interface SchemaFieldView {
  name: string
  type: string
  description: string
  required: boolean
  enumValues: string[]
  defaultValue: string | null
}

function asRecord(value: unknown): Record<string, unknown> | null {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : null
}

function typeLabel(prop: Record<string, unknown>): string {
  const rawType = prop.type
  if (Array.isArray(rawType)) {
    const parts = rawType.filter((item): item is string => typeof item === 'string')
    if (parts.length > 0) {
      return parts.join(' | ')
    }
  }
  if (typeof rawType === 'string') {
    if (rawType === 'array') {
      const items = asRecord(prop.items)
      const itemType = items && typeof items.type === 'string' ? items.type : null
      return itemType ? `array<${itemType}>` : 'array'
    }
    if (rawType === 'object' && asRecord(prop.properties)) {
      return 'object'
    }
    return rawType
  }
  if (asRecord(prop.properties)) {
    return 'object'
  }
  if (prop.items) {
    return 'array'
  }
  const unionKeys = ['anyOf', 'oneOf', 'allOf']
  if (unionKeys.some((key) => Array.isArray(prop[key]))) {
    return '组合类型'
  }
  return '未知类型'
}

function renderDefault(value: unknown): string {
  if (typeof value === 'string') {
    return value
  }
  if (typeof value === 'number' || typeof value === 'boolean') {
    return String(value)
  }
  return JSON.stringify(value) ?? ''
}

export function describeParameters(schema: Record<string, unknown>): {
  fields: SchemaFieldView[]
  hasAdditional: boolean
} {
  const properties = asRecord(schema.properties) ?? {}
  const requiredRaw = schema.required
  const required = new Set(
    Array.isArray(requiredRaw)
      ? requiredRaw.filter((item): item is string => typeof item === 'string')
      : [],
  )
  const fields = Object.entries(properties).map(([name, rawProp]) => {
    const prop = asRecord(rawProp) ?? {}
    const rawEnum = prop.enum
    const enumValues = Array.isArray(rawEnum) ? rawEnum.map((item) => String(item)) : []
    const description = typeof prop.description === 'string' ? prop.description : ''
    const defaultValue = prop.default === undefined ? null : renderDefault(prop.default)
    return {
      name,
      type: typeLabel(prop),
      description,
      required: required.has(name),
      enumValues,
      defaultValue,
    }
  })
  return { fields, hasAdditional: schema.additionalProperties === true }
}
