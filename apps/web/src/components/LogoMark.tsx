export function LogoMark({
  size = 18,
  withDot = false,
}: {
  size?: number;
  withDot?: boolean;
}) {
  return (
    <svg
      aria-hidden
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={withDot ? 1.3 : 1.6}
      strokeLinejoin="round"
    >
      <rect x="6.5" y="6.5" width="11" height="11" />
      <rect x="6.5" y="6.5" width="11" height="11" transform="rotate(45 12 12)" />
      {withDot ? <circle cx="12" cy="12" r="2.2" /> : null}
    </svg>
  );
}

export function Wordmark() {
  return (
    <div className="flex items-baseline gap-1.5">
      <span className="text-[15px] font-semibold tracking-[-0.01em]">Mizaj</span>
      <span lang="ur" className="font-urdu text-[13px] text-[var(--m-faint)]">
        مزاج
      </span>
    </div>
  );
}
