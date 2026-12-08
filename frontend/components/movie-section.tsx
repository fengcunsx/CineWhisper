'use client'

import { MovieCard } from './movie-card'
import type { Movie } from '@/lib/api'

interface MovieSectionProps {
  title: string
  movies: Movie[]
  showRank?: boolean
}

export function MovieSection({ title, movies, showRank = false }: MovieSectionProps) {
  if (!movies.length) return null

  return (
    <section className="space-y-4">
      <h2 className="text-xl font-semibold text-foreground">{title}</h2>
      <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-5 gap-4">
        {movies.map((movie, index) => (
          <MovieCard
            key={movie.id}
            movie={movie}
            rank={showRank ? index + 1 : undefined}
          />
        ))}
      </div>
    </section>
  )
}
