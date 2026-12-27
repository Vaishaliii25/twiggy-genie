/** The Twiggy mark: a small twig with three leaves. */
export function Twig() {
  return (
    <svg className="logo" viewBox="0 0 32 32" aria-hidden="true">
      <path d="M8 28C10 20 14 13 22 7" stroke="#f5b700" strokeWidth="2.6" strokeLinecap="round" fill="none" />
      <g fill="#f5b700">
        <path d="M21 9c-1-5 3-8 9-7 0 6-4 9-9 7z" />
        <path d="M15 15C9 16 5 12 5 6c6 0 10 3 10 9z" />
        <path d="M13 21c3-5 9-6 14-3-3 5-9 7-14 3z" />
      </g>
    </svg>
  )
}
