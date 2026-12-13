/** Local vector interpretation of the supplied overlapping-circle identity. */
export default function BrandMark({ className = 'brand-icon' }: { className?: string }) {
  return <svg className={className} viewBox="0 0 40 56" aria-hidden="true" focusable="false">
    <circle cx="20" cy="20" r="18" fill="currentColor" />
    <circle cx="20" cy="35" r="18" fill="var(--color-sky)" fillOpacity=".88" />
  </svg>
}
