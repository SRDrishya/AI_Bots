import { useEffect, useRef, useState } from 'react'
import { api } from '../api.js'
import { ASK_MESSAGES, askError } from '../messages.js'

const MAX_QUESTION = 500
const sameRecipe = (a, b) => a && b && a.library === b.library && a.id === b.id
const refKey = (ref) => `${ref.library}/${ref.id}`
const plain = (text) => (text ?? '').toLowerCase().replace(/[?.!\s]+$/, '')

/** Questions you can tap to ask. */
function QuestionChips({ label, questions, onAsk, disabled }) {
  if (!questions?.length) return null
  return (
    <div className="question-chips">
      {label && <span className="question-chips-label">{label}</span>}
      {questions.map((question) => (
        <button type="button" key={question} disabled={disabled} onClick={() => onAsk(question)}>{question}</button>
      ))}
    </div>
  )
}

function RecipeChips({ recipes, onOpenRecipe, label }) {
  if (!recipes.length) return null
  return (
    <div className="answer-recipes">
      {label && <span>{label}</span>}
      {recipes.map((ref) => (onOpenRecipe
        ? <button type="button" key={refKey(ref)} className="recipe-chip" onClick={() => onOpenRecipe(ref)}>📖 {ref.title}</button>
        : <span key={refKey(ref)} className="recipe-chip">📖 {ref.title}</span>))}
    </div>
  )
}

const RATEABLE = new Set(['recipe', 'tip', 'general', 'ai'])

/** "Did this help? 👍 👎" under an answer. Answers once; the choice is kept with the chat. */
function Feedback({ message, onRate }) {
  const [busy, setBusy] = useState(false)
  if (!RATEABLE.has(message.kind)) return null
  if (message.feedback) return <div className="feedback done">{ASK_MESSAGES.thanks}</div>
  const rate = async (helpful) => {
    setBusy(true)
    try { await onRate(helpful) } catch { /* not important enough to show an error */ } finally { setBusy(false) }
  }
  return (
    <div className="feedback">
      <span>{ASK_MESSAGES.helpful}</span>
      <button type="button" disabled={busy} aria-label={ASK_MESSAGES.yes} title={ASK_MESSAGES.yes} onClick={() => rate(true)}>👍</button>
      <button type="button" disabled={busy} aria-label={ASK_MESSAGES.no} title={ASK_MESSAGES.no} onClick={() => rate(false)}>👎</button>
    </div>
  )
}

/** One answer, labelled with where it comes from. */
function Answer({ message, question, chatRecipe, onOpenRecipe, onAsk, busy }) {
  const { kind } = message
  if (kind === 'off_topic') return <p className="answer-text muted">{ASK_MESSAGES.offTopic}</p>
  if (kind === 'suggest') {
    return (
      <>
        <p className="answer-text">{ASK_MESSAGES.suggest}</p>
        <RecipeChips recipes={message.recipes} onOpenRecipe={onOpenRecipe} />
      </>
    )
  }
  if (kind === 'need_recipe') return <p className="answer-text muted">{ASK_MESSAGES.needRecipe}</p>
  if (kind === 'unanswered') {
    return (
      <>
        <p className="answer-text muted">{ASK_MESSAGES.unanswered}</p>
        <QuestionChips label={ASK_MESSAGES.tryThese} questions={message.related} onAsk={onAsk} disabled={busy} />
      </>
    )
  }
  // In a chat about one recipe there's no need to point back to that same recipe.
  const recipes = message.recipes.filter((ref) => !sameRecipe(ref, chatRecipe))
  // Show which stored question was answered when it was asked in other words.
  const reworded = message.matched_question && plain(message.matched_question) !== plain(question)
  return (
    <>
      {ASK_MESSAGES.source[kind] && <div className={`answer-source ${kind}`}>{ASK_MESSAGES.source[kind]}</div>}
      {reworded && <div className="answer-matched">{ASK_MESSAGES.answering(message.matched_question)}</div>}
      <p className="answer-text">{message.text}</p>
      <RecipeChips recipes={recipes} onOpenRecipe={onOpenRecipe} label={`${ASK_MESSAGES.fromRecipes}:`} />
      <QuestionChips label={ASK_MESSAGES.related} questions={message.related} onAsk={onAsk} disabled={busy} />
    </>
  )
}

/**
 * A chat: questions and answers, and a box to ask the next one. Answers are instant: they come
 * from ready-made questions and answers on the server.
 *   chat: the saved chat, or null before the first question
 *   onChat: gets the updated chat after each answer
 *   recipe: {library, id} when asking about one recipe
 *   diet: 'any' | 'veg' | 'non-veg', for general questions
 *   suggestions: questions to tap before the first one is asked
 *   onOpenRecipe: opens a recipe an answer points to (optional)
 */
export default function AskChat({ chat, onChat, recipe = null, diet = 'any', suggestions = [], placeholder,
  onOpenRecipe, autoFocus = false }) {
  const [draft, setDraft] = useState('')
  const [pending, setPending] = useState(null)   // the question being answered
  const [error, setError] = useState(null)       // {message, question}
  const listRef = useRef(null)
  const inputRef = useRef(null)
  const messages = chat?.messages ?? []

  useEffect(() => {
    const list = listRef.current
    if (list) list.scrollTop = list.scrollHeight   // newest at the bottom
  }, [messages.length, pending, error])

  useEffect(() => { if (autoFocus) inputRef.current?.focus() }, [autoFocus, chat?.id])

  // A different chat was opened: drop what failed in the last one.
  useEffect(() => { setError(null); setPending(null) }, [chat?.id])

  const send = async (text) => {
    const question = text.trim()
    if (!question || pending) return
    setPending(question)
    setError(null)
    setDraft('')
    try {
      onChat(await api.ask({ question, chatId: chat?.id ?? null, recipe: chat ? null : recipe, diet }))
    } catch (failure) {
      setError({ message: askError(failure), question })
      setDraft((current) => current || question)   // keep the question so it can be sent again
    } finally {
      setPending(null)
      inputRef.current?.focus()
    }
  }

  const onKeyDown = (event) => {
    if (event.key === 'Enter' && !event.shiftKey) {   // Shift+Enter for a new line
      event.preventDefault()
      send(draft)
    }
  }

  return (
    <div className="ask-chat">
      <div className="ask-messages" ref={listRef} aria-live="polite">
        {messages.length === 0 && !pending && (
          <QuestionChips questions={suggestions} onAsk={send} />
        )}
        {messages.map((message, index) => (
          <div key={index} className={`bubble ${message.role}`}>
            {message.role === 'user'
              ? <p>{message.text}</p>
              : (
                <>
                  <Answer
                    message={message}
                    question={messages[index - 1]?.text}
                    chatRecipe={chat?.recipe}
                    onOpenRecipe={onOpenRecipe}
                    onAsk={send}
                    busy={Boolean(pending)}
                  />
                  <Feedback message={message} onRate={async (helpful) => onChat(await api.feedback(chat.id, index, helpful))} />
                </>
              )}
          </div>
        ))}
        {pending && (
          <>
            <div className="bubble user"><p>{pending}</p></div>
            <div className="bubble assistant thinking"><p>{ASK_MESSAGES.thinking}</p></div>
          </>
        )}
        {error && (
          <div className="notice ask-error" role="alert">
            {error.message}{' '}
            <button type="button" className="link-btn" onClick={() => send(error.question)}>{ASK_MESSAGES.retry}</button>
          </div>
        )}
      </div>

      <form className="ask-form" onSubmit={(event) => { event.preventDefault(); send(draft) }}>
        <textarea
          ref={inputRef}
          rows={2}
          value={draft}
          maxLength={MAX_QUESTION}
          onChange={(event) => setDraft(event.target.value)}
          onKeyDown={onKeyDown}
          placeholder={placeholder}
          aria-label={placeholder}
          disabled={Boolean(pending)}
        />
        <button type="submit" className="btn btn-primary" disabled={Boolean(pending) || !draft.trim()}>
          {ASK_MESSAGES.send}
        </button>
      </form>
    </div>
  )
}
