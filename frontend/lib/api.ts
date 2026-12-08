const API_BASE_URL = process.env.NEXT_PUBLIC_API_URL || ''

export interface Movie {
  id: number
  title: string
  poster: string
  rating: number
  year: string
  director?: string
  actors?: string[]
  genres?: string[]
  releaseDate?: string
  reviews?: number
  description?: string
}

export interface Conversation {
  theme: string
  title: string
  updatedAt: string
}

export interface ChatMessage {
  id: string
  role: 'user' | 'assistant' | 'User' | 'AI' | 'ai'
  content: string
  timestamp: string
  themeId?: number
  movies?: Movie[]
}

export interface User {
  id: number
  username: string
  email: string
}

export interface Comment {
  ID?: number
  id?: number
  Content?: string
  content?: string
  Time?: string
  time?: string
  User?: {
    ID?: number
    id?: number
    Name?: string
    name?: string
    username?: string
  }
  user?: {
    ID?: number
    id?: number
    Name?: string
    name?: string
    username?: string
  }
}

class ApiClient {
  private isRefreshing = false
  private refreshSubscribers: Array<(token: string) => void> = []

  private getToken(): string | null {
    if (typeof window === 'undefined') return null
    return localStorage.getItem('token')
  }

  private getRefreshToken(): string | null {
    if (typeof window === 'undefined') return null
    return localStorage.getItem('refresh_token')
  }

  private subscribeTokenRefresh(callback: (token: string) => void) {
    this.refreshSubscribers.push(callback)
  }

  private onTokenRefreshed(token: string) {
    this.refreshSubscribers.forEach(callback => callback(token))
    this.refreshSubscribers = []
  }

  private async refreshTokens(): Promise<boolean> {
    if (this.isRefreshing) return false

    this.isRefreshing = true
    try {
      const refreshToken = this.getRefreshToken()
      if (!refreshToken) return false

      const response = await fetch(`${API_BASE_URL}/api/auth/refresh`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ refresh_token: refreshToken }),
      })

      if (!response.ok) return false

      const data = await response.json()
      localStorage.setItem('token', data.token)
      localStorage.setItem('refresh_token', data.refresh_token)
      this.onTokenRefreshed(data.token)
      return true
    } catch {
      return false
    } finally {
      this.isRefreshing = false
    }
  }

  private async request<T>(
    endpoint: string,
    options: RequestInit = {}
  ): Promise<T> {
    const token = this.getToken()
    const headers: HeadersInit = {
      'Content-Type': 'application/json',
      ...options.headers,
    }

    if (token) {
      ;(headers as Record<string, string>)['Authorization'] = `Bearer ${token}`
    }

    const response = await fetch(`${API_BASE_URL}${endpoint}`, {
      ...options,
      headers,
    })

    // If 401, try to refresh token and retry once
    if (response.status === 401) {
      const refreshed = await this.refreshTokens()
      if (refreshed) {
        const newToken = localStorage.getItem('token')
        if (newToken) {
          ;(headers as Record<string, string>)['Authorization'] = `Bearer ${newToken}`
          const retryResponse = await fetch(`${API_BASE_URL}${endpoint}`, {
            ...options,
            headers,
          })
          if (retryResponse.ok) {
            return retryResponse.json()
          }
        }
      }
      // Refresh failed or retry failed
      localStorage.removeItem('token')
      localStorage.removeItem('refresh_token')
      localStorage.removeItem('user')
      throw new Error('Unauthorized')
    }

    if (!response.ok) {
      const error = await response.json().catch(() => ({ message: 'Request failed' }))
      throw new Error(error.message || 'Request failed')
    }

    return response.json()
  }

  // Auth APIs
  async login(username: string, password: string): Promise<{ token: string; refresh_token: string; user: User }> {
    return this.request('/api/auth/login', {
      method: 'POST',
      body: JSON.stringify({ username, password }),
    })
  }

  async register(username: string, email: string, password: string): Promise<{ token: string; refresh_token: string; user: User }> {
    return this.request('/api/auth/register', {
      method: 'POST',
      body: JSON.stringify({ username, email, password }),
    })
  }

  // Movie APIs
  async getTopRated(limit: number = 10, page: number = 0): Promise<{ movies: Movie[]; hasMore: boolean }> {
    const data = await this.request<{ movies: Movie[]; page: number; hasMore: boolean }>(`/api/movies/top-rated?limit=${limit}&page=${page}`)
    return { movies: data.movies || [], hasMore: data.hasMore }
  }

  async getMostPopular(limit: number = 10, page: number = 0): Promise<{ movies: Movie[]; hasMore: boolean }> {
    const data = await this.request<{ movies: Movie[]; page: number; hasMore: boolean }>(`/api/movies/popular?limit=${limit}&page=${page}`)
    return { movies: data.movies || [], hasMore: data.hasMore }
  }

  async getRecommendations(limit: number = 10, page: number = 0): Promise<{ movies: Movie[]; hasMore: boolean }> {
    const data = await this.request<{ movies: Movie[]; page: number; hasMore: boolean }>(`/api/movies/recommendations?limit=${limit}&page=${page}`)
    return { movies: data.movies || [], hasMore: data.hasMore }
  }

  async searchMovies(query: string, page: number = 0, limit: number = 20): Promise<{ movies: Movie[]; hasMore: boolean }> {
    const data = await this.request<{ movies: Movie[]; hasMore: boolean }>(`/api/movies/search?q=${encodeURIComponent(query)}&page=${page}&limit=${limit}`)
    return { movies: data.movies || [], hasMore: data.hasMore }
  }

  async getMovieDetails(id: number): Promise<Movie> {
    return this.request(`/api/movies/${id}`)
  }

  async getComments(movieId: number, page: number = 0, limit: number = 20): Promise<{ data: Comment[]; total: number; hasMore: boolean }> {
    return this.request(`/api/movies/comments?movieId=${movieId}&page=${page}&limit=${limit}`)
  }

  async addComment(movieId: number, content: string): Promise<void> {
    const formData = new URLSearchParams()
    formData.append('movieId', movieId.toString())
    formData.append('content', content)
    await fetch(`${API_BASE_URL}/api/movies/comment`, {
      method: 'POST',
      headers: {
        'Authorization': `Bearer ${this.getToken()}`
      },
      body: formData
    })
  }

  async rateMovie(movieId: number, score: number): Promise<void> {
    const formData = new URLSearchParams()
    formData.append('movieId', movieId.toString())
    formData.append('score', score.toString())
    await fetch(`${API_BASE_URL}/api/movies/rate`, {
      method: 'POST',
      headers: {
        'Authorization': `Bearer ${this.getToken()}`
      },
      body: formData
    })
  }

  async getUserRating(movieId: number): Promise<number | null> {
    const data = await this.request<{ rating: number | null }>(`/api/movies/my-rating?movieId=${movieId}`)
    return data.rating
  }

  // Chat APIs
  async getConversations(): Promise<Conversation[]> {
    return this.request('/api/chat/conversations')
  }

  async getConversationMessages(theme: string): Promise<ChatMessage[]> {
    return this.request(`/api/chat/conversations/${encodeURIComponent(theme)}/messages`)
  }

  async sendMessage(theme: string, message: string): Promise<ChatMessage> {
    return this.request('/api/chat/send', {
      method: 'POST',
      body: JSON.stringify({ theme, message }),
    })
  }

  async createConversation(title: string): Promise<Conversation> {
    return this.request('/api/chat/conversations', {
      method: 'POST',
      body: JSON.stringify({ title }),
    })
  }

  async updateConversation(theme: string, title: string): Promise<void> {
    await this.request(`/api/chat/conversations/${encodeURIComponent(theme)}`, {
      method: 'PUT',
      body: JSON.stringify({ title }),
    })
  }
}

export const api = new ApiClient()
