'use client'

import { User, Bot } from 'lucide-react'
import Link from 'next/link'
import { MoviePoster } from '@/components/movie-poster'
import type { ChatMessage as ChatMessageType, Movie } from '@/lib/api'
import { cn } from '@/lib/utils'
import { Star } from 'lucide-react'

interface ChatMessageProps {
  message: ChatMessageType
}

function MovieCard({ movie }: { movie: Movie }) {
  return (
    <Link
      href={`/movie?id=${movie.id}`}
      className="group flex gap-3 p-3 rounded-lg bg-secondary/50 hover:bg-secondary/70 transition-colors"
    >
      <div className="relative w-16 h-24 shrink-0 overflow-hidden rounded bg-muted">
        <MoviePoster
          src={movie.poster || '/placeholder.svg'}
          alt={movie.title}
          width={64}
          height={96}
          className="w-full h-full object-cover"
        />
      </div>
      <div className="flex-1 min-w-0">
        <h4 className="text-sm font-medium text-foreground line-clamp-1 group-hover:text-primary">
          {movie.title}
        </h4>
        <div className="flex items-center gap-1 mt-1 text-primary">
          <Star className="h-3 w-3 fill-current" />
          <span className="text-xs font-medium">{movie.rating?.toFixed(1)}</span>
        </div>
        {movie.year && (
          <p className="text-xs text-muted-foreground mt-1">{movie.year}</p>
        )}
        {movie.genres && movie.genres.length > 0 && (
          <p className="text-xs text-muted-foreground mt-1 line-clamp-1">
            {movie.genres.join(', ')}
          </p>
        )}
      </div>
    </Link>
  )
}

export function ChatMessage({ message }: ChatMessageProps) {
  const isUser = message.role === 'user' || message.role === 'User'
  const showMovies = !isUser && message.movies && message.movies.length > 0

  return (
    <div
      className={cn(
        'flex gap-4 px-4 py-6',
        isUser ? 'bg-transparent' : 'bg-secondary/30'
      )}
    >
      <div
        className={cn(
          'flex h-8 w-8 shrink-0 items-center justify-center rounded-full',
          isUser ? 'bg-primary text-primary-foreground' : 'bg-secondary text-foreground'
        )}
      >
        {isUser ? <User className="h-4 w-4" /> : <Bot className="h-4 w-4" />}
      </div>
      <div className="flex-1 space-y-2 overflow-hidden">
        <p className="text-sm font-medium text-foreground">
          {isUser ? '你' : 'AI 助手'}
        </p>
        <div className="prose prose-invert max-w-none text-foreground leading-relaxed">
          {message.content.split('\n').map((line, i) => (
            <p key={i} className={cn(line === '' && 'h-4')}>
              {line}
            </p>
          ))}
        </div>
        {showMovies && (
          <div className="mt-4 space-y-2">
            <p className="text-xs text-muted-foreground font-medium">为你推荐：</p>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
              {message.movies!.map((movie) => (
                <MovieCard key={movie.id} movie={movie} />
              ))}
            </div>
          </div>
        )}
      </div>
    </div>
  )
}
