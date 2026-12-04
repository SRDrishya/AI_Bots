import { useCallback, useEffect, useState } from 'react'
import { api } from '../api.js'
import AskChat from '../components/AskChat.jsx'
import DietFilter, { useDietPreference } from '../components/DietFilter.jsx'
import { ASK_MESSAGES } from '../messages.js'

const shortDate = (iso) => new Date(iso).toLocaleDateString(undefined, { day: 'numeric', month: 'short' })

/** Ask: your saved chats on the left, the open chat (or a new question) on the right. */
export default function AskPage({ onOpenRecipe }) {
  const [chats, setChats] = useState([])
  const [loadError, setLoadError] = useState('')
  const [chat, setChat] = useState(null)        // the open chat; null = a new question
  const [opening, setOpening] = useState(null)  // id of a chat being loaded
  const [diet, setDiet] = useDietPreference()
  const [suggestions, setSuggestions] = useState([])

  const refresh = useCallback(async () => {
    try {
      setChats(await api.chats())
      setLoadError('')
    } catch {
      setLoadError(ASK_MESSAGES.loadFailed)
    }
  }, [])

  useEffect(() => { refresh() }, [refresh])
  useEffect(() => { api.askQuestions().then(setSuggestions).catch(() => {}) }, [])

  const open = async (id) => {
    setOpening(id)
    try {
      setChat(await api.chat(id))
    } catch {
      refresh()   // it may have been deleted in another tab
    } finally {
      setOpening(null)
    }
  }

  const remove = async (id) => {
    if (!window.confirm(ASK_MESSAGES.confirmDelete)) return
    try {
      await api.deleteChat(id)
    } catch {
      // already gone: the refresh below shows what's left
    }
    if (chat?.id === id) setChat(null)
    refresh()
  }

  const answered = (updated) => {
    setChat(updated)
    refresh()
  }

  const openRecipe = async (ref) => {
    try {
      onOpenRecipe(await api.recipe(ref.library, ref.id))
    } catch {
      // the recipe was removed since; nothing to open
    }
  }

  const general = !chat || chat.kind === 'general'
  return (
    <>
      <section className="page-head">
        <h1>{ASK_MESSAGES.title}</h1>
        <p className="intro">{ASK_MESSAGES.intro}</p>
      </section>

      <div className="library-split ask-split">
        <div className="library-list">
          <button type="button" className="btn btn-primary new-chat" onClick={() => setChat(null)}>
            {ASK_MESSAGES.newChat}
          </button>
          <h2 className="history-title">{ASK_MESSAGES.history}</h2>
          {loadError && <div className="notice">{loadError}</div>}
          {!loadError && chats.length === 0 && <div className="empty">{ASK_MESSAGES.noHistory}</div>}
          {chats.length > 0 && (
            <ul className="recipe-list chat-list">
              {chats.map((item) => (
                <li key={item.id} className={chat?.id === item.id ? 'selected' : ''}>
                  <button
                    type="button"
                    className="recipe-row"
                    aria-current={chat?.id === item.id ? 'true' : undefined}
                    disabled={opening === item.id}
                    onClick={() => open(item.id)}
                  >
                    <span className="row-title">{item.kind === 'recipe' ? '📖 ' : '💬 '}{item.title}</span>
                    <span className="chat-meta">
                      {ASK_MESSAGES.questions(item.questions)} · {shortDate(item.updated_at)}
                    </span>
                  </button>
                  <button
                    type="button"
                    className="bookmark chat-delete"
                    aria-label={`${ASK_MESSAGES.deleteChat}: ${item.title}`}
                    title={ASK_MESSAGES.deleteChat}
                    onClick={() => remove(item.id)}
                  >
                    ×
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>

        <div className="library-panel">
          <article className="recipe-panel ask-panel">
            <div className="ask-panel-head">
              {chat?.recipe ? (
                <h2>
                  <span className="ask-about">{ASK_MESSAGES.aboutLabel}</span>{' '}
                  <button type="button" className="link-btn" onClick={() => openRecipe(chat.recipe)}>
                    📖 {chat.recipe.title}
                  </button>
                </h2>
              ) : <h2>{chat ? chat.title : ASK_MESSAGES.newTitle}</h2>}
              {general && <DietFilter value={diet} onChange={setDiet} />}
            </div>
            {!chat && <p className="ask-start">{ASK_MESSAGES.start}</p>}
            <AskChat
              chat={chat}
              onChat={answered}
              diet={general ? diet : 'any'}
              suggestions={suggestions}
              placeholder={ASK_MESSAGES.placeholder}
              onOpenRecipe={openRecipe}
              autoFocus
            />
          </article>
        </div>
      </div>
    </>
  )
}
