# Pixel Agency Bug Operations integration

This package adds a reusable Bug Laboratory / Database view component.

## Files
- `src/components/BugOperations.tsx`
- `src/styles/bug-operations.css`

## API
By default the component reads from `http://127.0.0.1:8765/api/bugs`.
To override, add this to the dashboard `.env` (do not put secrets here):
`VITE_BUG_API_URL=http://127.0.0.1:8765`

The API must allow the dashboard origin through CORS. For local Vite this is normally:
`http://localhost:5173`

## App.tsx integration
1. Add:
   `import BugOperations from "./components/BugOperations";`
2. Add a separate Database / Storage nav item that sets active to `"storage"`.
3. In the main content, render the component when:
   - `active === "bugs"` -> `<BugOperations view="bugs" />`
   - `active === "storage"` -> `<BugOperations view="storage" />`
4. Keep the existing command-center markup for `active === "command"` and the other department placeholders.
5. The existing active state is a string, so `"storage"` is supported without changing its type.

The component is read-only. It does not modify SQLite records or claim that heuristic severity labels are AI-generated.
