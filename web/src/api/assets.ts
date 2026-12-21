import { apiFetch } from '@/api/http'
import type {
  AssetBulkDeleteOut,
  AssetBulkDeleteRequest,
  AssetCreate,
  AssetDimension,
  AssetDimensionsOut,
  AssetOut,
  AssetQueryData,
  AssetQueryRequest,
  AssetUpdate,
} from '@/api/types'

export function queryAssets(workspaceId: string, body: AssetQueryRequest): Promise<AssetQueryData> {
  return apiFetch<AssetQueryData>(`/workspaces/${workspaceId}/assets/query`, {
    method: 'POST',
    body,
  })
}

export function queryAssetDimensions(
  workspaceId: string,
): Promise<AssetDimensionsOut> {
  return apiFetch<AssetDimensionsOut>(`/workspaces/${workspaceId}/assets/dimensions`)
}

export type { AssetDimension }

export function createAsset(workspaceId: string, body: AssetCreate): Promise<AssetOut> {
  return apiFetch<AssetOut>(`/workspaces/${workspaceId}/assets`, { method: 'POST', body })
}

export function getAsset(workspaceId: string, assetId: string): Promise<AssetOut> {
  return apiFetch<AssetOut>(`/workspaces/${workspaceId}/assets/${assetId}`)
}

export function updateAsset(
  workspaceId: string,
  assetId: string,
  body: AssetUpdate,
): Promise<AssetOut> {
  return apiFetch<AssetOut>(`/workspaces/${workspaceId}/assets/${assetId}`, {
    method: 'PATCH',
    body,
  })
}

export function deleteAsset(workspaceId: string, assetId: string): Promise<void> {
  return apiFetch<void>(`/workspaces/${workspaceId}/assets/${assetId}`, { method: 'DELETE' })
}

export function bulkDeleteAssets(
  workspaceId: string,
  body: AssetBulkDeleteRequest,
): Promise<AssetBulkDeleteOut> {
  return apiFetch<AssetBulkDeleteOut>(`/workspaces/${workspaceId}/assets/bulk-delete`, {
    method: 'POST',
    body,
  })
}
