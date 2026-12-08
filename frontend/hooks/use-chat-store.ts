'use client'

import { useReducer, useCallback, useEffect } from 'react'
import type { Conversation, ChatMessage } from '@/lib/api'

interface ChatState {
  conversations: Conversation[]
  currentTheme: string | null
  messages: Record<string, ChatMessage[]>
  loading: Record<string, boolean>
  sending: boolean
  error: string | null
}

type ChatAction =
  | { type: 'SET_CONVERSATIONS'; payload: Conversation[] }
  | { type: 'SET_CURRENT_THEME'; payload: string | null }
  | { type: 'ADD_MESSAGE'; theme: string; message: ChatMessage }
  | { type: 'SET_MESSAGES'; theme: string; messages: ChatMessage[] }
  | { type: 'SET_LOADING'; theme: string; loading: boolean }
  | { type: 'SET_SENDING'; sending: boolean }
  | { type: 'SET_ERROR'; error: string | null }
  | { type: 'CLEAR_ERROR' }

function chatReducer(state: ChatState, action: ChatAction): ChatState {
  switch (action.type) {
    case 'SET_CONVERSATIONS':
      return { ...state, conversations: action.payload }

    case 'SET_CURRENT_THEME':
      return { ...state, currentTheme: action.payload }

    case 'ADD_MESSAGE':
      return {
        ...state,
        messages: {
          ...state.messages,
          [action.theme]: [...(state.messages[action.theme] || []), action.message],
        },
      }

    case 'SET_MESSAGES':
      return {
        ...state,
        messages: { ...state.messages, [action.theme]: action.messages },
      }

    case 'SET_LOADING':
      return {
        ...state,
        loading: { ...state.loading, [action.theme]: action.loading },
      }

    case 'SET_SENDING':
      return { ...state, sending: action.sending }

    case 'SET_ERROR':
      return { ...state, error: action.error }

    case 'CLEAR_ERROR':
      return { ...state, error: null }

    default:
      return state
  }
}

const initialState: ChatState = {
  conversations: [],
  currentTheme: null,
  messages: {},
  loading: {},
  sending: false,
  error: null,
}

interface UseChatStoreReturn {
  state: ChatState
  setConversations: (conversations: Conversation[]) => void
  setCurrentTheme: (theme: string | null) => void
  addMessage: (theme: string, message: ChatMessage) => void
  setMessages: (theme: string, messages: ChatMessage[]) => void
  setLoading: (theme: string, loading: boolean) => void
  setSending: (sending: boolean) => void
  setError: (error: string | null) => void
  clearError: () => void
  getMessages: (theme: string) => ChatMessage[]
  isLoading: (theme: string) => boolean
}

export function useChatStore(): UseChatStoreReturn {
  const [state, dispatch] = useReducer(chatReducer, initialState)

  const setConversations = useCallback((conversations: Conversation[]) => {
    dispatch({ type: 'SET_CONVERSATIONS', payload: conversations })
  }, [])

  const setCurrentTheme = useCallback((theme: string | null) => {
    dispatch({ type: 'SET_CURRENT_THEME', payload: theme })
  }, [])

  const addMessage = useCallback((theme: string, message: ChatMessage) => {
    dispatch({ type: 'ADD_MESSAGE', theme, message })
  }, [])

  const setMessages = useCallback((theme: string, messages: ChatMessage[]) => {
    dispatch({ type: 'SET_MESSAGES', theme, messages })
  }, [])

  const setLoading = useCallback((theme: string, loading: boolean) => {
    dispatch({ type: 'SET_LOADING', theme, loading })
  }, [])

  const setSending = useCallback((sending: boolean) => {
    dispatch({ type: 'SET_SENDING', sending })
  }, [])

  const setError = useCallback((error: string | null) => {
    dispatch({ type: 'SET_ERROR', error })
  }, [])

  const clearError = useCallback(() => {
    dispatch({ type: 'CLEAR_ERROR' })
  }, [])

  const getMessages = useCallback(
    (theme: string) => state.messages[theme] || [],
    [state.messages]
  )

  const isLoading = useCallback(
    (theme: string) => state.loading[theme] || false,
    [state.loading]
  )

  return {
    state,
    setConversations,
    setCurrentTheme,
    addMessage,
    setMessages,
    setLoading,
    setSending,
    setError,
    clearError,
    getMessages,
    isLoading,
  }
}
