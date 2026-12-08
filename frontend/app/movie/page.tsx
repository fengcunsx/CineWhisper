'use client'

import { useEffect, useState } from 'react'
import { useSearchParams, useRouter } from 'next/navigation'
import { MoviePoster } from '@/components/movie-poster'
import { ArrowLeft, Star, Calendar, Users, Film, MessageSquare, Send } from 'lucide-react'
import { Navbar } from '@/components/navbar'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { Textarea } from '@/components/ui/textarea'
import { StarRating } from '@/components/star-rating'
import { api, type Movie, type Comment } from '@/lib/api'
import { useAuth } from '@/lib/auth-context'
import { useToast } from '@/hooks/use-toast'

export default function MovieDetailPage() {
  const searchParams = useSearchParams()
  const router = useRouter()
  const { toast } = useToast()
  const { isAuthenticated } = useAuth()
  const movieId = searchParams.get('id')
  const [movie, setMovie] = useState<Movie | null>(null)
  const [isLoading, setIsLoading] = useState(true)

  // Comments state
  const [comments, setComments] = useState<Comment[]>([])
  const [isLoadingComments, setIsLoadingComments] = useState(false)
  const [commentContent, setCommentContent] = useState('')
  const [isSubmittingComment, setIsSubmittingComment] = useState(false)

  // Rating state
  const [userRating, setUserRating] = useState(0)
  const [pendingRating, setPendingRating] = useState(0)
  const [isSubmittingRating, setIsSubmittingRating] = useState(false)

  useEffect(() => {
    async function fetchMovie() {
      if (!movieId) return
      setIsLoading(true)
      try {
        const data = await api.getMovieDetails(Number(movieId))
        setMovie(data)
      } catch (error) {
        console.error('Failed to fetch movie:', error)
      } finally {
        setIsLoading(false)
      }
    }

    fetchMovie()
  }, [movieId])

  useEffect(() => {
    async function fetchUserRating() {
      if (!movieId || !isAuthenticated) return
      try {
        const rating = await api.getUserRating(Number(movieId))
        if (rating !== null) {
          setUserRating(rating)
        }
      } catch (error) {
        console.error('Failed to fetch user rating:', error)
      }
    }

    fetchUserRating()
  }, [movieId, isAuthenticated])

  useEffect(() => {
    async function fetchComments() {
      if (!movieId) return
      setIsLoadingComments(true)
      try {
        const data = await api.getComments(Number(movieId))
        setComments(data.data)
      } catch (error) {
        console.error('Failed to fetch comments:', error)
      } finally {
        setIsLoadingComments(false)
      }
    }

    fetchComments()
  }, [movieId])

  const handleRatingSelect = (rating: number) => {
    if (!isAuthenticated) {
      toast({
        title: '请先登录',
        description: '登录后才能评分',
        variant: 'destructive',
      })
      return
    }
    setPendingRating(rating)
  }

  const handleRatingSubmit = async () => {
    if (pendingRating === 0) return
    if (!movieId) return

    setIsSubmittingRating(true)
    const isUpdate = userRating > 0
    try {
      await api.rateMovie(Number(movieId), pendingRating)
      setUserRating(pendingRating)
      toast({
        title: isUpdate ? '评分已更新' : '评分成功',
        description: `你给这部电影打了 ${pendingRating} 分`,
      })
    } catch (error) {
      toast({
        title: '评分失败',
        description: error instanceof Error ? error.message : '请重试',
        variant: 'destructive',
      })
    } finally {
      setIsSubmittingRating(false)
    }
  }

  const handleCommentSubmit = async () => {
    if (!isAuthenticated) {
      toast({
        title: '请先登录',
        description: '登录后才能评论',
        variant: 'destructive',
      })
      return
    }
    if (!commentContent.trim() || !movieId) return

    setIsSubmittingComment(true)
    try {
      await api.addComment(Number(movieId), commentContent.trim())
      setCommentContent('')
      // Refresh comments
      const data = await api.getComments(Number(movieId))
      setComments(data.data)
      toast({
        title: '评论成功',
        description: '你的评论已发布',
      })
    } catch (error) {
      toast({
        title: '评论失败',
        description: error instanceof Error ? error.message : '请重试',
        variant: 'destructive',
      })
    } finally {
      setIsSubmittingComment(false)
    }
  }

  if (isLoading) {
    return (
      <div className="min-h-screen bg-background">
        <Navbar />
        <main className="container mx-auto px-4 py-8">
          <Skeleton className="h-8 w-24 mb-8 bg-secondary" />
          <div className="flex flex-col md:flex-row gap-8">
            <Skeleton className="w-full md:w-80 aspect-[2/3] rounded-xl bg-secondary" />
            <div className="flex-1 space-y-4">
              <Skeleton className="h-10 w-3/4 bg-secondary" />
              <Skeleton className="h-6 w-1/2 bg-secondary" />
              <Skeleton className="h-24 w-full bg-secondary" />
              <div className="flex gap-4">
                <Skeleton className="h-10 w-24 bg-secondary" />
                <Skeleton className="h-10 w-24 bg-secondary" />
              </div>
            </div>
          </div>
        </main>
      </div>
    )
  }

  if (!movie) {
    return (
      <div className="min-h-screen bg-background">
        <Navbar />
        <main className="container mx-auto px-4 py-8">
          <div className="flex flex-col items-center justify-center py-16 text-center">
            <Film className="h-16 w-16 text-muted-foreground mb-4" />
            <h2 className="text-xl font-semibold text-foreground mb-2">
              电影未找到
            </h2>
            <p className="text-muted-foreground mb-4">
              该电影可能已被移除或不存在
            </p>
            <Button onClick={() => router.push('/')} className="bg-primary text-primary-foreground">
              返回首页
            </Button>
          </div>
        </main>
      </div>
    )
  }

  return (
    <div className="min-h-screen bg-background">
      <Navbar />

      {/* Background Gradient */}
      <div className="absolute top-16 left-0 right-0 h-96 bg-gradient-to-b from-primary/5 to-transparent pointer-events-none" />

      <main className="container mx-auto px-4 py-8 relative">
        {/* Back Button */}
        <Button
          variant="ghost"
          onClick={() => router.back()}
          className="mb-8 text-muted-foreground hover:text-foreground"
        >
          <ArrowLeft className="h-4 w-4 mr-2" />
          返回
        </Button>

        <div className="flex flex-col md:flex-row gap-8">
          {/* Poster */}
          <div className="w-full md:w-80 shrink-0">
            <div className="relative aspect-[2/3] rounded-xl overflow-hidden bg-secondary shadow-2xl">
              <MoviePoster
                src={movie.poster || '/placeholder.svg'}
                alt={movie.title}
                fill
                className="object-cover"
                sizes="(max-width: 768px) 100vw, 320px"
                priority
              />
            </div>

            {/* Rating Section */}
            <div className="mt-6 p-4 rounded-lg bg-secondary/50 space-y-3">
              <h3 className="text-sm font-medium text-foreground">
                {userRating > 0 ? '修改评分' : '我的评分'}
              </h3>
              <div className="flex items-center gap-3">
                <StarRating value={pendingRating || userRating} onChange={handleRatingSelect} />
                <Button
                  size="sm"
                  onClick={handleRatingSubmit}
                  disabled={pendingRating === 0 || isSubmittingRating}
                  className="bg-primary text-primary-foreground hover:bg-primary/90"
                >
                  {isSubmittingRating ? '提交中...' : '提交'}
                </Button>
              </div>
              {pendingRating > 0 && pendingRating !== userRating && (
                <p className="text-xs text-muted-foreground">点击提交评分</p>
              )}
            </div>
          </div>

          {/* Details */}
          <div className="flex-1 space-y-6">
            <div>
              <h1 className="text-3xl md:text-4xl font-bold text-foreground mb-2">
                {movie.title}
              </h1>
              <div className="flex flex-wrap items-center gap-4 text-muted-foreground">
                <div className="flex items-center gap-1">
                  <Star className="h-5 w-5 text-primary fill-primary" />
                  <span className="text-lg font-semibold text-foreground">
                    {movie.rating.toFixed(1)}
                  </span>
                  {movie.reviews && (
                    <span className="text-sm">({movie.reviews} 评价)</span>
                  )}
                </div>
                <span className="text-border">|</span>
                <span>{movie.year}</span>
              </div>
            </div>

            {/* Info Cards */}
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              {movie.director && (
                <div className="flex items-start gap-3 p-4 rounded-lg bg-secondary/50">
                  <Film className="h-5 w-5 text-primary mt-0.5" />
                  <div>
                    <p className="text-sm text-muted-foreground">导演</p>
                    <p className="text-foreground font-medium">{movie.director}</p>
                  </div>
                </div>
              )}

              {movie.releaseDate && (
                <div className="flex items-start gap-3 p-4 rounded-lg bg-secondary/50">
                  <Calendar className="h-5 w-5 text-primary mt-0.5" />
                  <div>
                    <p className="text-sm text-muted-foreground">上映日期</p>
                    <p className="text-foreground font-medium">{movie.releaseDate}</p>
                  </div>
                </div>
              )}
            </div>

            {/* Genres */}
            {movie.genres && movie.genres.length > 0 && (
              <div className="space-y-2">
                <div className="flex items-center gap-2 text-muted-foreground">
                  <span className="font-medium text-foreground">电影类别</span>
                </div>
                <div className="flex flex-wrap gap-2">
                  {movie.genres.map((genre, index) => (
                    <span
                      key={index}
                      className="px-3 py-1 rounded-full bg-primary/20 text-primary text-sm"
                    >
                      {genre}
                    </span>
                  ))}
                </div>
              </div>
            )}

            {/* Actors */}
            {movie.actors && movie.actors.length > 0 && (
              <div className="space-y-2">
                <div className="flex items-center gap-2 text-muted-foreground">
                  <Users className="h-5 w-5 text-primary" />
                  <span className="font-medium text-foreground">主演</span>
                </div>
                <div className="flex flex-wrap gap-2">
                  {movie.actors.map((actor, index) => (
                    <span
                      key={index}
                      className="px-3 py-1 rounded-full bg-secondary text-sm text-foreground"
                    >
                      {actor}
                    </span>
                  ))}
                </div>
              </div>
            )}

            {/* Description */}
            {movie.description && (
              <div className="space-y-2">
                <h2 className="text-lg font-semibold text-foreground">简介</h2>
                <p className="text-muted-foreground leading-relaxed">
                  {movie.description}
                </p>
              </div>
            )}

            {/* Comments Section */}
            <div className="space-y-4 pt-6 border-t border-border">
              <div className="flex items-center gap-2">
                <MessageSquare className="h-5 w-5 text-primary" />
                <h2 className="text-lg font-semibold text-foreground">评论</h2>
              </div>

              {/* Comment Input */}
              {isAuthenticated ? (
                <div className="space-y-2">
                  <Textarea
                    placeholder="写下你的评论..."
                    value={commentContent}
                    onChange={(e) => setCommentContent(e.target.value)}
                    className="bg-secondary border-border text-foreground placeholder:text-muted-foreground"
                    rows={3}
                  />
                  <div className="flex justify-end">
                    <Button
                      onClick={handleCommentSubmit}
                      disabled={!commentContent.trim() || isSubmittingComment}
                      className="bg-primary text-primary-foreground hover:bg-primary/90"
                    >
                      <Send className="h-4 w-4 mr-2" />
                      {isSubmittingComment ? '发布中...' : '发布评论'}
                    </Button>
                  </div>
                </div>
              ) : (
                <div className="p-4 rounded-lg bg-secondary/50 text-center">
                  <p className="text-muted-foreground">
                    <Button variant="link" onClick={() => router.push('/login')} className="text-primary p-0">
                      登录
                    </Button>
                    后才能评论
                  </p>
                </div>
              )}

              {/* Comments List */}
              {isLoadingComments ? (
                <div className="space-y-4">
                  {[1, 2, 3].map((i) => (
                    <div key={i} className="space-y-2">
                      <Skeleton className="h-4 w-32 bg-secondary" />
                      <Skeleton className="h-16 w-full bg-secondary" />
                    </div>
                  ))}
                </div>
              ) : comments.length > 0 ? (
                <div className="space-y-4">
                  {comments.map((comment, index) => {
                    const commentId = comment.ID || comment.id || index
                    const content = comment.Content || comment.content || ''
                    const time = comment.Time || comment.time || ''
                    const username = comment.User?.Name || comment.User?.name || comment.user?.username || '匿名用户'
                    return (
                      <div key={`comment-${commentId}`} className="p-4 rounded-lg bg-secondary/30 space-y-2">
                        <div className="flex items-center justify-between">
                          <span className="font-medium text-foreground">
                            {username}
                          </span>
                          <span className="text-xs text-muted-foreground">
                            {time ? new Date(time).toLocaleDateString('zh-CN') : ''}
                          </span>
                        </div>
                        <p className="text-foreground/80">{content}</p>
                      </div>
                    )
                  })}
                </div>
              ) : (
                <div className="text-center py-8 text-muted-foreground">
                  <MessageSquare className="h-12 w-12 mx-auto mb-2 opacity-50" />
                  <p>暂无评论，来发表第一条评论吧</p>
                </div>
              )}
            </div>
          </div>
        </div>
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
