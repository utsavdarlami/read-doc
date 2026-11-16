# UI and UX design guide

How web pages and apps should look and behave. It isn't tied to one project, so read it before adding a page
or a component, whether you're a person or an AI agent.

**Foundations** apply everywhere. **Components** are optional: a page doesn't need a sidebar, cards
or shortcuts, but if it has one, it follows this shape so every page feels like the same app.

## Intent

Calm, quiet, minimal. Light type, neutral surfaces, plenty of whitespace, thin borders.
Minimal means clean and finished, not bare: every flow has its loading, empty and error states,
works from the keyboard, and looks right in both themes and on a phone.

Colour carries meaning only. Surfaces, text and buttons are neutral. Colour appears on data
(tags, statuses, highlights, categories, charts) where it tells the user something.

## Foundations

### Typography

- **Font:** Inter (variable, optical sizing), loaded once:
  `https://fonts.googleapis.com/css2?family=Inter:opsz,wght@14..32,400..500&display=swap`
  Stack: `"Inter", ui-sans-serif, system-ui, -apple-system, "Segoe UI", sans-serif`.
  Monospace: `ui-monospace, SFMono-Regular, Menlo, monospace`.
- `-webkit-font-smoothing: antialiased`.
- **Weights:** 400 for body text, nav items and large headings. 500 for emphasis: the active nav item,
  names, buttons, dialog titles, table headers. Never 600 or 700.
- **Sizes:**

  | Use | Size |
  |-----|------|
  | Page heading | 34px, weight 400, letter-spacing -0.03em, line-height 1.15 (28px on a phone) |
  | Body, table cells | 14px |
  | Buttons | 13.5px |
  | Secondary and meta text | 13px |
  | Labels, table headers, tags | 12px |

- `font-variant-numeric: tabular-nums` on counts, amounts, times and dates.
- If something reads as heavy, lower its weight before shrinking its size.

### Colour

Define colours as tokens in `:root` and use only the tokens. Both themes come from tokens.
`data-theme="light"|"dark"` on `<html>` pins one; otherwise `prefers-color-scheme` decides.

**Neutrals** (all chrome). Greys only, with no blue or green tint.

| Token | Light | Dark | For |
|-------|-------|------|-----|
| `--bg` | #fafafa | #111113 | sidebar, titlebar, dialog footers |
| `--float` | #ffffff | #18181b | main column, panels, menus, dialogs |
| `--bg-reader` | #efeff0 | #202024 | behind long-form content |
| `--fg` | #18181b | #ececec | text (soft black, never #000) |
| `--muted` | #6b6b73 | #9a9a9a | secondary text |
| `--faint` | #a1a1aa | #63636b | timestamps, group labels, hints |
| `--border` | #e4e4e7 | #2a2a2e | every 1px border and divider |
| `--chip` | #efeff1 | #26262a | active nav item, neutral tags, active filter |
| `--hover` | #0000000a | #ffffff0d | hover wash (layered, not a replacement background) |
| `--primary` / `--on-primary` | #18181b / #fafafa | #ececec / #18181b | primary button, toast |
| `--ring` | primary at 22% | | focus halo |

**Status tints** (data only): a pale background with darker text of the same hue. Each colour has one meaning,
and it's the same everywhere.

| Colour | Means |
|--------|-------|
| Green `--green` / `--green-bg` | good, done, succeeded |
| Amber `--amber` / `--amber-bg` | in between, in progress, warning |
| Blue `--blue` / `--blue-bg` | the accent: "this is the selected one", used sparingly |
| Red `--red` / `--red-bg` | bad, failed, destructive (`--danger`) |
| Grey `--chip` + `--muted` | neutral, inactive |

- Data colours (category tags, highlights, chart series) are allowed. Keep each one consistent across the app.
- A new kind of tag picks the existing colour whose meaning fits. Add a hue only for a genuinely new meaning.
- Never colour a whole surface, a heading, a primary button or the brand mark.

### Spacing, shape, depth

- Page column: max ~1360px wide, 48px top padding, 32px sides (28px / 16px on a phone).
- Radii: 6px for controls and buttons, 8px for inner boxes, 12px for panels, cards and dialogs,
  999px for pill tags.
- Borders: 1px `--border`. Shadows are a whisper (`0 1px 2px rgb(0 0 0 / .04)`). Only dialogs, menus
  and toasts get a real shadow.
- Motion: 0.1–0.15s on background, colour, border and shadow. Nothing bounces. Turn it all off under
  `prefers-reduced-motion`.

## Components

### App shell (sidebar + titlebar)

- A full-height left sidebar, ~248px wide, on `--bg` with a right border. At the top is a 55px brand row:
  a small monochrome mark, the app name and a ghost "+" for the main create action. Below it, nav links
  are grouped under small `--faint` labels. The current item has a `--chip` background and weight 500.
- The main column has a 55px titlebar, the same height as the sidebar head so the lines meet,
  with a sidebar toggle and breadcrumbs ("App / Section / Item").
- Counts and "⋯" menus in the sidebar stay hidden until hover or focus (always shown on touch).
- On wide screens the toggle collapses the sidebar and the choice is remembered. Under ~800px the
  sidebar is an overlay that starts closed, over a dimmed scrim. Esc or a scrim click closes it.
- The mark is monochrome (a `--primary` square with `--on-primary` detail) and never uses an accent colour.

### Page header

A heading (34px / 400), one muted summary line under it, and actions on the right. The primary action
is last (rightmost) and is the only filled button.

### Buttons

- 34px tall, 6px radius, 1px border, weight 500.
- **Default:** `--float` with a border. **Primary:** filled `--primary` with an inset top highlight
  (`inset 0 1px 0 rgb(255 255 255 / .18)`); one per view. **Ghost:** no border, `--muted`, for icon
  buttons and low-stakes actions. **Danger:** a default button with `--danger` text.
- Icon-only buttons are 34px square and have an `aria-label`.
- Keyboard hints sit inside the button as `<kbd>`. On a primary button, tint them with `--on-primary`.

### Inputs

- 34px tall, 6px radius, 1px border, `--float` background. Selects match.
- Search has a leading magnifier icon and a trailing `/` hint that hides once the field is focused or filled.
- Inline-editable cells have no border until hover, and show the focus ring when focused.

### Focus

`outline: none` plus `box-shadow: 0 0 0 3px var(--ring)` on `:focus-visible`. Inside lists and
navigation, use an inset 2px ring so it isn't clipped.

### Stat tiles

A row of tiles inside one bordered, rounded panel, with 1px dividers between them. Labels are 12px muted;
values are 24px, weight 400, tabular. A tile that acts as a filter shows `--chip` plus a 2px accent
underline when active. Use two columns under ~720px.

### Tables

- Put tables inside a panel: a toolbar (search, filters, a result count on the right), then the table.
- Sticky header with 12px muted labels at weight 500. Sortable columns show ↑ / ↓.
- Rows have 12px padding, 1px dividers and a `--hover` wash on hover. The primary column is weight 500;
  secondary columns are `--muted`. Dates never wrap.
- Wide tables scroll sideways inside their panel, never the whole page.

### Tags

Pills, 22px tall, with 12px text, tinted per the status table.

### Cards

`--float`, 1px border, 12px radius, whisper shadow. On hover, lift 1px with a softer, larger shadow.
The whole card is one link. A "⋯" menu sits in a corner and appears on hover or focus.
Grid: `repeat(auto-fill, minmax(240px, 1fr))`, 14px gap.

### Dialogs

- Use `<dialog>` with `showModal()`. Never `alert()`, `confirm()` or `prompt()`; use a shared
  confirm helper that returns a promise of true/false.
- Layout: a header (16px / 500 title, an optional muted line), the body, then a `--bg` footer with
  "Esc to cancel" on the left and the buttons on the right (Cancel, then the primary action).
- Esc and a backdrop click cancel. For destructive actions, focus starts on Cancel.

### Toasts

Bottom-right, `--primary` background, 13px text, hidden automatically after a few seconds. Use them for
confirmations and recoverable failures. An error that blocks the page gets a state instead.

### Logs and code

Monospace 12.5px on `--float`, with timestamps in `--faint` and secondary output in `--muted`
(long output folded). Errors are `--danger` on a faint red wash.

## States

| State | How |
|-------|-----|
| Loading | Pulsing placeholders in the real layout's shape, not a spinner |
| Empty | An icon in a soft square, one line saying why it's empty, one primary action |
| No results | "Nothing matches" with **Clear search** |
| Error | What went wrong, with **Try again**. A failure while data is already on screen is a toast |
| Busy action | Disable the button and change its label ("Saving…"); re-enable it in `finally` |

## Interaction

- Every navigation is a real `<a href>`, so Ctrl/Cmd/middle-click opens a new tab. URLs reflect where
  the user is, so refresh, back and shared links all work.
- Shortcuts: `/` focuses search and `N` runs the main create action. Both are ignored while the user is
  typing in a field or a dialog is open. Add a shortcut only for an action used constantly, and show
  its key as a `<kbd>` hint.
- Remember view preferences per browser in `localStorage` (theme, sidebar, sort, toggles). Wrap every
  read and write in try/catch; the page must work without storage.

## Workflow

1. **Tokens first.** Before any component, define the colour, font and radius tokens in one place.
   Components use only tokens.
2. **Plan the states** for every view before building it: loading, empty, no results, error, busy.
3. **Reuse.** One stylesheet and one set of shared components (buttons, inputs, dialog, toast, states).
   Don't restyle per page.
4. **Build with real content.** Use the real data, or realistic sample data with honest labels. Never lorem ipsum,
   and never invented testimonials, logos or statistics.
5. **Verify by looking.** Screenshot light, dark and ~390px phone width, and look at the screenshots.

## The AI-generated look: avoid it

These are the tells of a generated site. Don't do them unless the user asks:

- Purple/blue gradients, gradient text, glowing blobs, glassmorphism, neon accents.
- Bold everywhere: weights 600-800 on headings, buttons and labels. Use 400 for headings and 500 for emphasis, nothing heavier.
- A giant centered hero with a vague tagline, and three feature cards with emoji icons beneath it.
- Emoji as icons. Use one consistent stroke icon set (e.g. Lucide-style, 1.5-2px stroke, 16px).
- Colour on chrome: tinted backgrounds, coloured headings, rainbow buttons. Colour belongs on data only.
- Heavy drop shadows on everything, cards inside cards, borders plus shadows plus backgrounds all at once.
- Oversized radii (24px+) on everything, pill-shaped primary buttons.
- Several "primary" buttons competing. One filled button per view.
- Spinners for page loads (use skeletons in the real layout shape), `alert()`, `confirm()` and `prompt()`.
- Placeholder copy: "Welcome to your dashboard!", "Lorem ipsum", "Feature 1".
- Hover-only affordances with no keyboard or touch equivalent.
- `#000` text on `#fff`. Use soft black (#18181b) on near-white (#fafafa).

## Copy

Short, plain and specific. Buttons say what they do ("Add document", not "Submit"). An empty state says
why it's empty and offers one action. An error says what went wrong and how to retry. Use sentence case
everywhere, with no exclamation marks.

## Before calling a UI change done

- Screenshot light, dark and a ~390px phone width.
- No sideways page scroll at phone width.
- Measure rather than eyeball: controls are 34px, the titlebar and sidebar head are both 55px,
  and headings are weight 400.
- No hard-coded colours in components, no weight above 500, and no `alert`, `confirm` or `prompt`.
- Loading, empty, no-results and error states exist and were seen.
- Works from the keyboard with a visible focus ring. `prefers-reduced-motion` turns animation off.
