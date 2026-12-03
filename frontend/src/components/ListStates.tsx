// What a list shows until it has its rows: pulsing placeholders, or that it couldn't be loaded.

/** Rows that pulse in the list's shape while it loads. */
export const Skeleton = () => (
  <ul className="setPanel setRows" aria-busy="true">
    {[0, 1].map(i => (
      <li key={i} className="setRow skeleton" aria-hidden="true">
        <i />
        <b />
      </li>
    ))}
  </ul>
)

export const Failed = ({ what, onRetry }: { what: string; onRetry: () => void }) => (
  <div className="setPanel setEmpty">
    <p>Couldn't load {what}.</p>
    <button className="pill sm" onClick={onRetry}>
      Try again
    </button>
  </div>
)
