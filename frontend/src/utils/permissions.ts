import type { Operator } from '@/types/api'

export type OperatorRole = Operator['role']

/** Mirror of backend require_write_role: operator, admin, or isolated admin_demo. Backend remains authoritative. */
export function canWrite(operator: Operator | null | undefined): boolean {
  return (
    operator?.role === 'admin' ||
    operator?.role === 'operator' ||
    operator?.role === 'admin_demo'
  )
}

/** Mirror of backend require_admin: true owner/admin only (never admin_demo). */
export function isAdmin(operator: Operator | null | undefined): boolean {
  return operator?.role === 'admin'
}

/** True when authenticated inside an isolated Admin Demo evaluation workspace. */
export function isAdminDemo(operator: Operator | null | undefined): boolean {
  return operator?.role === 'admin_demo'
}

/** Mirror of backend require_safe_chaos_access: admin, operator, demo, or admin_demo. */
export function canRunChaos(operator: Operator | null | undefined): boolean {
  return (
    operator?.role === 'admin' ||
    operator?.role === 'operator' ||
    operator?.role === 'demo' ||
    operator?.role === 'admin_demo'
  )
}

/** Mirror of backend /intelligence/correlations/analyze access. */
export function canRunCorrelationScan(operator: Operator | null | undefined): boolean {
  return canRunChaos(operator)
}

/** Mirror of backend /auth/me/preferences (evaluation accounts cannot modify persistent profile settings). */
export function canEditProfile(operator: Operator | null | undefined): boolean {
  return Boolean(operator && operator.role !== 'demo' && operator.role !== 'admin_demo')
}

export function isReadOnly(operator: Operator | null | undefined): boolean {
  return !canWrite(operator)
}

export function roleLabel(role: OperatorRole | undefined): string {
  switch (role) {
    case 'admin':
      return 'Administrator'
    case 'admin_demo':
      return 'Admin Demo'
    case 'operator':
      return 'Operator'
    case 'demo':
      return 'Demo'
    case 'viewer':
      return 'Viewer'
    default:
      return 'Guest'
  }
}

export function roleBadgeText(role: OperatorRole | undefined): string {
  if (role === 'admin_demo') return 'ADMIN DEMO'
  return role || 'guest'
}

export const WRITE_ROLE_TOOLTIP = 'Read-only access. Requires Operator, Admin Demo, or Administrator role.'
export const ADMIN_ROLE_TOOLTIP = 'Restricted action. Requires Administrator role.'
export const CHAOS_VIEWER_MESSAGE =
  'Simulation and Chaos Lab scenarios require Demo, Admin Demo, Operator, or Administrator access.'
