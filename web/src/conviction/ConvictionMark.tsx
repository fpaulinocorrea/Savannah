// The Conviction mark: a line that holds through the dip and keeps climbing, ending on the position you kept.
export default function ConvictionMark({ size = 32 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 512 512" aria-hidden="true" className="cv-mark">
      <rect width="512" height="512" rx="112" fill="var(--invest)" />
      <path d="M96 352 L196 268 L256 316 L392 176" fill="none" stroke="var(--on-invest)" strokeWidth="40" strokeLinecap="round" strokeLinejoin="round" />
      <circle cx="392" cy="176" r="44" fill="var(--on-invest)" />
      <path d="M96 416 H416" stroke="var(--on-invest)" strokeOpacity="0.4" strokeWidth="20" strokeLinecap="round" />
    </svg>
  )
}
