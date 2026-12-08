'use client'

import { useEffect, useState, useRef } from 'react'
import { useRouter } from 'next/navigation'
import Link from 'next/link'
import { Menu, Sparkles } from 'lucide-react'
import { BrandMark } from '@/components/brand-mark'
import { Button } from '@/components/ui/button'
import { ScrollArea } from '@/components/ui/scroll-area'
import { ChatSidebar } from '@/components/chat-sidebar'
import { ChatMessage } from '@/components/chat-message'
import { ChatInput } from '@/components/chat-input'
import { useAuth } from '@/lib/auth-context'
import { api, type Conversation, type ChatMessage as ChatMessageType } from '@/lib/api'
import { useToast } from '@/hooks/use-toast'

export default function ChatPage() {
  const { isAuthenticated, isLoading: authLoading } = useAuth()
  const router = useRouter()
  const { toast } = useToast()
  const scrollRef = useRef<HTMLDivElement>(null)
  const themeRef = useRef<string | null>(null) // Use ref to track latest theme
  const newlyCreatedThemeRef = useRef<string | null>(null)

  const [conversations, setConversations] = useState<Conversation[]>([])
  const [currentTheme, setCurrentTheme] = useState<string | null>(null)
  const [messages, setMessages] = useState<ChatMessageType[]>([])
  const [isLoadingConversations, setIsLoadingConversations] = useState(true)
  const [isLoadingMessages, setIsLoadingMessages] = useState(false)
  const [isSending, setIsSending] = useState(false)
  const [sidebarOpen, setSidebarOpen] = useState(false)

  // Keep themeRef in sync with currentTheme
  useEffect(() => {
    themeRef.current = currentTheme
  }, [currentTheme])

  // Check authentication
  useEffect(() => {
    if (!authLoading && !isAuthenticated) {
      router.push('/login')
    }
  }, [authLoading, isAuthenticated, router])

  // Fetch conversations on mount
  useEffect(() => {
    async function fetchConversations() {
      try {
        const data = await api.getConversations()
        setConversations(data)
        if (data.length > 0 && !currentTheme) {
          setCurrentTheme(data[0].theme)
        }
      } catch (error) {
        console.error('Failed to fetch conversations:', error)
      } finally {
        setIsLoadingConversations(false)
      }
    }

    if (isAuthenticated) {
      fetchConversations()
    }
  }, [isAuthenticated])

  // Fetch messages when conversation changes
  useEffect(() => {
    if (!currentTheme || currentTheme.startsWith('temp-')) {
      setIsLoadingMessages(false)
      return
    }
    // The first response already contains the live message and movie cards.
    // Persisted text history does not contain those cards; do not replace it.
    if (newlyCreatedThemeRef.current === currentTheme) {
      newlyCreatedThemeRef.current = null
      return
    }
    let cancelled = false
    async function fetchMessages() {
      setIsLoadingMessages(true)
      try {
        const data = await api.getConversationMessages(currentTheme!)
        if (!cancelled) setMessages(data)
      } catch (error) {
        console.error('Failed to fetch messages:', error)
      } finally {
        if (!cancelled) setIsLoadingMessages(false)
      }
    }

    fetchMessages()
    return () => { cancelled = true }
  }, [currentTheme])

  // Scroll to bottom on new messages
  useEffect(() => {
    if (scrollRef.current) {
      scrollRef.current.scrollTop = scrollRef.current.scrollHeight
    }
  }, [messages])

  const handleSelectConversation = (theme: string) => {
    setCurrentTheme(theme)
    setMessages([])
    setSidebarOpen(false)
  }

  const handleNewConversation = async () => {
    // Create a local temporary theme ID without calling backend
    // Real session will be created when user sends the first message
    const tempTheme = `temp-${Date.now()}`
    setCurrentTheme(tempTheme)
    setMessages([])
    setSidebarOpen(false)
  }

  const handleConversationRenamed = async () => {
    try {
      const data = await api.getConversations()
      setConversations(data)
    } catch (error) {
      console.error('Failed to refresh conversations:', error)
    }
  }

  const handleSendMessage = async (content: string) => {
    const themeToSend = themeRef.current
    if (!themeToSend || isSending) return

    // Optimistically add user message
    const userMessage: ChatMessageType = {
      id: Date.now().toString(),
      role: 'user',
      content,
      timestamp: new Date().toISOString(),
    }
    setMessages(prev => [...prev, userMessage])
    setIsSending(true)

    const isTempTheme = themeToSend.startsWith('temp-')

    try {
      const response = await api.sendMessage(themeToSend, content)
      console.log('[DEBUG] sendMessage response:', response)
      console.log('[DEBUG] isTempTheme:', isTempTheme, 'response.themeId:', response.themeId)
      // If using a temporary theme and backend returned a real theme ID, update currentTheme
      if (isTempTheme && response.themeId && response.themeId > 0) {
        const newTheme = response.themeId.toString()
        console.log('[DEBUG] Updating currentTheme to:', newTheme)
        newlyCreatedThemeRef.current = newTheme
        setCurrentTheme(newTheme)
        themeRef.current = newTheme // Sync ref immediately
        // Add to conversations list
        const newConversation: Conversation = {
          theme: newTheme,
          title: content.slice(0, 20) + (content.length > 20 ? '...' : ''),
          updatedAt: new Date().toISOString(),
        }
        setConversations(prev => [newConversation, ...prev])
      }
      setMessages(prev => [...prev, response])
    } catch (error) {
      toast({
        title: '发送失败',
        description: '消息发送失败，请重试',
        variant: 'destructive',
      })
      // Remove optimistic message on error
      setMessages(prev => prev.filter(m => m.id !== userMessage.id))
    } finally {
      setIsSending(false)
    }
  }

  if (authLoading) {
    return (
      <div className="h-screen flex items-center justify-center bg-background">
        <div className="animate-pulse text-muted-foreground">加载中...</div>
      </div>
    )
  }

  if (!isAuthenticated) {
    return null
  }

  return (
    <div className="h-screen flex bg-background">
      {/* Sidebar */}
      <ChatSidebar
        conversations={conversations}
        currentTheme={currentTheme}
        onSelectConversation={handleSelectConversation}
        onNewConversation={handleNewConversation}
        onConversationRenamed={handleConversationRenamed}
        isOpen={sidebarOpen}
        onClose={() => setSidebarOpen(false)}
      />

      {/* Main Content */}
      <div className="flex-1 flex flex-col min-w-0">
        {/* Header */}
        <header className="flex items-center justify-between h-14 px-4 border-b border-border bg-background shrink-0">
          <div className="flex items-center gap-3">
            <Button
              variant="ghost"
              size="icon"
              onClick={() => setSidebarOpen(true)}
              className="md:hidden text-foreground"
            >
              <Menu className="h-5 w-5" />
              <span className="sr-only">打开侧边栏</span>
            </Button>
            <Link href="/" className="flex items-center gap-2">
              <BrandMark className="h-6 w-6 text-primary" />
              <span className="font-semibold text-foreground">慕语 CineWhisper</span>
            </Link>
          </div>
          <div className="flex items-center gap-2 text-sm text-muted-foreground">
            <Sparkles className="h-4 w-4 text-primary" />
            <span>AI 电影推荐助手</span>
          </div>
        </header>

        {/* Messages Area */}
        <ScrollArea ref={scrollRef} className="flex-1">
          {isLoadingMessages ? (
            <div className="flex items-center justify-center h-full">
              <div className="animate-pulse text-muted-foreground">加载消息中...</div>
            </div>
          ) : messages.length === 0 ? (
            <div className="flex flex-col items-center justify-center h-full text-center px-4">
              <div className="w-16 h-16 rounded-full bg-primary/10 flex items-center justify-center mb-4">
                <Sparkles className="h-8 w-8 text-primary" />
              </div>
              <h2 className="text-xl font-semibold text-foreground mb-2">
                AI 电影推荐助手
              </h2>
              <p className="text-muted-foreground max-w-md">
                你好！我是慕语的 AI 助手。告诉我你喜欢什么类型的电影，或者描述一下你想看的电影，我会为你推荐最合适的选择。
              </p>
              <div className="mt-6 flex flex-wrap justify-center gap-2">
                {['推荐一部科幻电影', '最近有什么好看的喜剧片？', '我喜欢悬疑类型的电影'].map((suggestion) => (
                  <button
                    key={suggestion}
                    onClick={() => handleSendMessage(suggestion)}
                    className="px-4 py-2 rounded-full bg-secondary text-foreground text-sm hover:bg-secondary/80 transition-colors"
                  >
                    {suggestion}
                  </button>
                ))}
              </div>
            </div>
          ) : (
            <div className="max-w-4xl mx-auto">
              {messages.map((message) => (
                <ChatMessage key={message.id} message={message} />
              ))}
              {isSending && (
                <div className="flex gap-4 px-4 py-6 bg-secondary/30">
                  <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-secondary text-foreground">
                    <div className="h-4 w-4 animate-spin rounded-full border-2 border-foreground border-t-transparent" />
                  </div>
                  <div className="flex-1">
                    <p className="text-sm font-medium text-foreground">AI 助手</p>
                    <p className="text-muted-foreground mt-1">思考中...</p>
                  </div>
                </div>
              )}
            </div>
          )}
        </ScrollArea>

        {/* Input Area */}
        <ChatInput
          onSend={handleSendMessage}
          disabled={isSending || !currentTheme}
          placeholder={currentTheme ? '输入你的问题...' : '请先选择或创建一个会话'}
        />
      </div>
    </div>
  )
}
