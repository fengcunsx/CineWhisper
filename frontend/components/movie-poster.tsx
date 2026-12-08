'use client'

import Image, { type ImageProps } from 'next/image'
import { useState } from 'react'

type MoviePosterProps = Omit<ImageProps, 'src' | 'onError'> & { src?: string }

export function MoviePoster({ src, alt, ...props }: MoviePosterProps) {
  const [failedSrc, setFailedSrc] = useState<string | null>(null)
  const source = !src || failedSrc === src ? '/placeholder.svg' : src

  return (
    <Image
      {...props}
      src={source}
      alt={alt}
      onError={() => {
        if (source !== '/placeholder.svg') setFailedSrc(src || null)
      }}
    />
  )
}
