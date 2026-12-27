type Kind = 'dosa' | 'steamed' | 'curry' | 'rice' | 'noodles' | 'bun' | 'greens' | 'sweet' | 'fish'

/** First match wins, so "biryani" comes before the curries it may be named after. */
const KINDS: [RegExp, Kind][] = [
  [/dosa|paratha|bhature/i, 'dosa'],
  [/idli|vada$|vada \(|upma|pani puri/i, 'steamed'],
  [/biryani|rice|khichdi|thali/i, 'rice'],
  [/noodle|chinese/i, 'noodles'],
  [/salad|sprouts|bowl|healthy|bhel/i, 'greens'],
  [/pav|dabeli|roll|street/i, 'bun'],
  [/jamun|rasmalai|custard|chikki|brownie|dessert/i, 'sweet'],
  [/fish|prawn|crab|seafood/i, 'fish'],
  [/south indian/i, 'dosa'],
]

const DRAWINGS: Record<Kind, React.ReactNode> = {
  dosa: (
    <>
      <path d="M14 38 46 18q6-2 6 4L22 46q-8 2-8-8z" fill="#d98a2b" />
      <path d="M18 38 48 20M22 42l28-19" stroke="#b86a17" strokeWidth="1.5" />
      <circle cx="42" cy="43" r="6" fill="#fff7e2" />
      <circle cx="28" cy="20" r="5" fill="#c4431f" />
    </>
  ),
  steamed: (
    <>
      <circle cx="32" cy="32" r="19" fill="#6fa544" />
      <path d="M14 32h36" stroke="#558634" strokeWidth="1.5" />
      <g fill="#fffdf6" stroke="#e2d9c2">
        <circle cx="25" cy="27" r="9" />
        <circle cx="40" cy="27" r="9" />
      </g>
      <circle cx="32" cy="42" r="7" fill="#cf6a20" />
      <path d="M29 41q3-3 6 0" stroke="#5f8f2f" strokeWidth="2" fill="none" />
    </>
  ),
  curry: (
    <>
      <circle cx="32" cy="32" r="17" fill="#c8501c" />
      <g fill="#ffe9c4">
        <rect x="22" y="25" width="8" height="8" rx="2" transform="rotate(-12 26 29)" />
        <rect x="34" y="22" width="8" height="8" rx="2" transform="rotate(18 38 26)" />
        <rect x="31" y="36" width="8" height="8" rx="2" transform="rotate(8 35 40)" />
      </g>
      <path d="M22 40q3-4 6 0M42 34q3-3 5 1" stroke="#4d8b31" strokeWidth="2.5" fill="none" />
    </>
  ),
  rice: (
    <>
      <circle cx="32" cy="32" r="17" fill="#f3c44a" />
      <path
        d="m22 26 4 2m6-6 3 3m6 0-3 3M20 34l4-1m6 2 4-2m8 1 4 2M26 43l3-3m6 4 4-2"
        stroke="#fff6d8"
        strokeWidth="2.5"
      />
      <circle cx="37" cy="33" r="5" fill="#a94b1c" />
      <path d="M24 38q3-4 6 0" stroke="#4d8b31" strokeWidth="2.5" fill="none" />
    </>
  ),
  noodles: (
    <>
      <circle cx="32" cy="32" r="17" fill="#e9b04c" />
      <path
        d="M18 30q7-8 14 0t14 0M18 37q7-8 14 0t14 0M22 44q5-6 10 0t10 0M22 23q5-6 10 0t10 0"
        stroke="#fbe3a7"
        strokeWidth="2.5"
        fill="none"
      />
      <path d="m26 27 4 2m8 8 4-2" stroke="#4d8b31" strokeWidth="3" />
      <path d="M44 12 56 24M48 10l11 11" stroke="#8a4a22" strokeWidth="2" />
    </>
  ),
  bun: (
    <>
      <path d="M15 32q0-15 17-15t17 15z" fill="#d98a3a" />
      <path d="M15 33h34v3q-4 4-8 0-4 4-9 0-4 4-8 0-5 4-9 0z" fill="#5f9a3a" />
      <path d="M15 38h34q0 8-7 8H22q-7 0-7-8z" fill="#e2a052" />
      <path d="m25 23 2 1m6-3 2 1m4 4 2 1" stroke="#fff2d6" strokeWidth="2" />
    </>
  ),
  greens: (
    <>
      <circle cx="32" cy="32" r="17" fill="#7fb24a" />
      <path d="M20 34q4-12 12-4-6 8-12 4zM34 24q8-6 11 4-8 4-11-4zM30 42q6-8 14-2-6 8-14 2z" fill="#4d8b31" />
      <circle cx="27" cy="25" r="4" fill="#d8402a" />
      <circle cx="41" cy="35" r="3.5" fill="#d8402a" />
      <circle cx="32" cy="34" r="2.5" fill="#fff2d6" />
    </>
  ),
  sweet: (
    <>
      <circle cx="32" cy="32" r="17" fill="#f7d9a0" />
      <g fill="#8c3d17">
        <circle cx="26" cy="28" r="7" />
        <circle cx="40" cy="30" r="7" />
        <circle cx="31" cy="41" r="7" />
      </g>
      <path d="m24 26 3 1m11 1 3 1m-12 9 3 1" stroke="#cfe08a" strokeWidth="2.5" />
    </>
  ),
  fish: (
    <>
      <path d="M14 32q12-14 27-2l9-7v18l-9-7q-15 12-27-2z" fill="#d9772b" />
      <path d="M25 27q3 5 0 10M31 26q3 6 0 12" stroke="#f6c98c" strokeWidth="2" fill="none" />
      <circle cx="20" cy="31" r="1.5" fill="#3a1c08" />
      <path d="M38 46a7 7 0 0 1 12-4z" fill="#f2d64b" />
    </>
  ),
}

/** A drawing for a dish or cuisine, since the dataset has no photos. */
export function FoodArt({ name }: { name: string }) {
  const kind = KINDS.find(([words]) => words.test(name))?.[1] ?? 'curry'
  return (
    <span className={`art ${kind}`} aria-hidden="true">
      <svg viewBox="6 6 52 52" strokeLinecap="round">
        <circle cx="32" cy="32" r="25" fill="#fffaf0" />
        <circle cx="32" cy="32" r="21" fill="none" stroke="#e9dfca" strokeWidth="1.5" />
        {DRAWINGS[kind]}
      </svg>
    </span>
  )
}
