# OpsPulse Atelier — Design System

**Design System Name:** OpsPulse Atelier  
**Product Name:** OpsPulse — *Precision engineering. Intelligent operations.*  
**Editions:** Porcelain Edition (Light — default for first-time users) & Obsidian Edition (Dark), plus System matching.

## 1. Color Tokens (RGB Triplets for Tailwind Opacity Modifiers)

| Token | Porcelain (Light) | Obsidian (Dark) | Usage |
|---|---|---|---|
| `--bg-canvas` | `#F5F3EF` (`245 243 239`) | `#0F1115` (`15 17 21`) | App canvas backdrop |
| `--bg-surface` | `#FFFFFF` (`255 255 255`) | `#1A1D21` (`26 29 33`) | Glass card & sidebar base |
| `--bg-elevated` | `#F9F7F4` (`249 247 244`) | `#1F2329` (`31 35 41`) | Secondary controls & inner rows |
| `--bg-subtle` | `#E5E1DA` (`229 225 218`) | `#272C34` (`39 44 52`) | Warm stone / hover states |
| `--text-primary` | `#191919` (`25 25 25`) | `#E4E7EB` (`228 231 235`) | Primary typography (WCAG AA+) |
| `--text-secondary` | `#524E48` (`82 78 72`) | `#A2A9B4` (`162 169 180`) | Labels & supporting copy |
| `--text-faint` | `#767067` (`118 112 103`) | `#7A828F` (`122 130 143`) | Micro-labels & timestamps |
| `--accent` | `#B39A68` (`179 154 104`) | `#C8AB78` (`200 171 120`) | Champagne gold signature |
| `--accent-ink` | `#7A6234` (`122 98 52`) | `#D8BE8E` (`216 190 142`) | Accessible gold text contrast |
| `--status-ok` | `#407660` (`64 118 96`) | `#65C9A5` (`101 201 165`) | Muted jade (Online / Healthy / Processed) |
| `--status-warn` | `#9A6500` (`154 101 0`) | `#E5AC4E` (`229 172 78`) | Accessible amber warning |
| `--status-crit` | `#B9382C` (`185 56 44`) | `#E36B50` (`227 107 80`) | Signal vermilion critical |
| `--status-info` | `#406286` (`64 98 134`) | `#80AED6` (`128 174 214`) | Slate / Titanium info |

## 2. Typography
- **UI & Headings:** `Inter` with system-ui fallback, tight editorial tracking (`-0.03em` to `-0.04em` on hero/page headers).
- **Technical Data:** `JetBrains Mono` / monospace for `event_id`, `device_id`, API keys, and timestamps.
- **Metrics:** `tabular-nums` on every KPI, counter, queue count, and timestamp.

## 3. Spatial Glass & Elevation
- **`.ops-card`:** Translucent frosted pearl (`rgba(255,255,255,0.72)`) or smoked glass (`rgba(26,29,33,0.72)`), `backdrop-filter: blur(18px) saturate(135%)`, hairline inner specular highlight, soft layered shadow.
- **`.atelier-glass-strong`:** Floating sidebar, top bar, modals, drawers, and command palette (`blur(22px)`).
- **`.atelier-sheen`:** Subtle vertical reflection gradient overlay (pointer-events none).
- **Radii:** `card = 0.875rem (14px)`, `control = 0.625rem (10px)`, `pill = 9999px`.

## 4. Brand Mark
Original geometric **OpsPulse pulse-wave SVG mark** (`frontend/src/components/AtelierBrand.tsx`) in champagne gold over matte onyx/obsidian. Variants: `OpsPulseMark`, `OpsPulseWordmark`, `OpsPulseLoader`, and inline SVG favicon.

## 5. Local Photography Assets (Zero External URLs, ₹0)
- `frontend/public/assets/atelier-light-hero.jpg` — Original misty alpine ridge in warm porcelain fog.
- `frontend/public/assets/atelier-dark-hero.jpg` — Original dark architectural concrete & smoked glass interior with warm champagne light shaft.

## 6. Accessibility (WCAG 2.2 AA Targets)
- Zero color-only status signaling: `SeverityBadge` pairs icon + color + text label.
- Keyboard-operable `CommandPalette` (`Ctrl+K` / `Cmd+K` / `Escape`) and dialogs (`role="dialog"`, `aria-modal="true"`).
- Visible focus rings (`focus:ring-accent/40`), semantic landmarks (`header`, `nav`, `main`, `aside`, `footer`), `aria-live="polite"` on live status & toasts.
- Strict `prefers-reduced-motion: reduce` support across all animations and transitions.
- Zero-flash 3-way theme initialization in `index.html` using `atelier_theme_pref`.
