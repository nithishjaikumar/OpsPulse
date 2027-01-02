import type { Operator } from '@/types/api'

export type OperatorRole = Operator['role']

/** Mirror of backend require_write_role: operator or admin. Backend remains authoritative. */
export function canWrite(operator: Operator | null | undefined): boolean {
  return operator?.role === 'admin' || operator?.role === 'operator'
}

/** Mirror of backend require_admin: admin only. */
export function isAdmin(operator: Operator | null | undefined): boolean {
  return operator?.role === 'admin'
}

/** Mirror of backend require_safe_chaos_access: admin, operator, or demo (bounded subset). */
export function canRunChaos(operator: Operator | null | undefined): boolean {
  return operator?.role === 'admin' || operator?.role === 'operator' || operator?.role === 'demo'
}

/** Mirror of backend /intelligence/correlations/analyze access. */
export function canRunCorrelationScan(operator: Operator | null | undefined): boolean {
  return operator?.role === 'admin' || operator?.role === 'operator' || operator?.role === 'demo'
}

/** Mirror of backend /auth/me/preferences (demo accounts are read-only for profile settings). */
export function canEditProfile(operator: Operator | null | undefined): boolean {
  return Boolean(operator && operator.role !== 'demo')
}

export function isReadOnly(operator: Operator | null | undefined): boolean {
  return !canWrite(operator)
}

export function roleLabel(role: OperatorRole | undefined): string {
  switch (role) {
    case 'admin':
      return 'Administrator'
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

export const WRITE_ROLE_TOOLTIP = 'Read-only access. Requires Operator or Administrator role.'
export const ADMIN_ROLE_TOOLTIP = 'Restricted action. Requires Administrator role.'
export const CHAOS_VIEWER_MESSAGE =
  'Simulation and Chaos Lab scenarios require Demo, Operator, or Administrator access.'
