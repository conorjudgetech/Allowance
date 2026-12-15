import { type ReactNode } from 'react'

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

export const Problem = ({ text }: { text?: string }) =>
  text ? (
    <p className="error" role="alert">
      {text}
    </p>
  ) : null
