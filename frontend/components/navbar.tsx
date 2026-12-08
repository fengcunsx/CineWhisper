'use client'

import React from "react"

import Link from 'next/link'
import { useRouter } from 'next/navigation'
import { Search, MessageSquare, LogOut, User } from 'lucide-react'
import { BrandMark } from '@/components/brand-mark'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import { useAuth } from '@/lib/auth-context'
import { useState } from 'react'

export function Navbar() {
  const { user, logout, isAuthenticated } = useAuth()
  const router = useRouter()
  const [searchQuery, setSearchQuery] = useState('')

  const handleSearch = (e: React.FormEvent) => {
    e.preventDefault()
    if (searchQuery.trim()) {
      router.push(`/search?q=${encodeURIComponent(searchQuery.trim())}`)
    }
  }

  const handleLogout = () => {
    logout()
    router.push('/login')
  }

  return (
    <header className="sticky top-0 z-50 w-full border-b border-border bg-background/95 backdrop-blur supports-[backdrop-filter]:bg-background/60">
      <div className="container mx-auto flex h-16 items-center justify-between px-4">
        <Link href="/" className="flex items-center gap-2">
          <BrandMark className="h-8 w-8 text-primary" />
          <span className="text-xl font-bold text-foreground">慕语</span>
          <span className="hidden sm:inline text-xs text-muted-foreground">CineWhisper</span>
        </Link>

        <form onSubmit={handleSearch} className="hidden md:flex items-center flex-1 max-w-md mx-8">
          <div className="relative w-full">
            <Search className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-muted-foreground" />
            <Input
              type="text"
              placeholder="搜索电影..."
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              className="w-full pl-10 bg-secondary border-border text-foreground placeholder:text-muted-foreground"
            />
          </div>
        </form>

        <nav className="flex items-center gap-4">
          <Link href="/credits" className="text-sm text-muted-foreground hover:text-foreground">
            关于
          </Link>
          {isAuthenticated ? (
            <>
              <Link href="/chat">
                <Button variant="ghost" size="icon" className="text-foreground hover:bg-secondary">
                  <MessageSquare className="h-5 w-5" />
                  <span className="sr-only">AI 聊天</span>
                </Button>
              </Link>

              <DropdownMenu>
                <DropdownMenuTrigger asChild>
                  <Button variant="ghost" size="icon" className="text-foreground hover:bg-secondary">
                    <User className="h-5 w-5" />
                    <span className="sr-only">用户菜单</span>
                  </Button>
                </DropdownMenuTrigger>
                <DropdownMenuContent align="end" className="bg-popover border-border">
                  <DropdownMenuItem disabled className="text-muted-foreground">
                    {user?.username}
                  </DropdownMenuItem>
                  <DropdownMenuSeparator className="bg-border" />
                  <DropdownMenuItem onClick={handleLogout} className="text-foreground cursor-pointer">
                    <LogOut className="mr-2 h-4 w-4" />
                    退出登录
                  </DropdownMenuItem>
                </DropdownMenuContent>
              </DropdownMenu>
            </>
          ) : (
            <>
              <Link href="/login">
                <Button variant="ghost" className="text-foreground hover:bg-secondary">
                  登录
                </Button>
              </Link>
              <Link href="/register">
                <Button className="bg-primary text-primary-foreground hover:bg-primary/90">
                  注册
                </Button>
              </Link>
            </>
          )}
        </nav>
      </div>
    </header>
  )
}
