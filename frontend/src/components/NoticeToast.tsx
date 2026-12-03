import type { Notice } from '../hooks/useNotice'
import { CloseIcon } from './icons'

/** A notice in the floating bar, with its action if it has one, and a way to dismiss it. */
export const NoticeToast = ({ notice, onDismiss }: { notice: Notice; onDismiss: () => void }) => (
  <div className={'toast notice ' + notice.kind} role={notice.kind === 'error' ? 'alert' : 'status'}>
    <span>{notice.text}</span>
    {notice.action && (
      <button
        className="toastAction"
        onClick={() => {
          notice.action!.run()
          onDismiss()
        }}
      >
        {notice.action.label}
      </button>
    )}
    <button className="toastClose" onClick={onDismiss} aria-label="Dismiss">
      <CloseIcon />
    </button>
  </div>
)
