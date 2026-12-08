'use client'

import { useState } from 'react'
import { Plus, MessageSquare, X, Pencil, Check, XCircle } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { ScrollArea } from '@/components/ui/scroll-area'
import type { Conversation } from '@/lib/api'
import { cn } from '@/lib/utils'
import { api } from '@/lib/api'
import { useToast } from '@/hooks/use-toast'

interface ChatSidebarProps {
  conversations: Conversation[]
  currentTheme: string | null
  onSelectConversation: (theme: string) => void
  onNewConversation: () => void
  onConversationRenamed: () => void
  isOpen: boolean
  onClose: () => void
}

export function ChatSidebar({
  conversations,
  currentTheme,
  onSelectConversation,
  onNewConversation,
  onConversationRenamed,
  isOpen,
  onClose,
}: ChatSidebarProps) {
  const { toast } = useToast()
  const [editingTheme, setEditingTheme] = useState<string | null>(null)
  const [editingTitle, setEditingTitle] = useState('')

  const handleStartEdit = (conversation: Conversation) => {
    setEditingTheme(conversation.theme)
    setEditingTitle(conversation.title)
  }

  const handleCancelEdit = () => {
    setEditingTheme(null)
    setEditingTitle('')
  }

  const handleSaveEdit = async () => {
    if (!editingTheme || !editingTitle.trim()) return

    try {
      await api.updateConversation(editingTheme, editingTitle.trim())
      setEditingTheme(null)
      setEditingTitle('')
      onConversationRenamed()
      toast({ title: '修改成功' })
    } catch (error) {
      toast({
        title: '修改失败',
        description: error instanceof Error ? error.message : '请重试',
        variant: 'destructive',
      })
    }
  }

  const handleKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === 'Enter') {
      handleSaveEdit()
    } else if (e.key === 'Escape') {
      handleCancelEdit()
    }
  }

  return (
    <>
      {/* Mobile Overlay */}
      {isOpen && (
        <div
          className="fixed inset-0 bg-background/80 backdrop-blur-sm z-40 md:hidden"
          onClick={onClose}
        />
      )}

      {/* Sidebar */}
      <aside
        className={cn(
          'fixed md:relative inset-y-0 left-0 z-50 w-72 bg-sidebar-background border-r border-sidebar-border flex flex-col transition-transform duration-300 md:translate-x-0',
          isOpen ? 'translate-x-0' : '-translate-x-full'
        )}
      >
        {/* Header */}
        <div className="flex items-center justify-between p-4 border-b border-sidebar-border">
          <h2 className="font-semibold text-sidebar-foreground">会话列表</h2>
          <div className="flex items-center gap-2">
            <Button
              variant="ghost"
              size="icon"
              onClick={onNewConversation}
              className="text-sidebar-foreground hover:bg-sidebar-accent"
            >
              <Plus className="h-5 w-5" />
              <span className="sr-only">新建会话</span>
            </Button>
            <Button
              variant="ghost"
              size="icon"
              onClick={onClose}
              className="md:hidden text-sidebar-foreground hover:bg-sidebar-accent"
            >
              <X className="h-5 w-5" />
              <span className="sr-only">关闭侧边栏</span>
            </Button>
          </div>
        </div>

        {/* Conversation List */}
        <ScrollArea className="flex-1">
          <div className="p-2 space-y-1">
            {conversations.length === 0 ? (
              <div className="text-center py-8 text-sidebar-foreground/60">
                <MessageSquare className="h-8 w-8 mx-auto mb-2 opacity-50" />
                <p className="text-sm">暂无会话</p>
                <p className="text-xs mt-1">点击上方按钮开始新对话</p>
              </div>
            ) : (
              conversations.map((conversation) => (
                <div
                  key={conversation.theme}
                  className={cn(
                    'w-full flex items-center gap-2 px-3 py-2.5 rounded-lg transition-colors group',
                    currentTheme === conversation.theme
                      ? 'bg-sidebar-accent text-sidebar-accent-foreground'
                      : 'text-sidebar-foreground hover:bg-sidebar-accent/50'
                  )}
                >
                  <MessageSquare className="h-4 w-4 shrink-0" />

                  {editingTheme === conversation.theme ? (
                    // Edit mode
                    <div className="flex-1 flex items-center gap-1">
                      <Input
                        value={editingTitle}
                        onChange={(e) => setEditingTitle(e.target.value)}
                        onKeyDown={handleKeyDown}
                        className="h-7 text-sm bg-background"
                        autoFocus
                      />
                      <Button
                        variant="ghost"
                        size="icon"
                        className="h-7 w-7 shrink-0"
                        onClick={handleSaveEdit}
                      >
                        <Check className="h-4 w-4" />
                      </Button>
                      <Button
                        variant="ghost"
                        size="icon"
                        className="h-7 w-7 shrink-0"
                        onClick={handleCancelEdit}
                      >
                        <XCircle className="h-4 w-4" />
                      </Button>
                    </div>
                  ) : (
                    // View mode
                    <>
                      <button
                        onClick={() => onSelectConversation(conversation.theme)}
                        className="flex-1 min-w-0 text-left"
                      >
                        <p className="text-sm font-medium truncate">
                          {conversation.title}
                        </p>
                        <p className="text-xs opacity-60 truncate">
                          {new Date(conversation.updatedAt).toLocaleDateString('zh-CN')}
                        </p>
                      </button>
                      <Button
                        variant="ghost"
                        size="icon"
                        className="h-7 w-7 shrink-0 opacity-0 group-hover:opacity-100 hover:opacity-100"
                        onClick={() => handleStartEdit(conversation)}
                      >
                        <Pencil className="h-4 w-4" />
                      </Button>
                    </>
                  )}
                </div>
              ))
            )}
          </div>
        </ScrollArea>
      </aside>
    </>
  )
}
