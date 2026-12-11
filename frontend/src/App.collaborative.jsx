import { useEffect, useRef, useState } from 'react'
import Editor from '@monaco-editor/react'
import * as Y from 'yjs'
import { MonacoBinding } from 'y-monaco'
import { SocketIOProvider } from 'y-socket.io'

const ROOM_PARAM = 'room'
const USER_PARAM = 'username'

function getInitialUsername() {
  return new URLSearchParams(window.location.search).get(USER_PARAM) || ''
}

function getInitialRoom() {
  return new URLSearchParams(window.location.search).get(ROOM_PARAM) || 'collaborative-room'
}

export default function App() {
  const [username, setUsername] = useState(getInitialUsername)
  const [usernameInput, setUsernameInput] = useState('')
  const [room, setRoom] = useState(getInitialRoom)
  const [activeUsers, setActiveUsers] = useState([])
  const [connectionStatus, setConnectionStatus] = useState('Connecting')
  const ydocRef = useRef(null)
  const providerRef = useRef(null)
  const bindingRef = useRef(null)

  useEffect(() => {
    if (!username) return undefined

    const ydoc = new Y.Doc()
    ydocRef.current = ydoc
    ydoc.getText('monaco')

    const provider = new SocketIOProvider('/', room, ydoc, { autoConnect: true })
    providerRef.current = provider
    provider.awareness.setLocalStateField('user', { username })

    const updateUsers = () => {
      const users = Array.from(provider.awareness.getStates().values())
        .map((state) => state.user)
        .filter(Boolean)
      setActiveUsers(users)
    }
    provider.awareness.on('change', updateUsers)
    updateUsers()

    provider.on('sync', () => setConnectionStatus('Synced'))
    provider.on('status', (event) => {
      setConnectionStatus(event.status === 'connected' ? 'Connected' : event.status)
    })

    const resetAwareness = () => {
      provider.awareness.setLocalStateField('user', null)
    }
    window.addEventListener('beforeunload', resetAwareness)

    return () => {
      window.removeEventListener('beforeunload', resetAwareness)
      provider.awareness.off('change', updateUsers)
      resetAwareness()
      bindingRef.current?.destroy()
      bindingRef.current = null
      provider.disconnect()
      provider.destroy()
      ydoc.destroy()
      providerRef.current = null
      ydocRef.current = null
    }
  }, [room, username])

  const handleUsernameSubmit = (event) => {
    event.preventDefault()
    const nextUsername = usernameInput.trim()
    if (!nextUsername) return

    const params = new URLSearchParams(window.location.search)
    params.set(USER_PARAM, nextUsername)
    params.set(ROOM_PARAM, room)
    window.history.pushState({}, '', `${window.location.pathname}?${params.toString()}`)
    setUsername(nextUsername)
  }

  const handleMount = (editor) => {
    const ydoc = ydocRef.current
    const provider = providerRef.current
    if (!ydoc || !provider) return

    bindingRef.current?.destroy()
    bindingRef.current = new MonacoBinding(
      ydoc.getText('monaco'),
      editor.getModel(),
      new Set([editor]),
      provider.awareness,
    )
  }

  const handleBeforeMount = (monaco) => {
    monaco.editor.defineTheme('collaborative-dark', {
      base: 'vs-dark',
      inherit: true,
      rules: [],
      colors: {
        'editor.background': '#0b1020',
        'editorLineNumber.foreground': '#64748b',
        'editorCursor.foreground': '#a78bfa',
      },
    })
  }

  if (!username) {
    return (
      <main className="welcome-screen">
        <form className="welcome-card" onSubmit={handleUsernameSubmit}>
          <div className="brand-mark">CE</div>
          <h1>Join collaborative editor</h1>
          <p>Enter a display name to join the active room.</p>
          <label htmlFor="username">Username</label>
          <input
            id="username"
            value={usernameInput}
            onChange={(event) => setUsernameInput(event.target.value)}
            placeholder="Ada Lovelace"
            autoFocus
          />
          <label htmlFor="room">Room</label>
          <input
            id="room"
            value={room}
            onChange={(event) => setRoom(event.target.value)}
          />
          <button type="submit">Join room</button>
        </form>
      </main>
    )
  }

  return (
    <main className="editor-shell">
      <aside className="users-pane">
        <div className="pane-header">
          <div>
            <span className="eyebrow">Room</span>
            <h2>{room}</h2>
          </div>
          <span className="status-dot" title={connectionStatus} />
        </div>
        <div className="you-row">
          <div className="avatar">{username.slice(0, 2).toUpperCase()}</div>
          <div>
            <strong>{username}</strong>
            <span>You</span>
          </div>
        </div>
        <div className="users-heading">
          <span>Active users</span>
          <b>{activeUsers.length}</b>
        </div>
        <div className="users-list">
          {activeUsers.map((user, index) => (
            <div className="user-row" key={`${user.username}-${index}`}>
              <div className="avatar">{user.username?.slice(0, 2).toUpperCase() || '??'}</div>
              <span>{user.username}</span>
            </div>
          ))}
        </div>
      </aside>
      <section className="editor-pane">
        <header className="editor-header">
          <div>
            <span className="eyebrow">main.js</span>
            <h1>Collaborative workspace</h1>
          </div>
          <span className={`connection-status ${connectionStatus === 'Synced' ? 'synced' : ''}`}>
            {connectionStatus}
          </span>
        </header>
        <div className="monaco-wrap">
          <Editor
            height="100%"
            defaultLanguage="javascript"
            theme="collaborative-dark"
            beforeMount={handleBeforeMount}
            onMount={handleMount}
            options={{
              fontSize: 14,
              minimap: { enabled: true },
              automaticLayout: true,
              padding: { top: 16 },
              scrollBeyondLastLine: false,
            }}
          />
        </div>
      </section>
    </main>
  )
}
