import { apiFetch } from '@/api/http'
import type { AssetCreate, AssetOut, AssetQueryData, AssetQueryRequest } from '@/api/types'

export function queryAssets(workspaceId: string, body: AssetQueryRequest): Promise<AssetQueryData> {
  return apiFetch<AssetQueryData>(`/workspaces/${workspaceId}/assets/query`, {
    method: 'POST',
    body,
  })
}

export function createAsset(workspaceId: string, body: AssetCreate): Promise<AssetOut> {
  return apiFetch<AssetOut>(`/workspaces/${workspaceId}/assets`, { method: 'POST', body })
}

export function getAsset(assetId: string): Promise<AssetOut> {
  return apiFetch<AssetOut>(`/assets/${assetId}`)
}
