'use client'

import { useEffect, useState, Suspense } from 'react'
import { useSearchParams } from 'next/navigation'
import { Navbar } from '@/components/navbar'
import { MovieCard } from '@/components/movie-card'
import { api, type Movie } from '@/lib/api'
import { Skeleton } from '@/components/ui/skeleton'
import { Search, ChevronLeft, ChevronRight } from 'lucide-react'
import { Button } from '@/components/ui/button'

function SearchContent() {
  const searchParams = useSearchParams()
  const query = searchParams.get('q') || ''
  const [movies, setMovies] = useState<Movie[]>([])
  const [isLoading, setIsLoading] = useState(false)
  const [page, setPage] = useState(0)
  const [hasMore, setHasMore] = useState(true)

  useEffect(() => {
    async function searchMovies() {
      if (!query) return
      setIsLoading(true)
      setPage(0)
      setHasMore(true)
      try {
        const data = await api.searchMovies(query, 0)
        setMovies(data.movies)
        setHasMore(data.hasMore)
      } catch (error) {
        console.error('Search failed:', error)
      } finally {
        setIsLoading(false)
      }
    }

    searchMovies()
  }, [query])

  const goToPage = async (newPage: number) => {
    if (newPage < 0) return
    setIsLoading(true)
    try {
      const data = await api.searchMovies(query, newPage)
      setMovies(data.movies)
      setHasMore(data.hasMore)
      setPage(newPage)
    } catch (error) {
      console.error('Search failed:', error)
    } finally {
      setIsLoading(false)
    }
  }

  return (
    <main className="container mx-auto px-4 py-8">
      <div className="mb-8">
        <h1 className="text-2xl font-bold text-foreground mb-2">
          搜索结果
        </h1>
        <p className="text-muted-foreground">
          关键词: &quot;{query}&quot;
        </p>
      </div>

      {isLoading ? (
        <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-5 gap-4">
          {Array.from({ length: 10 }).map((_, i) => (
            <div key={i} className="space-y-2">
              <Skeleton className="aspect-[2/3] rounded-lg bg-secondary" />
              <Skeleton className="h-4 w-3/4 bg-secondary" />
              <Skeleton className="h-3 w-1/2 bg-secondary" />
            </div>
          ))}
        </div>
      ) : movies.length > 0 ? (
        <>
          <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-5 gap-4">
            {movies.map((movie) => (
              <MovieCard key={movie.id} movie={movie} />
            ))}
          </div>

          <div className="flex items-center justify-center gap-4 mt-8">
            <Button
              variant="ghost"
              size="icon"
              onClick={() => goToPage(page - 1)}
              disabled={page === 0}
            >
              <ChevronLeft className="h-5 w-5" />
            </Button>
            <span className="text-muted-foreground">
              第 {page + 1} 页
            </span>
            <Button
              variant="ghost"
              size="icon"
              onClick={() => goToPage(page + 1)}
              disabled={!hasMore}
            >
              <ChevronRight className="h-5 w-5" />
            </Button>
          </div>
        </>
      ) : (
        <div className="flex flex-col items-center justify-center py-16 text-center">
          <Search className="h-16 w-16 text-muted-foreground mb-4" />
          <h2 className="text-xl font-semibold text-foreground mb-2">
            未找到相关电影
          </h2>
          <p className="text-muted-foreground">
            尝试使用不同的关键词搜索
          </p>
        </div>
      )}
    </main>
  )
}

export default function SearchPage() {
  return (
    <div className="min-h-screen bg-background">
      <Navbar />
      <Suspense fallback={
        <main className="container mx-auto px-4 py-8">
          <Skeleton className="h-8 w-40 mb-2 bg-secondary" />
          <Skeleton className="h-5 w-60 mb-8 bg-secondary" />
          <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-5 gap-4">
            {Array.from({ length: 10 }).map((_, i) => (
              <div key={i} className="space-y-2">
                <Skeleton className="aspect-[2/3] rounded-lg bg-secondary" />
                <Skeleton className="h-4 w-3/4 bg-secondary" />
                <Skeleton className="h-3 w-1/2 bg-secondary" />
              </div>
            ))}
          </div>
        </main>
      }>
        <SearchContent />
      </Suspense>
    </div>
  )
}
