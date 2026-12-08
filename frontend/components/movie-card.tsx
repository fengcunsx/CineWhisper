'use client'

import Link from 'next/link'
import { MoviePoster } from '@/components/movie-poster'
import { Star } from 'lucide-react'
import type { Movie } from '@/lib/api'

interface MovieCardProps {
  movie: Movie
  rank?: number
}

export function MovieCard({ movie, rank }: MovieCardProps) {
  return (
    <Link href={`/movie?id=${movie.id}`} className="group block">
      <div className="relative aspect-[2/3] overflow-hidden rounded-lg bg-secondary">
        {rank && (
          <div className="absolute top-2 left-2 z-10 flex h-8 w-8 items-center justify-center rounded-full bg-primary text-sm font-bold text-primary-foreground">
            {rank}
          </div>
        )}
        <MoviePoster
          src={movie.poster || '/placeholder.svg'}
          alt={movie.title}
          fill
          className="object-cover transition-transform duration-300 group-hover:scale-105"
          sizes="(max-width: 768px) 50vw, (max-width: 1200px) 33vw, 20vw"
        />
        <div className="absolute inset-0 bg-gradient-to-t from-background/90 via-transparent to-transparent opacity-0 group-hover:opacity-100 transition-opacity duration-300" />
        <div className="absolute bottom-0 left-0 right-0 p-3 translate-y-full group-hover:translate-y-0 transition-transform duration-300">
          <div className="flex items-center gap-1 text-primary">
            <Star className="h-4 w-4 fill-current" />
            <span className="text-sm font-medium">{movie.rating.toFixed(1)}</span>
          </div>
        </div>
      </div>
      <div className="mt-2 space-y-1">
        <h3 className="text-sm font-medium text-foreground line-clamp-1 group-hover:text-primary transition-colors">
          {movie.title}
        </h3>
        <p className="text-xs text-muted-foreground">{movie.year}</p>
      </div>
    </Link>
  )
}
