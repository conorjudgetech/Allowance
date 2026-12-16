import { useEffect, useRef, type ReactNode } from 'react'
import type { Kind } from '../api/types'
import { Link, usePath } from '../app/router'
import { initial } from '../lib/words'

function Svg({ size = 24, stroke = 2, children }: { size?: number; stroke?: number; children: ReactNode }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={stroke}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      {children}
    </svg>
  )
}

export const Logo = ({ size = 19 }: { size?: number }) => (
  <span className="logo" aria-hidden="true">
    <Svg size={size} stroke={3}>
      <path d="M17 4.5 7 10l10 5.5M7 20h10" />
    </Svg>
  </span>
)
export const Brand = () => (
  <h1 className="brand">
    <Logo />
    Allowance
  </h1>
)

const ICONS = {
  agent: <path d="m6 8 4.5 4L6 16M13 16h5" />,
  server: (
    <>
      <rect x="4" y="4" width="16" height="7" rx="2" />
      <rect x="4" y="13" width="16" height="7" rx="2" />
      <path d="M8 7.5h.01M8 16.5h.01" />
    </>
  ),
  database: (
    <>
      <ellipse cx="12" cy="6" rx="7" ry="2.75" />
      <path d="M5 6v12c0 1.5 3.1 2.75 7 2.75s7-1.25 7-2.75V6M5 12c0 1.5 3.1 2.75 7 2.75s7-1.25 7-2.75" />
    </>
  ),
  gpu: (
    <>
      <rect x="6.5" y="6.5" width="11" height="11" rx="2" />
      <path d="M9.5 3v3.5M14.5 3v3.5M9.5 17.5V21M14.5 17.5V21M3 9.5h3.5M3 14.5h3.5M17.5 9.5H21M17.5 14.5H21" />
    </>
  ),
  pause: <path d="M9 6.5v11M15 6.5v11" />,
  stop: <rect x="6.5" y="6.5" width="11" height="11" rx="2.5" fill="currentColor" />,
  bell: <path d="M6 16.5V11a6 6 0 0 1 12 0v5.5l1.5 2h-15zM10 21h4" />,
  home: <path d="M4 10.6 12 4l8 6.6V19a1.5 1.5 0 0 1-1.5 1.5H15v-6H9v6H5.5A1.5 1.5 0 0 1 4 19z" />,
  resources: <path d="M12 3 20 7.5v9L12 21l-8-4.5v-9zM4.3 7.7 12 12l7.7-4.3M12 12v8.8" />,
  agents: (
    <>
      <rect x="3" y="4.5" width="18" height="15" rx="3" />
      <path d="m7.5 9.5 3 2.5-3 2.5M13 15h3.5" />
    </>
  ),
}
type IconName = keyof typeof ICONS

export const Tile = ({
  icon,
  small = false,
  tone = '',
}: {
  icon: IconName
  small?: boolean
  tone?: string
}) => (
  <span className={`tile${small ? ' small' : ''}${tone ? ` ${tone}` : ''}`} aria-hidden="true">
    <Svg size={small ? 20 : 22} stroke={icon === 'agent' || icon === 'pause' ? 2.2 : 1.8}>
      {ICONS[icon]}
    </Svg>
  </span>
)
export const KindTile = ({ kind, small = true }: { kind: Kind; small?: boolean }) => (
  <Tile icon={kind} small={small} />
)

export const Chevron = () => (
  <span className="chev" aria-hidden="true">
    <Svg size={14} stroke={3}>
      <path d="m9 6 6 6-6 6" />
    </Svg>
  </span>
)
export const Cross = ({ size = 11 }: { size?: number }) => (
  <Svg size={size} stroke={size > 12 ? 3 : 4}>
    <path d="M6 6l12 12M18 6 6 18" />
  </Svg>
)
export const Clock = () => (
  <Svg size={16} stroke={2.2}>
    <circle cx="12" cy="12" r="8.5" />
    <path d="M12 7.5V12l3 2" />
  </Svg>
)

export const Back = ({ to, children }: { to: string; children: ReactNode }) => (
  <Link className="act" to={to}>
    <Svg size={22} stroke={2.6}>
      <path d="m14.5 6-6 6 6 6" />
    </Svg>
    {children}
  </Link>
)

export const Bar = ({ used, more = 0 }: { used: number; more?: number }) => (
  <span className="bar" aria-hidden="true">
    <i style={{ width: `${used}%` }} />
    {more > 0 && <i className="more" style={{ width: `${more}%` }} />}
  </span>
)

export const Problem = ({ text }: { text?: string }) =>
  text ? (
    <p className="error" role="alert">
      {text}
    </p>
  ) : null

export const Problems = ({ lines }: { lines: string[] }) => (
  <ul className="problems" aria-live="polite">
    {lines.filter(Boolean).map((line) => (
      <li key={line}>{line}</li>
    ))}
  </ul>
)

export function Sheet({
  label,
  onClose,
  children,
}: {
  label: string
  onClose: () => void
  children: ReactNode
}) {
  const ref = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    const dialog = ref.current!
    if (!dialog.open) dialog.showModal()
    return () => dialog.close()
  }, [])
  return (
    <dialog
      ref={ref}
      className="sheet"
      aria-label={label}
      onCancel={(e) => (e.preventDefault(), onClose())}
      onClick={(e) => {
        const box = ref.current!.getBoundingClientRect()
        const inside =
          e.clientX >= box.left && e.clientX <= box.right && e.clientY >= box.top && e.clientY <= box.bottom
        if (!inside) onClose()
      }}
    >
      <span className="grab" aria-hidden="true" />
      {children}
    </dialog>
  )
}

export const CloseButton = ({ onClose }: { onClose: () => void }) => (
  <button type="button" className="close" aria-label="Close" onClick={onClose}>
    <span>
      <Cross size={14} />
    </span>
  </button>
)

export function Confirm(props: {
  title: string
  text: string
  yes: string
  busy?: boolean
  problem?: string
  onYes: () => void
  onNo: () => void
}) {
  return (
    <Sheet label={props.title} onClose={props.onNo}>
      <h1 className="ask">{props.title}</h1>
      <p className="text">{props.text}</p>
      <Problem text={props.problem} />
      <div className="pair">
        <button type="button" className="btn" onClick={props.onNo}>
          Cancel
        </button>
        <button type="button" className="btn stop" disabled={props.busy} onClick={props.onYes}>
          {props.yes}
        </button>
      </div>
    </Sheet>
  )
}

const TABS: [to: string, label: string, icon: IconName][] = [
  ['/', 'Home', 'home'],
  ['/resources', 'Resources', 'resources'],
  ['/agents', 'Agents', 'agents'],
]

export function Tabs({ name }: { name: string }) {
  const path = usePath()
  const here = ['/resources', '/agents', '/account'].find((to) => path.startsWith(to)) ?? '/'
  return (
    <nav className="tabs" aria-label="Main">
      <p className="brand">
        <Logo />
        Allowance
      </p>
      {TABS.map(([to, label, icon]) => (
        <Link key={to} to={to} aria-current={to === here ? 'page' : undefined}>
          <Svg stroke={1.9}>{ICONS[icon]}</Svg>
          {label}
        </Link>
      ))}
      <Link className="account" to="/account" aria-current={here === '/account' ? 'page' : undefined}>
        <span className="avatar" aria-hidden="true">
          {initial(name)}
        </span>
        <span className="sr-only">Account: </span>
        {name}
      </Link>
    </nav>
  )
}
