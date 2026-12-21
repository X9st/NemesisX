import { describe, expect, it } from 'vitest'

import type { AssetOut } from '@/api/types'
import {
  classifyAssetDimension,
  defaultAssetDimension,
} from '@/features/assets/assetDimensions'

function baseAsset(overrides: Partial<AssetOut>): AssetOut {
  return {
    id: 'asset-1',
    workspace_id: 'ws-1',
    asset_type: 'DOMAIN',
    identifier: 'example.com',
    normalized_host: 'example.com',
    port: null,
    tech_stack: [],
    tags: [],
    custom_attrs: {},
    source: 'MANUAL',
    external_ref_id: null,
    risk_score: 0,
    last_seen_at: null,
    created_at: '2025-01-01T00:00:00Z',
    updated_at: '2025-01-01T00:00:00Z',
    ...overrides,
  }
}

describe('assetDimensions 资产维度映射', () => {
  it('按现有资产类型归类根域名、子域名、IP、应用、服务与接口', () => {
    expect(classifyAssetDimension(baseAsset({}))).toBe('root_domain')
    expect(
      classifyAssetDimension(baseAsset({ identifier: 'api.example.com', normalized_host: 'api.example.com' })),
    ).toBe('subdomain')
    expect(classifyAssetDimension(baseAsset({ asset_type: 'IP', normalized_host: '10.0.0.1' }))).toBe('ip')
    expect(classifyAssetDimension(baseAsset({ asset_type: 'WEB_APP' }))).toBe('app')
    expect(
      classifyAssetDimension(baseAsset({ identifier: 'https://svc.example.com:8443', port: 8443 })),
    ).toBe('service')
    expect(classifyAssetDimension(baseAsset({ asset_type: 'API_ENDPOINT' }))).toBe('api')
  })

  it('优先使用后端维度标记，并默认选中首个有资产的维度', () => {
    expect(
      classifyAssetDimension(baseAsset({ custom_attrs: { dimension: 'service' } })),
    ).toBe('service')
    expect(defaultAssetDimension({ root_domain: 0, app: 2 })).toBe('app')
    expect(defaultAssetDimension(null)).toBe('root_domain')
  })
})
