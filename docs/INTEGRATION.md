# Pixel Agency — Isometric World starter

This package contains the PixiJS isometric world component only. It does not overwrite your existing TaskMate files or your dashboard's `App.tsx`.

## 1. Install PixiJS

Run from `pixel-agency/apps/dashboard`:

```powershell
npm.cmd install pixi.js
```

## 2. Copy the component

Copy:

`src/components/world/IsometricWorld.tsx`

into the matching folder in your dashboard project.

## 3. Add the CSS

Append the contents of `src/styles/isometric-world.css` to your existing `src/App.css`.

The parent `.world` element in your dashboard must have `position: relative`, a defined height/min-height, and `overflow: hidden`.

Example:

```css
.world {
  position: relative;
  min-height: 390px;
  overflow: hidden;
}
```

## 4. Connect it in App.tsx

Import:

```tsx
import IsometricWorld from "./components/world/IsometricWorld";
```

Render it inside the existing world/map container:

```tsx
<IsometricWorld
  activeDepartment={active}
  onSelect={(id) => {
    setActive(id);
    // Keep or call your existing department navigation logic here.
  }}
/>
```

Use your existing `active` state and department selection logic. Do not replace the rest of `App.tsx`.

## Notes

- Requires React, TypeScript, and PixiJS v8.
- The buildings are drawn with PixiJS Graphics primitives; sprite artwork is not included yet.
- Department IDs are `command`, `bugs`, `ideas`, `launch`, and `community`.
- This is a frontend-only starter. It does not connect Discord, Supabase, or AI agents.
- No GitHub operations are required.
