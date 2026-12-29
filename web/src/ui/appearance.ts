export const skins = {
  ocean: ['海蓝', '#38bdf8', '#006a99', '#111b2e', '#f8fbff'],
  lagoon: ['青屿', '#5eead4', '#007568', '#0b2427', '#eefbf8'],
  twilight: ['暮紫', '#c4b5fd', '#6339b6', '#211c35', '#f7f4ff'],
  amber: ['琥珀', '#ffbf74', '#954a06', '#291e1b', '#fff7ec'],
  custom: ['自定义', '#38bdf8', '#006a99', '#111b2e', '#f8fbff'],
} as const
export type Skin = keyof typeof skins
export type Mode = 'auto' | 'dark' | 'light'
export const defaults = {
  skin: 'ocean' as Skin,
  glass: false,
  radius: 22,
  shadow: 24,
  spacing: 0,
  dark: '#38bdf8',
  light: '#006a99',
  panelDark: '#111b2e',
  panelLight: '#f8fbff',
  border: 18,
  image: false,
  intensity: 10,
}
export type Appearance = typeof defaults
export const validHex = (v: unknown): v is string => typeof v === 'string' && /^#[a-f\d]{6}$/i.test(v)
const clamp = (v: number, min: number, max: number, fallback: number) =>
  Number.isFinite(v) ? Math.max(min, Math.min(v, max)) : fallback
export function normalize(input: Partial<Appearance> | null, fallback: Appearance = defaults): Appearance {
  const p = input ?? {}
  return {
    skin: typeof p.skin === 'string' && Object.hasOwn(skins, p.skin) ? p.skin : 'ocean',
    glass: p.glass === true,
    image: p.image === true,
    dark: validHex(p.dark) ? p.dark : fallback.dark,
    light: validHex(p.light) ? p.light : fallback.light,
    panelDark: validHex(p.panelDark) ? p.panelDark : fallback.panelDark,
    panelLight: validHex(p.panelLight) ? p.panelLight : fallback.panelLight,
    radius: clamp(p.radius!, 8, 30, 22),
    shadow: clamp(p.shadow!, 0, 48, 24),
    spacing: clamp(p.spacing!, -2, 6, 0),
    border: clamp(p.border!, 0, 45, 18),
    intensity: clamp(p.intensity!, 0, 20, 10),
  }
}
function luminance(hex: string) {
  const rgb = [1, 3, 5]
    .map((i) => parseInt(hex.slice(i, i + 2), 16) / 255)
    .map((x) => (x <= 0.04045 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4))
  return 0.2126 * rgb[0] + 0.7152 * rgb[1] + 0.0722 * rgb[2]
}
function contrast(a: string, b: string) {
  const x = luminance(a) + 0.05,
    y = luminance(b) + 0.05
  return Math.max(x / y, y / x)
}
export function colors(p: Appearance, light: boolean) {
  const picked = skins[p.skin]
  const surface = p.skin === 'custom' ? (light ? p.panelLight : p.panelDark) : picked[light ? 4 : 3]
  const accent = p.skin === 'custom' ? (light ? p.light : p.dark) : picked[light ? 2 : 1]
  const fallback = skins.ocean
  const safe = light ? luminance(surface) > 0.76 : luminance(surface) < 0.035
  const panel = safe ? surface : fallback[light ? 4 : 3]
  const ok = contrast(accent, panel) >= 4.5 && contrast(accent, light ? '#edf3fa' : '#080c14') >= 4.5
  return { panel, accent: ok ? accent : fallback[light ? 2 : 1], adjusted: !safe || !ok }
}
