'use client'

import { useEffect, useState } from 'react'
import { ChevronLeft, ChevronRight } from 'lucide-react'
import { Navbar } from '@/components/navbar'
import { MovieCard } from '@/components/movie-card'
import { api, type Movie } from '@/lib/api'
import { useAuth } from '@/lib/auth-context'
import { Skeleton } from '@/components/ui/skeleton'
import { Button } from '@/components/ui/button'
import { useToast } from '@/hooks/use-toast'

function MovieSectionSkeleton() {
  return (
    <div className="space-y-4">
      <Skeleton className="h-7 w-40 bg-secondary" />
      <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-5 gap-4">
        {Array.from({ length: 10 }).map((_, i) => (
          <div key={i} className="space-y-2">
            <Skeleton className="aspect-[2/3] rounded-lg bg-secondary" />
            <Skeleton className="h-4 w-3/4 bg-secondary" />
            <Skeleton className="h-3 w-1/2 bg-secondary" />
          </div>
        ))}
      </div>
    </div>
  )
}

export default function HomePage() {
  const { isAuthenticated, isLoading: authLoading } = useAuth()
  const { toast } = useToast()
  const [topRated, setTopRated] = useState<Movie[]>([])
  const [popular, setPopular] = useState<Movie[]>([])
  const [recommendations, setRecommendations] = useState<Movie[]>([])
  const [isLoading, setIsLoading] = useState(true)

  // Pagination state
  const [topRatedPage, setTopRatedPage] = useState(0)
  const [popularPage, setPopularPage] = useState(0)
  const [recommendationsPage, setRecommendationsPage] = useState(0)
  const [topRatedHasMore, setTopRatedHasMore] = useState(true)
  const [popularHasMore, setPopularHasMore] = useState(true)
  const [recommendationsHasMore, setRecommendationsHasMore] = useState(true)

  useEffect(() => {
    async function fetchMovies() {
      setIsLoading(true)
      try {
        const [topRatedData, popularData, recommendationsData] = await Promise.all([
          api.getTopRated(10, 0),
          api.getMostPopular(10, 0),
          isAuthenticated ? api.getRecommendations(10, 0) : Promise.resolve({ movies: [], hasMore: false }),
        ])
        setTopRated(topRatedData.movies)
        setTopRatedHasMore(topRatedData.hasMore)
        setPopular(popularData.movies)
        setPopularHasMore(popularData.hasMore)
        setRecommendations(recommendationsData.movies)
        setRecommendationsHasMore(recommendationsData.hasMore)
      } catch (error) {
        console.error('Failed to fetch movies:', error)
      } finally {
        setIsLoading(false)
      }
    }

    if (!authLoading) {
      fetchMovies()
    }
  }, [isAuthenticated, authLoading])

  const goToRecommendationsPage = async (page: number) => {
    if (page < 0) {
      toast({ title: '已经是第一页', variant: 'destructive' })
      return
    }
    try {
      const data = await api.getRecommendations(10, page)
      if (data.movies.length === 0) {
        toast({ title: '已经是最后一页', variant: 'destructive' })
        return
      }
      setRecommendations(data.movies)
      setRecommendationsHasMore(data.hasMore)
      setRecommendationsPage(page)
    } catch (error) {
      console.error('Failed to load recommendations:', error)
    }
  }

  const goToTopRatedPage = async (page: number) => {
    if (page < 0) {
      toast({ title: '已经是第一页', variant: 'destructive' })
      return
    }
    try {
      const data = await api.getTopRated(10, page)
      if (data.movies.length === 0) {
        toast({ title: '已经是最后一页', variant: 'destructive' })
        return
      }
      setTopRated(data.movies)
      setTopRatedHasMore(data.hasMore)
      setTopRatedPage(page)
    } catch (error) {
      console.error('Failed to load top rated:', error)
    }
  }

  const goToPopularPage = async (page: number) => {
    if (page < 0) {
      toast({ title: '已经是第一页', variant: 'destructive' })
      return
    }
    try {
      const data = await api.getMostPopular(10, page)
      if (data.movies.length === 0) {
        toast({ title: '已经是最后一页', variant: 'destructive' })
        return
      }
      setPopular(data.movies)
      setPopularHasMore(data.hasMore)
      setPopularPage(page)
    } catch (error) {
      console.error('Failed to load popular:', error)
    }
  }

  return (
    <div className="min-h-screen bg-background">
      <Navbar />

      <main className="container mx-auto px-4 py-8 space-y-10">
        {/* Hero Section */}
        <section className="relative rounded-2xl overflow-hidden bg-gradient-to-r from-secondary to-background p-8 md:p-12">
          <div className="max-w-2xl">
            <h1 className="text-3xl md:text-4xl font-bold text-foreground mb-4">
              发现你的下一部最爱电影
            </h1>
            <p className="text-muted-foreground text-lg mb-6">
              通过 AI 智能推荐，探索海量电影资源，找到最适合你的观影选择。
            </p>
            {!isAuthenticated && (
              <a
                href="/register"
                className="inline-flex items-center justify-center px-6 py-3 rounded-lg bg-primary text-primary-foreground font-medium hover:bg-primary/90 transition-colors"
              >
                立即开始
              </a>
            )}
          </div>
          <div className="absolute right-0 top-0 bottom-0 w-1/3 bg-gradient-to-l from-primary/10 to-transparent pointer-events-none" />
        </section>

        {/* Recommendations for logged-in users */}
        {isAuthenticated && (
          isLoading ? (
            <MovieSectionSkeleton />
          ) : (
            <section className="space-y-4">
              <div className="flex items-center justify-between">
                <h2 className="text-xl font-semibold text-foreground">为你推荐</h2>
                <div className="flex items-center gap-2">
                  <Button
                    variant="ghost"
                    size="icon"
                    onClick={() => goToRecommendationsPage(recommendationsPage - 1)}
                    disabled={recommendationsPage === 0}
                  >
                    <ChevronLeft className="h-4 w-4" />
                  </Button>
                  <span className="text-sm text-muted-foreground">
                    第 {recommendationsPage + 1} 页
                  </span>
                  <Button
                    variant="ghost"
                    size="icon"
                    onClick={() => goToRecommendationsPage(recommendationsPage + 1)}
                    disabled={!recommendationsHasMore}
                  >
                    <ChevronRight className="h-4 w-4" />
                  </Button>
                </div>
              </div>
              <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-5 gap-4">
                {recommendations.map((movie, index) => (
                  <MovieCard
                    key={`recommend-${movie.id}-${recommendationsPage}`}
                    movie={movie}
                  />
                ))}
              </div>
            </section>
          )
        )}

        {/* Top Rated */}
        {isLoading ? (
          <MovieSectionSkeleton />
        ) : (
          <section className="space-y-4">
            <div className="flex items-center justify-between">
              <h2 className="text-xl font-semibold text-foreground">最高评分</h2>
              <div className="flex items-center gap-2">
                <Button
                  variant="ghost"
                  size="icon"
                  onClick={() => goToTopRatedPage(topRatedPage - 1)}
                  disabled={topRatedPage === 0}
                >
                  <ChevronLeft className="h-4 w-4" />
                </Button>
                <span className="text-sm text-muted-foreground">
                  第 {topRatedPage + 1} 页
                </span>
                <Button
                  variant="ghost"
                  size="icon"
                  onClick={() => goToTopRatedPage(topRatedPage + 1)}
                  disabled={!topRatedHasMore}
                >
                  <ChevronRight className="h-4 w-4" />
                </Button>
              </div>
            </div>
            <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-5 gap-4">
              {topRated.map((movie, index) => (
                <MovieCard
                  key={`toprated-${movie.id}-${topRatedPage}`}
                  movie={movie}
                  rank={topRatedPage * 10 + index + 1}
                />
              ))}
            </div>
          </section>
        )}

        {/* Most Popular */}
        {isLoading ? (
          <MovieSectionSkeleton />
        ) : (
          <section className="space-y-4">
            <div className="flex items-center justify-between">
              <h2 className="text-xl font-semibold text-foreground">最热门</h2>
              <div className="flex items-center gap-2">
                <Button
                  variant="ghost"
                  size="icon"
                  onClick={() => goToPopularPage(popularPage - 1)}
                  disabled={popularPage === 0}
                >
                  <ChevronLeft className="h-4 w-4" />
                </Button>
                <span className="text-sm text-muted-foreground">
                  第 {popularPage + 1} 页
                </span>
                <Button
                  variant="ghost"
                  size="icon"
                  onClick={() => goToPopularPage(popularPage + 1)}
                  disabled={!popularHasMore}
                >
                  <ChevronRight className="h-4 w-4" />
                </Button>
              </div>
            </div>
            <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-5 gap-4">
              {popular.map((movie, index) => (
                <MovieCard
                  key={`popular-${movie.id}-${popularPage}`}
                  movie={movie}
                  rank={popularPage * 10 + index + 1}
                />
              ))}
            </div>
          </section>
        )}
      </main>

      {/* Footer */}
      <footer className="border-t border-border py-8 mt-16">
        <div className="container mx-auto px-4 text-center text-muted-foreground text-sm">
          <p>慕语 CineWhisper · 把想看的电影，聊出来。</p>
        </div>
      </footer>
    </div>
  )
}
