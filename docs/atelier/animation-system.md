# OpsPulse Atelier — Signature Animation System

All motion in OpsPulse Atelier is implemented using **pure GPU-composited CSS (`transform`, `opacity`) and SVG `stroke-dashoffset`**, with **zero paid libraries**, **zero WebGL/Three.js**, and **zero blocking splash screens**.

## Motion Inventory

| Surface / Trigger | Technique | Duration & Easing | Notes |
|---|---|---|---|
| **Brand mark reveal** | SVG `stroke-dasharray` / `stroke-dashoffset` (`atelierWaveDraw`) | `540ms` `cubic-bezier(0.22, 1, 0.36, 1)` | Wordmark fades in after `110ms`; no splash delay |
| **Landing hero photography** | Subtle scale settle (`1.03 → 1.0`, `atelierHeroKenBurns`) | `900ms` | Calm editorial entrance |
| **Staggered hero & KPI entrance** | `atelierFadeUp` (`translate3d(0,12px,0) → 0`) | `460ms` (`55ms` stagger steps) | Runs once on mount; live updates do not re-trigger |
| **Metric count-up** | `requestAnimationFrame` eased numeric interpolation (`AnimatedMetricValue`) | `380ms` cubic ease-out | Runs once on initial render only; skipped on reduced motion |
| **Glossy primary button** | Diagonal specular sheen sweep (`::after` `translateX(-110% → 110%)`) | `620ms` | Subtle hover elevation + active press scale (`0.98`) |
| **Floating card hover** | `-2px` Y lift + elevated shadow + hairline accent border | `240ms` | Restrained spatial depth without 3D tilt spam |
| **Active navigation pill** | Champagne side indicator bar (`atelierScaleIn`) + soft tint | `200–260ms` | Smooth sidebar collapse (`200ms`) & mobile slide drawer (`260ms`) |
| **Live SSE indicator** | Soft emerald/jade radial pulse (`atelierDotPulse`) | `2.4s` loop | Active **only** when SSE is actually `connected` |
| **Open critical incident** | Subtle vermilion pulse (`atelierCritPulse`) | `2.0s` loop | Signals active unacknowledged critical severity |
| **Modals / Drawers / Command Palette** | Backdrop fade + content `atelierScaleIn` | `260ms` | Immediate close on `Escape` / backdrop click |
| **Theme switch** | Coordinated `background-color`, `border-color`, `color`, `box-shadow` | `280ms` | Zero full-screen flash |
| **Logout** | Instant session termination | `0ms` delay | Never delays auth clearing for animation |

## Reduced Motion Guarantee
```css
@media (prefers-reduced-motion: reduce) {
  *, *::before, *::after {
    animation-duration: 0.01ms !important;
    animation-iteration-count: 1 !important;
    transition-duration: 0.01ms !important;
    scroll-behavior: auto !important;
  }
}
```
Verified via Playwright with `reduced_motion="reduce"` (`window.matchMedia('(prefers-reduced-motion: reduce)').matches === true`).
