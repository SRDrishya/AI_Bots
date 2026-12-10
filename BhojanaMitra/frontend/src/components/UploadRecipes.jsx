import { useEffect, useRef, useState } from 'react'
import { api } from '../api.js'
import { TEMPLATE_MESSAGES, UPLOAD_CHOICE, uploadMessage } from '../messages.js'

const POLL_MS = 2000
const BUSY = new Set(['uploading', 'reading'])
const PROBLEM = new Set(['failed', 'rejected', 'no_recipe'])

function extension(fileName) {
  const dot = fileName.lastIndexOf('.')
  return dot === -1 ? '' : fileName.slice(dot).toLowerCase()
}

/** Check a file against the backend's rules before uploading it. Returns a problem or null. */
function checkFile(file, rules) {
  if (!rules) return null   // rules not loaded yet; the backend checks anyway
  const limitMb = rules.types[extension(file.name)]
  if (limitMb === undefined) return { reason: 'unsupported_type' }
  if (file.size === 0) return { reason: 'empty' }
  if (file.size > limitMb * 1024 * 1024) return { reason: 'too_big', limit_mb: limitMb }
  return null
}

function UploadItem({ item, onRetry, onDismiss }) {
  const busy = BUSY.has(item.status)
  return (
    <div className={`upload-item ${PROBLEM.has(item.status) ? 'problem' : item.status}`}>
      <span className="upload-icon" aria-hidden="true">
        {busy ? <span className="spinner" /> : item.status === 'added' ? '✓' : '!'}
      </span>
      <div className="upload-text">
        <div className="upload-name">{item.file_name}</div>
        <div className="upload-status">{uploadMessage(item)}</div>
      </div>
      {item.status === 'failed' && item.id && (
        <button className="btn-link" onClick={() => onRetry(item)}>Try again</button>
      )}
      {!busy && <button className="dismiss" aria-label="Dismiss" onClick={() => onDismiss(item)}>×</button>}
    </div>
  )
}

/** Upload button + drop zone. Calls onRecipesAdded() whenever an upload finishes adding recipes. */
export default function UploadRecipes({ onRecipesAdded }) {
  const [rules, setRules] = useState(null)   // allowed types and size limits, from the backend
  const [items, setItems] = useState([])     // one entry per chosen file
  const [dragging, setDragging] = useState(false)
  const [chosenFiles, setChosenFiles] = useState(null)   // files waiting for "only me" / "share" answer
  const inputRef = useRef(null)

  useEffect(() => {
    api.uploadRules().then(setRules).catch(() => setRules(null))
  }, [])

  const update = (key, changes) =>
    setItems((list) => list.map((item) => (item.key === key ? { ...item, ...changes } : item)))

  // Step 1: files picked or dropped -> ask who should see them.
  const chooseFiles = (fileList) => {
    const files = [...fileList]
    if (files.length) setChosenFiles(files)
  }

  // Step 2: upload with the answer ('private' or 'shared').
  const uploadFiles = async (files, visibility) => {
    setChosenFiles(null)
    const chosen = files.map((file, index) => {
      const problem = checkFile(file, rules)
      return {
        key: `${Date.now()}-${index}-${file.name}`, file, file_name: file.name, recipes: [],
        ...(problem ? { status: 'rejected', ...problem } : { status: 'uploading' }),
      }
    })
    if (!chosen.length) return
    setItems((list) => [...chosen, ...list])

    let toSend = chosen.filter((item) => item.status === 'uploading')
    const maxFiles = rules?.max_files
    if (maxFiles && toSend.length > maxFiles) {
      toSend.forEach((item) => update(item.key, { status: 'rejected', reason: 'too_many_files', max_files: maxFiles }))
      toSend = []
    }
    if (!toSend.length) return
    try {
      const results = await api.upload(toSend.map((item) => item.file), visibility)
      results.forEach((result, index) => update(toSend[index].key, result))
    } catch (exc) {
      const problem = exc.detail?.reason ? exc.detail : { reason: exc.status === 0 ? 'network' : 'read_failed' }
      toSend.forEach((item) => update(item.key, { status: 'failed', ...problem }))
    }
  }

  // Poll uploads that are still being read until they finish.
  const reading = items.filter((item) => item.status === 'reading' && item.id)
  const readingKey = reading.map((item) => item.key).join('|')
  useEffect(() => {
    if (!readingKey) return undefined
    const timer = setInterval(async () => {
      for (const item of reading) {
        try {
          const view = await api.uploadStatus(item.id)
          if (view.status !== 'reading') {
            update(item.key, view)
            if (view.status === 'added') onRecipesAdded()
          }
        } catch {
          // keep polling; a network blip shouldn't fail the upload
        }
      }
    }, POLL_MS)
    return () => clearInterval(timer)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [readingKey])

  const retry = async (item) => {
    update(item.key, { status: 'reading', reason: null })
    try {
      update(item.key, await api.retryUpload(item.id))
    } catch (exc) {
      update(item.key, { status: 'failed', reason: exc.status === 0 ? 'network' : 'read_failed' })
    }
  }

  const dismiss = (item) => setItems((list) => list.filter((i) => i.key !== item.key))
  const accept = rules ? Object.keys(rules.types).join(',') : undefined

  return (
    <div
      className={`upload-zone ${dragging ? 'dragging' : ''}`}
      onDragOver={(event) => { event.preventDefault(); setDragging(true) }}
      onDragLeave={() => setDragging(false)}
      onDrop={(event) => { event.preventDefault(); setDragging(false); chooseFiles(event.dataTransfer.files) }}
    >
      <div className="upload-prompt">
        <div>
          <strong>Add your recipes</strong>
          <div className="upload-hint">
            Typed notes, a PDF or a photo of a handwritten recipe. You can also drag files here.
          </div>
        </div>
        <button className="btn btn-primary" onClick={() => inputRef.current?.click()}>Upload recipes</button>
        <input
          ref={inputRef}
          type="file"
          accept={accept}
          multiple
          hidden
          onChange={(event) => { chooseFiles(event.target.files); event.target.value = '' }}
        />
      </div>
      <details className="recipe-template">
        <summary>{TEMPLATE_MESSAGES.summary}</summary>
        <p>{TEMPLATE_MESSAGES.why}</p>
        <pre>{TEMPLATE_MESSAGES.example}</pre>
      </details>
      {chosenFiles && (
        <div className="visibility-choice" role="group" aria-labelledby="visibility-question">
          <div id="visibility-question" className="choice-question">
            {UPLOAD_CHOICE.question(chosenFiles.length)}
            <span className="choice-files">{chosenFiles.map((f) => f.name).join(', ')}</span>
          </div>
          <div className="choice-buttons">
            <button type="button" className="choice private" onClick={() => uploadFiles(chosenFiles, 'private')}>
              <strong>🔒 {UPLOAD_CHOICE.private}</strong>
              <span>{UPLOAD_CHOICE.privateHint}</span>
            </button>
            <button type="button" className="choice shared" onClick={() => uploadFiles(chosenFiles, 'shared')}>
              <strong>🌍 {UPLOAD_CHOICE.shared}</strong>
              <span>{UPLOAD_CHOICE.sharedHint}</span>
            </button>
          </div>
          <button type="button" className="btn-link" onClick={() => setChosenFiles(null)}>{UPLOAD_CHOICE.cancel}</button>
        </div>
      )}
      {items.length > 0 && (
        <div className="upload-list">
          {items.map((item) => (
            <UploadItem key={item.key} item={item} onRetry={retry} onDismiss={dismiss} />
          ))}
        </div>
      )}
    </div>
  )
}
