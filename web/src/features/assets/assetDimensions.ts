import {
  AppWindow,
  Braces,
  Globe,
  Server,
  ServerCog,
  Waypoints,
  type LucideIcon,
} from 'lucide-react'

import type { AssetDimension, AssetOut } from '@/api/types'

export interface AssetDimensionMeta {
  id: AssetDimension
  label: string
  description: string
  icon: LucideIcon
}

export const ASSET_DIMENSION_META: readonly AssetDimensionMeta[] = [
  {
    id: 'root_domain',
    label: '根域名',
    description: '主域名资产',
    icon: Globe,
  },
  {
    id: 'subdomain',
    label: '子域名',
    description: '子域名主机',
    icon: Waypoints,
  },
  {
    id: 'ip',
    label: 'IP',
    description: 'IP 地址与网段',
    icon: Server,
  },
  {
    id: 'app',
    label: '应用',
    description: 'Web 系统与指纹',
    icon: AppWindow,
  },
  {
    id: 'service',
    label: '服务',
    description: '端口与协议服务',
    icon: ServerCog,
  },
  {
    id: 'api',
    label: '接口',
    description: '提取到的 API 路由',
    icon: Braces,
  },
]

const VALID_DIMENSIONS = new Set(ASSET_DIMENSION_META.map((item) => item.id))

export function isAssetDimension(value: unknown): value is AssetDimension {
  return typeof value === 'string' && VALID_DIMENSIONS.has(value as AssetDimension)
}

export function assetDimensionLabel(dimension: AssetDimension): string {
  return (
    ASSET_DIMENSION_META.find((item) => item.id === dimension)?.label ?? dimension
  )
}

/** Frontend fallback mapping aligned with the backend classifier. */
export function classifyAssetDimension(asset: AssetOut): AssetDimension {
  const attrs = asset.custom_attrs ?? {}
  for (const key of ['dimension', 'asset_dimension', 'category']) {
    const raw = attrs[key]
    if (isAssetDimension(raw)) {
      return raw
    }
  }
  const type = String(asset.asset_type).toLowerCase()
  if (type === 'api_endpoint') {
    return 'api'
  }
  if (type === 'web_app' || type === 'git_repo') {
    return 'app'
  }
  if (type === 'ip' || type === 'cidr') {
    return 'ip'
  }
  if (type === 'domain') {
    if (asset.port !== null) {
      return 'service'
    }
    return asset.normalized_host.split('.').length >= 3 ? 'subdomain' : 'root_domain'
  }
  return 'app'
}

export function defaultAssetDimension(counts: Record<string, number> | null): AssetDimension {
  if (!counts) {
    return 'root_domain'
  }
  const firstWithAssets = ASSET_DIMENSION_META.find((item) => (counts[item.id] ?? 0) > 0)
  return firstWithAssets?.id ?? 'root_domain'
}
