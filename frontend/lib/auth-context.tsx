'use client'

import React, { createContext, useContext, useEffect, useState, useCallback, useRef } from 'react'
import type { User } from './api'

interface AuthContextType {
  user: User | null
  token: string | null
  isLoading: boolean
  login: (token: string, refreshToken: string, user: User) => void
  logout: () => void
  isAuthenticated: boolean
  refreshTokens: () => Promise<boolean>
}

const AuthContext = createContext<AuthContextType | undefined>(undefined)

const TOKEN_REFRESH_BEFORE_SECONDS = 60 * 5 // Refresh 5 minutes before expiry

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<User | null>(null)
  const [token, setToken] = useState<string | null>(null)
  const [isLoading, setIsLoading] = useState(true)
  const refreshTimerRef = useRef<NodeJS.Timeout | null>(null)

  const clearRefreshTimer = useCallback(() => {
    if (refreshTimerRef.current) {
      clearTimeout(refreshTimerRef.current)
      refreshTimerRef.current = null
    }
  }, [])

  const scheduleTokenRefresh = useCallback((expiresInSeconds: number) => {
    clearRefreshTimer()
    // Schedule refresh before expiry
    const refreshIn = (expiresInSeconds - TOKEN_REFRESH_BEFORE_SECONDS) * 1000
    if (refreshIn > 0) {
      refreshTimerRef.current = setTimeout(async () => {
        await refreshTokensInternal()
      }, refreshIn)
    }
  }, [clearRefreshTimer])

  const refreshTokensInternal = useCallback(async (): Promise<boolean> => {
    try {
      const refreshToken = localStorage.getItem('refresh_token')
      if (!refreshToken) {
        return false
      }

      const response = await fetch(`${process.env.NEXT_PUBLIC_API_URL || ''}/api/auth/refresh`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ refresh_token: refreshToken }),
      })

      if (!response.ok) {
        return false
      }

      const data = await response.json()
      localStorage.setItem('token', data.token)
      localStorage.setItem('refresh_token', data.refresh_token)
      setToken(data.token)

      // Schedule next refresh (assuming 1 hour expiry)
      scheduleTokenRefresh(60 * 60)
      return true
    } catch {
      return false
    }
  }, [scheduleTokenRefresh])

  const refreshTokens = useCallback(async (): Promise<boolean> => {
    return refreshTokensInternal()
  }, [refreshTokensInternal])

  useEffect(() => {
    const storedToken = localStorage.getItem('token')
    const storedRefreshToken = localStorage.getItem('refresh_token')
    const storedUser = localStorage.getItem('user')

    if (storedToken && storedUser) {
      setToken(storedToken)
      setUser(JSON.parse(storedUser))
      // Schedule refresh check (in production, decode JWT to get actual expiry)
      // For now, schedule a refresh check in 50 minutes
      scheduleTokenRefresh(60 * 50)
    }
    setIsLoading(false)

    return () => clearRefreshTimer()
  }, [clearRefreshTimer, scheduleTokenRefresh])

  const login = (newToken: string, newRefreshToken: string, newUser: User) => {
    localStorage.setItem('token', newToken)
    localStorage.setItem('refresh_token', newRefreshToken)
    localStorage.setItem('user', JSON.stringify(newUser))
    setToken(newToken)
    setUser(newUser)
    // Schedule refresh (assuming 1 hour expiry)
    scheduleTokenRefresh(60 * 50)
  }

  const logout = () => {
    clearRefreshTimer()
    localStorage.removeItem('token')
    localStorage.removeItem('refresh_token')
    localStorage.removeItem('user')
    setToken(null)
    setUser(null)
  }

  return (
    <AuthContext.Provider
      value={{
        user,
        token,
        isLoading,
        login,
        logout,
        isAuthenticated: !!token,
        refreshTokens,
      }}
    >
      {children}
    </AuthContext.Provider>
  )
}

export function useAuth() {
  const context = useContext(AuthContext)
  if (context === undefined) {
    throw new Error('useAuth must be used within an AuthProvider')
  }
  return context
}
