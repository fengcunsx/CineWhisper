import type { SVGProps } from 'react'

export function BrandMark(props: SVGProps<SVGSVGElement>) {
  return (
    <svg viewBox="0 0 64 64" fill="none" aria-hidden="true" {...props}>
      <path d="M14 12h36a5 5 0 0 1 5 5v27a5 5 0 0 1-5 5H30L19 57v-8h-5a5 5 0 0 1-5-5V17a5 5 0 0 1 5-5Z" fill="currentColor" fillOpacity=".08" stroke="currentColor" strokeWidth="3" strokeLinejoin="round" />
      <path d="M10 24h44M24 12l-7 12M39 12l-7 12M53 12l-7 12" stroke="currentColor" strokeWidth="3" />
      <path d="m28 30 13 8-13 8Z" fill="currentColor" />
    </svg>
  )
}
