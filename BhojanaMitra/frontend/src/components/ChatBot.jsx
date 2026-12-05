import { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react'
import { api } from '../api.js'
import { ASK_MESSAGES } from '../messages.js'
import AskChat from './AskChat.jsx'
import DietFilter, { useDietPreference } from './DietFilter.jsx'

const ChatBotContext = createContext({ openChat: () => {}, askAbout: () => {} })

/** openChat(): open the chat bubble. askAbout(recipe): open it on that recipe's chat. */
export const useChatBot = () => useContext(ChatBotContext)

const shortDate = (iso) => new Date(iso).toLocaleDateString(undefined, { day: 'numeric', month: 'short' })

/** Your saved chats, inside the bubble. */
function ChatHistory({ currentId, onOpen, onClose }) {
  const [chats, setChats] = useState(null)
  const [error, setError] = useState('')

  const load = useCallback(() => {
    api.chats().then((list) => { setChats(list); setError('') }).catch(() => setError(ASK_MESSAGES.loadFailed))
  }, [])
  useEffect(() => { load() }, [load])

  const remove = async (id) => {
    if (!window.confirm(ASK_MESSAGES.confirmDelete)) return
    try { await api.deleteChat(id) } catch { /* already gone */ }
    onClose(id)
    load()
  }

  if (error) return <div className="notice">{error}</div>
  if (!chats) return null
  if (!chats.length) return <div className="empty">{ASK_MESSAGES.noHistory}</div>
  return (
    <ul className="recipe-list chat-list">
      {chats.map((item) => (
        <li key={item.id} className={item.id === currentId ? 'selected' : ''}>
          <button type="button" className="recipe-row" onClick={() => onOpen(item.id)}>
            <span className="row-title">{item.kind === 'recipe' ? '📖 ' : '💬 '}{item.title}</span>
            <span className="chat-meta">{ASK_MESSAGES.questions(item.questions)} · {shortDate(item.updated_at)}</span>
          </button>
          <button type="button" className="bookmark chat-delete" title={ASK_MESSAGES.deleteChat}
            aria-label={`${ASK_MESSAGES.deleteChat}: ${item.title}`} onClick={() => remove(item.id)}>×</button>
        </li>
      ))}
    </ul>
  )
}

/**
 * The chat bubble in the corner of every page: questions and answers about cooking, your saved
 * chats, and "Ask about this recipe" (askAbout) from any recipe.
 *   enabled: only when someone is signed in
 *   onBeforeAsk: called when a recipe asks to open the chat (the app closes its recipe pop-up,
 *                which would otherwise cover the bubble)
 *   onOpenRecipe: opens a recipe an answer points to
 */
export function ChatBotProvider({ enabled, onBeforeAsk, onOpenRecipe, children }) {
  const [open, setOpen] = useState(false)
  const [view, setView] = useState('chat')        // chat | history
  const [chat, setChat] = useState(null)          // the open chat; null = a new one
  const [recipe, setRecipe] = useState(null)      // a new chat about this recipe (before its first question)
  const [suggestions, setSuggestions] = useState([])
  const [loading, setLoading] = useState(false)
  const [diet, setDiet] = useDietPreference()
  const panelRef = useRef(null)

  const target = chat?.recipe ?? recipe            // the recipe this chat is about, if any
  const targetKey = target ? `${target.library}/${target.id}` : ''

  // Questions to start with: for the recipe, or general ones.
  useEffect(() => {
    if (!enabled || !open) return
    api.askQuestions(target).then(setSuggestions).catch(() => setSuggestions([]))
  }, [enabled, open, targetKey])   // eslint-disable-line react-hooks/exhaustive-deps

  const openChat = useCallback(() => { setOpen(true); setView('chat') }, [])

  const askAbout = useCallback(async (about) => {
    onBeforeAsk?.()
    setOpen(true)
    setView('chat')
    setLoading(true)
    const ref = { library: about.library, id: about.id, title: about.title }
    const found = await api.recipeChat(about.library, about.id).catch(() => null)
    setChat(found)
    setRecipe(found ? null : ref)
    setLoading(false)
  }, [onBeforeAsk])

  const newChat = () => { setChat(null); setRecipe(null); setView('chat') }

  const openSaved = async (id) => {
    setLoading(true)
    setView('chat')
    try {
      setChat(await api.chat(id))
      setRecipe(null)
    } catch {
      setView('history')
    } finally {
      setLoading(false)
    }
  }

  const openRecipe = async (ref) => {
    try { onOpenRecipe(await api.recipe(ref.library, ref.id)) } catch { /* removed since */ }
  }

  // Minimize on Esc, or on a click anywhere outside the panel. Not for clicks inside a recipe
  // pop-up (often opened from the chat, which should still be there afterwards) or on
  // "Ask about this recipe" (it opens the chat itself).
  useEffect(() => {
    if (!open) return undefined
    const closeOnEscape = (event) => {
      if (event.key === 'Escape' && panelRef.current?.contains(document.activeElement)) setOpen(false)
    }
    const closeOnOutside = (event) => {
      const target = event.target
      if (panelRef.current?.contains(target) || target.closest?.('dialog, .ask-open')) return
      setOpen(false)
    }
    document.addEventListener('keydown', closeOnEscape)
    document.addEventListener('pointerdown', closeOnOutside)
    return () => {
      document.removeEventListener('keydown', closeOnEscape)
      document.removeEventListener('pointerdown', closeOnOutside)
    }
  }, [open])

  const general = !target
  return (
    <ChatBotContext.Provider value={{ openChat, askAbout }}>
      {children}
      {enabled && !open && (
        <button type="button" className="chatbot-launcher" onClick={openChat} aria-label={ASK_MESSAGES.title}
          title={ASK_MESSAGES.title}>
          💬 <span>{ASK_MESSAGES.nav}</span>
        </button>
      )}
      {enabled && open && (
        <section className="chatbot" ref={panelRef} role="dialog" aria-label={ASK_MESSAGES.title}>
          <header className="chatbot-head">
            <div className="chatbot-title">
              <strong>🍲 {ASK_MESSAGES.title}</strong>
              {view === 'chat' && target && (
                <button type="button" className="link-btn chatbot-about" onClick={() => openRecipe(target)}>
                  {ASK_MESSAGES.aboutLabel} 📖 {target.title}
                </button>
              )}
            </div>
            <div className="chatbot-actions">
              <button type="button" onClick={() => setView(view === 'history' ? 'chat' : 'history')}
                aria-pressed={view === 'history'}>
                {view === 'history' ? ASK_MESSAGES.backToChat : ASK_MESSAGES.history}
              </button>
              <button type="button" onClick={newChat}>{ASK_MESSAGES.newChat}</button>
              <button type="button" className="chatbot-close" onClick={() => setOpen(false)}
                aria-label={ASK_MESSAGES.close}>×</button>
            </div>
          </header>

          <div className="chatbot-body">
            {view === 'history' && (
              <ChatHistory currentId={chat?.id} onOpen={openSaved}
                onClose={(id) => { if (chat?.id === id) newChat() }} />
            )}
            {view === 'chat' && !loading && (
              <>
                {general && (
                  <div className="chatbot-diet"><DietFilter value={diet} onChange={setDiet} /></div>
                )}
                {!chat && <p className="ask-start">{target ? ASK_MESSAGES.startRecipe : ASK_MESSAGES.start}</p>}
                <AskChat
                  chat={chat}
                  onChat={(updated) => { setChat(updated); setRecipe(null) }}
                  recipe={recipe}
                  diet={general ? diet : 'any'}
                  suggestions={suggestions}
                  placeholder={target ? ASK_MESSAGES.recipePlaceholder : ASK_MESSAGES.placeholder}
                  onOpenRecipe={openRecipe}
                  autoFocus
                />
              </>
            )}
          </div>
        </section>
      )}
    </ChatBotContext.Provider>
  )
}
