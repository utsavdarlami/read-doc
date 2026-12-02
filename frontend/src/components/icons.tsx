// Small line icons drawn in currentColor, so they follow the theme and the button's text colour.

function Svg({ children }: { children: React.ReactNode }) {
  return (
    <svg
      width="16"
      height="16"
      viewBox="0 0 16 16"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.5"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      focusable="false"
    >
      {children}
    </svg>
  )
}

export const PlusIcon = () => (
  <Svg>
    <path d="M8 3.5v9M3.5 8h9" />
  </Svg>
)
export const CloseIcon = () => (
  <Svg>
    <path d="M4.5 4.5l7 7M11.5 4.5l-7 7" />
  </Svg>
)
export const RetryIcon = () => (
  <Svg>
    <path d="M12.5 8a4.5 4.5 0 1 1-1.3-3.2" />
    <path d="M12.5 2.8v2.6H9.9" />
  </Svg>
)
export const MoreIcon = () => (
  <Svg>
    <circle cx="3.5" cy="8" r=".9" fill="currentColor" />
    <circle cx="8" cy="8" r=".9" fill="currentColor" />
    <circle cx="12.5" cy="8" r=".9" fill="currentColor" />
  </Svg>
)
export const SunIcon = () => (
  <Svg>
    <circle cx="8" cy="8" r="2.8" />
    <path d="M8 1.5v1.3M8 13.2v1.3M1.5 8h1.3M13.2 8h1.3M3.4 3.4l.9.9M11.7 11.7l.9.9M3.4 12.6l.9-.9M11.7 4.3l.9-.9" />
  </Svg>
)
export const MoonIcon = () => (
  <Svg>
    <path d="M13 9.6A5.5 5.5 0 0 1 6.4 3a5.5 5.5 0 1 0 6.6 6.6z" />
  </Svg>
)
export const CopyIcon = () => (
  <Svg>
    <rect x="5.5" y="5.5" width="8" height="8" rx="1.2" />
    <path d="M10.5 5.5V3.7c0-.7-.5-1.2-1.2-1.2H3.7c-.7 0-1.2.5-1.2 1.2v5.6c0 .7.5 1.2 1.2 1.2h1.8" />
  </Svg>
)
export const CheckIcon = () => (
  <Svg>
    <path d="M3.5 8.5l3 3 6-7" />
  </Svg>
)
export const AlertIcon = () => (
  <Svg>
    <path d="M8 2.2 14.3 13.2H1.7z" />
    <path d="M8 6.5v3" />
    <circle cx="8" cy="11.2" r=".7" fill="currentColor" stroke="none" />
  </Svg>
)
export const UnderlineIcon = () => (
  <Svg>
    <path d="M5 2.5v4.2a3 3 0 0 0 6 0V2.5" />
    <path d="M3.5 13.5h9" />
  </Svg>
)
export const NoteIcon = () => (
  <Svg>
    <path d="M3 3.5c0-.6.4-1 1-1h8c.6 0 1 .4 1 1v6.2L9.7 13H4c-.6 0-1-.4-1-1z" />
    <path d="M9.5 13v-2.5c0-.4.3-.8.8-.8H13" />
    <path d="M5.5 6h5M5.5 8.5h2.5" />
  </Svg>
)
export const ChevronUpIcon = () => (
  <Svg>
    <path d="M4 10l4-4 4 4" />
  </Svg>
)
export const ChevronDownIcon = () => (
  <Svg>
    <path d="M4 6l4 4 4-4" />
  </Svg>
)
export const ComposeIcon = () => (
  <Svg>
    <path d="M13.5 8.5v4a1 1 0 0 1-1 1h-9a1 1 0 0 1-1-1v-9a1 1 0 0 1 1-1h4" />
    <path d="M11.6 2.4a1.1 1.1 0 0 1 1.6 1.6L8.3 9 6.5 9.5 7 7.7z" />
  </Svg>
)
export const ArrowUpIcon = () => (
  <Svg>
    <path d="M8 13V3.5M3.8 7.5 8 3.3l4.2 4.2" />
  </Svg>
)
export const TrashIcon = () => (
  <Svg>
    <path d="M3 4.5h10M6.5 4.5V3c0-.3.2-.5.5-.5h2c.3 0 .5.2.5.5v1.5M4.5 4.5l.6 8.1c0 .5.5.9 1 .9h3.8c.5 0 1-.4 1-.9l.6-8.1" />
  </Svg>
)
export const SearchIcon = () => (
  <Svg>
    <circle cx="7" cy="7" r="4.25" />
    <path d="M10.2 10.2 13.5 13.5" />
  </Svg>
)
export const UploadIcon = () => (
  <Svg>
    <path d="M9.5 1.8H4.3c-.6 0-1.1.5-1.1 1.1v10.2c0 .6.5 1.1 1.1 1.1h7.4c.6 0 1.1-.5 1.1-1.1V5.1z" />
    <path d="M9.5 1.8v3.3h3.3" />
    <path d="M8 12V7.6M6.2 9.4 8 7.6l1.8 1.8" />
  </Svg>
)
export const FolderIcon = () => (
  <Svg>
    <path d="M1.8 4.2c0-.7.5-1.2 1.2-1.2h3l1.5 1.6h5.5c.7 0 1.2.5 1.2 1.2v6.2c0 .7-.5 1.2-1.2 1.2H3c-.7 0-1.2-.5-1.2-1.2z" />
  </Svg>
)
export const SidebarIcon = () => (
  <Svg>
    <rect x="2" y="2.75" width="12" height="10.5" rx="1.75" />
    <path d="M6.25 2.75v10.5" />
  </Svg>
)
export const HomeIcon = () => (
  <Svg>
    <path d="M2.5 7 8 2.5 13.5 7v5.8c0 .4-.3.7-.7.7H9.8V10H6.2v3.5H3.2c-.4 0-.7-.3-.7-.7z" />
  </Svg>
)
/** The app's mark: a page with lines of text, one of them highlighted. Follows the theme's ink and highlighter. */
export const BrandMark = () => (
  <svg width="22" height="22" viewBox="0 0 22 22" aria-hidden="true" focusable="false">
    <rect width="22" height="22" rx="6" fill="var(--primary)" />
    <rect x="5" y="6" width="12" height="2" rx="1" fill="var(--on-primary)" opacity="0.45" />
    <rect x="4.5" y="9.5" width="13" height="3" rx="1" fill="var(--on-primary)" />
    <rect x="5" y="14" width="8" height="2" rx="1" fill="var(--on-primary)" opacity="0.45" />
  </svg>
)
export const PencilIcon = () => (
  <Svg>
    <path d="M10.5 3.5l2 2L6 12H4v-2l6.5-6.5z" />
  </Svg>
)
/** A form with fields: extraction. */
export const FieldsIcon = () => (
  <Svg>
    <rect x="2.5" y="2.5" width="11" height="11" rx="2" />
    <path d="M5 6h2.5M5 10h2.5M9.5 6H11M9.5 10H11" />
  </Svg>
)
