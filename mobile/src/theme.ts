import { Platform } from 'react-native';

export const colors = {
  bg: '#0B0D12',
  surface: '#141821',
  surfaceElevated: '#1A202C',
  surfaceMuted: '#10141C',
  border: '#252B3B',
  borderBright: '#333C52',

  textPrimary: '#F1F5F9',
  textSecondary: '#94A3B8',
  textMuted: '#64748B',

  cyan: '#22D3EE',       // Left Thumb
  cyanDim: '#0E3A47',
  amber: '#F59E0B',      // Right Thumb / Redo
  amberDim: '#3D290A',
  emerald: '#10B981',    // OK / Active
  emeraldDim: '#0B3529',
  rose: '#F43F5E',       // Mistakes / Sealed / Error
  roseDim: '#3E121D',
  violet: '#A78BFA',
} as const;

export const spacing = {
  xs: 4,
  sm: 8,
  md: 12,
  lg: 16,
  xl: 20,
  xxl: 24,
} as const;

export const radii = {
  sm: 6,
  md: 10,
  lg: 14,
  pill: 999,
} as const;

export const monoFont = Platform.OS === 'ios' ? 'Menlo' : 'monospace';

export function formatBytes(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes <= 0) return '0 B';
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}
