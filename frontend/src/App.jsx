import { Suspense, lazy, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import {
  Activity,
  ArrowRight,
  Bot,
  Check,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  Code2,
  Copy,
  Database,
  FileSpreadsheet,
  GitBranch,
  LayoutDashboard,
  Menu,
  MessageSquareText,
  Network,
  Plus,
  RefreshCw,
  Search,
  Send,
  Settings,
  Sparkles,
  Table2,
  Trash2,
  Upload,
  X,
} from 'lucide-react'
import SQLAnalysisResults from './components/SQLAnalysisResults'
import StructuredAnswer from './components/StructuredAnswer'
import './components/ChatWorkspace.css'
import {
  addConversationMessage,
  analyzeConversationSQL,
  askConversation,
  checkHealth,
  createConversation,
  deleteConversation,
  deleteDataset,
  approveConversationSQLRelationship,
  getConversation,
  getConversations,
  getDatasetPreview,
  getDatasetSchema,
  getDatasets,
  getKnowledgeGraph,
  getCurrentUser,
  loginUser,
  logoutUser,
  registerUser,
  updateConversationDatasets,
  uploadDataset,
} from './services/api'
import {
  Alert,
  Badge,
  Button,
  Card,
  EmptyState,
  LoadingState,
  MetricCard,
  PageHeading,
} from './components/ui'

const KnowledgeGraph = lazy(() => import('./components/KnowledgeGraph'))

const CHAT_STORAGE_KEY = 'graphsheet-ai-chat-sessions'
const ACCEPTED_EXTENSIONS = ['.csv', '.xls', '.xlsx']
const MAX_FILE_SIZE = 10 * 1024 * 1024

const navigation = [
  { id: 'overview', label: 'Overview', icon: LayoutDashboard },
  { id: 'datasets', label: 'Datasets', icon: Database },
  { id: 'analyst', label: 'AI Analyst', icon: Sparkles },
  { id: 'sql', label: 'SQL Studio', icon: Code2 },
  { id: 'knowledge', label: 'Knowledge Graph', icon: Network },
  { id: 'settings', label: 'Settings', icon: Settings },
]

const pageCopy = {
  overview: {
    title: 'Overview',
    description: 'A clear view of your data workspace.',
  },
  datasets: {
    title: 'Datasets',
    description: 'Upload, inspect, and manage your spreadsheets.',
  },
  analyst: {
    title: 'AI Analyst',
    description: 'Ask questions grounded in your selected datasets.',
  },
  sql: {
    title: 'SQL Studio',
    description: 'Generate and safely run SQL analysis against selected data.',
  },
  knowledge: {
    title: 'Knowledge Graph',
    description: 'Explore dataset entities and their relationships.',
  },
  settings: {
    title: 'Settings',
    description: 'Workspace status and supported configuration.',
  },
}

function formatNumber(value) {
  return new Intl.NumberFormat().format(Number(value) || 0)
}

function formatDate(value) {
  if (!value) return 'Date unavailable'
  const date = new Date(value)
  return Number.isNaN(date.getTime())
    ? 'Date unavailable'
    : date.toLocaleDateString(undefined, {
        year: 'numeric',
        month: 'short',
        day: 'numeric',
      })
}

function getDatasetLabel(dataset) {
  return [
    dataset?.original_filename || 'Uploaded spreadsheet',
    dataset?.sheet_name || dataset?.sheet,
  ].filter(Boolean).join(' · ')
}

function getLegacyChats() {
  try {
    const saved = localStorage.getItem(CHAT_STORAGE_KEY)
    const parsed = saved ? JSON.parse(saved) : []
    return Array.isArray(parsed) ? parsed : []
  } catch {
    return []
  }
}

function conversationToChat(conversation, availableDatasetIds = null) {
  const events = Array.isArray(conversation.events) ? conversation.events : []
  let selectedDatasetIds = conversation.selected_dataset_ids
    || (conversation.dataset_id ? [conversation.dataset_id] : [])
  if (availableDatasetIds) {
    selectedDatasetIds = selectedDatasetIds.filter((id) =>
      availableDatasetIds.has(id))
  }
  const messages = events.flatMap((event) => {
    const metadata = event.metadata || {}
    if (event.event_type === 'message') {
      const response = metadata.response || {}
      return [{
        id: event.event_id,
        role: event.actor,
        content: event.message || '',
        createdAt: event.created_at,
        question: metadata.question || response.question || '',
        status: metadata.status || 'success',
        sources: metadata.sources || response.sources || [],
        structuredAnswer: response.structured_answer || null,
        sql: response.sql || null,
        sqlResult: response.sql_result || null,
        sqlAnalysis: metadata.sql_analysis || response.sql_analysis || null,
        graphWarning: response.graph_warning || '',
      }]
    }

    if (
      event.event_type === 'sql_studio_analysis'
      && metadata.surface === 'sql_studio'
      && metadata.analysis
    ) {
      return [{
        id: event.event_id,
        role: 'assistant',
        intent: 'sql_analysis',
        content: metadata.analysis.clarification
          || `${metadata.analysis.analysis_title || 'SQL analysis'} completed.`,
        question: metadata.analysis.original_prompt || '',
        sqlAnalysis: metadata.analysis,
        createdAt: event.created_at,
      }]
    }
    return []
  })

  return {
    id: conversation.conversation_id,
    title: conversation.title || 'New chat',
    createdAt: conversation.created_at,
    updatedAt: conversation.updated_at,
    selectedDatasetIds,
    messages,
  }
}

function Table({ columns, rows, emptyMessage = 'No rows to display.' }) {
  if (!columns.length || !rows.length) {
    return (
      <p className="px-4 py-8 text-center text-sm text-slate-500">
        {emptyMessage}
      </p>
    )
  }

  return (
    <div className="max-w-full overflow-auto">
      <table className="w-full min-w-[560px] border-collapse text-left text-sm">
        <thead className="sticky top-0 bg-slate-50 text-xs font-semibold uppercase tracking-wide text-slate-500">
          <tr>
            {columns.map((column) => (
              <th className="border-b border-slate-200 px-4 py-3" key={column}>
                {column}
              </th>
            ))}
          </tr>
        </thead>
        <tbody className="divide-y divide-slate-100">
          {rows.map((row, rowIndex) => (
            <tr className="hover:bg-slate-50" key={row.id || rowIndex}>
              {columns.map((column) => {
                const value = row[column]
                return (
                  <td
                    className="max-w-sm px-4 py-3 align-top text-slate-700"
                    key={column}
                    title={value == null ? '' : String(value)}
                  >
                    {value == null ? '—' : typeof value === 'object' ? JSON.stringify(value) : String(value)}
                  </td>
                )
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function App() {
  const [authUser, setAuthUser] = useState(null)
  const [authLoading, setAuthLoading] = useState(true)
  const [authMode, setAuthMode] = useState('login')
  const [authError, setAuthError] = useState('')
  const [authSubmitting, setAuthSubmitting] = useState(false)
  const [authForm, setAuthForm] = useState({
    email: '',
    password: '',
    displayName: '',
  })
  const [activePage, setActivePage] = useState('overview')
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false)
  const [mobileNavOpen, setMobileNavOpen] = useState(false)
  const [apiStatus, setApiStatus] = useState('checking')
  const [health, setHealth] = useState(null)
  const [datasets, setDatasets] = useState([])
  const [datasetsLoading, setDatasetsLoading] = useState(true)
  const [datasetsError, setDatasetsError] = useState('')
  const [graph, setGraph] = useState({
    nodes: [],
    edges: [],
    nodeCount: 0,
    edgeCount: 0,
  })
  const [graphLoading, setGraphLoading] = useState(true)
  const [graphError, setGraphError] = useState('')
  const [chats, setChats] = useState([])
  const [activeChatId, setActiveChatId] = useState('')
  const [chatsLoading, setChatsLoading] = useState(true)
  const [chatsLoaded, setChatsLoaded] = useState(false)
  const [chatError, setChatError] = useState('')
  const [chatNotice, setChatNotice] = useState('')
  const [question, setQuestion] = useState('')
  const [chatLoading, setChatLoading] = useState(false)
  const [chatInputError, setChatInputError] = useState('')
  const [sqlPrompt, setSqlPrompt] = useState('')
  const [sqlLoading, setSqlLoading] = useState(false)
  const [sqlError, setSqlError] = useState('')
  const [sqlAnalysis, setSqlAnalysis] = useState(null)
  const [datasetSearch, setDatasetSearch] = useState('')
  const [selectedFile, setSelectedFile] = useState(null)
  const [uploading, setUploading] = useState(false)
  const [uploadProgress, setUploadProgress] = useState(0)
  const [uploadError, setUploadError] = useState('')
  const [uploadSuccess, setUploadSuccess] = useState('')
  const [datasetDetails, setDatasetDetails] = useState(null)
  const [deletingDatasetId, setDeletingDatasetId] = useState('')
  const [datasetActionError, setDatasetActionError] = useState('')
  const [datasetActionNotice, setDatasetActionNotice] = useState('')
  const [dragActive, setDragActive] = useState(false)
  const fileInputRef = useRef(null)
  const chatMessagesRef = useRef(null)
  const activeRequestRef = useRef(null)

  const loadDatasets = useCallback(async (showLoading = true) => {
    if (showLoading) setDatasetsLoading(true)
    setDatasetsError('')
    try {
      const result = await getDatasets()
      setDatasets(result)
      setApiStatus('connected')
      return result
    } catch (error) {
      setDatasetsError(error.message || 'Unable to load datasets.')
      setApiStatus('disconnected')
      return null
    } finally {
      setDatasetsLoading(false)
    }
  }, [])

  const loadGraphSummary = useCallback(async () => {
    setGraphError('')
    setGraphLoading(true)
    try {
      const result = await getKnowledgeGraph(5000)
      setGraph({
        nodes: result.nodes,
        edges: result.edges,
        nodeCount: Number(result.node_count ?? result.nodes.length),
        edgeCount: Number(result.edge_count ?? result.edges.length),
      })
    } catch (error) {
      setGraph({ nodes: [], edges: [], nodeCount: 0, edgeCount: 0 })
      setGraphError(error.message || 'Unable to load graph summary.')
    } finally {
      setGraphLoading(false)
    }
  }, [])

  const refreshConversation = useCallback(async (conversationId) => {
    const conversation = await getConversation(conversationId)
    const nextChat = conversationToChat(conversation)
    setChats((current) => current.map((chat) => (
      chat.id === conversationId ? nextChat : chat
    )))
    return nextChat
  }, [])

  const loadChats = useCallback(async (availableDatasets = []) => {
    setChatsLoading(true)
    setChatError('')
    try {
      let summaries = await getConversations()
      const knownIds = new Set(summaries.map((item) => item.conversation_id))
      const availableIds = new Set(availableDatasets.map((dataset) => dataset.dataset_id))

      for (const legacyChat of getLegacyChats()) {
        if (!legacyChat?.id || knownIds.has(legacyChat.id)) continue
        const created = await createConversation(
          legacyChat.title || 'New chat',
          legacyChat.id,
        )
        knownIds.add(created.conversation_id)
        const legacyDatasetId = legacyChat.datasetId
        if (legacyDatasetId && availableIds.has(legacyDatasetId)) {
          await updateConversationDatasets(created.conversation_id, [legacyDatasetId])
        }
        for (const message of legacyChat.messages || []) {
          if (!['user', 'assistant'].includes(message.role) || !message.content) continue
          await addConversationMessage(
            created.conversation_id,
            message.role,
            message.content,
            { legacy_message_id: message.id },
          )
        }
      }

      summaries = await getConversations()
      const loaded = await Promise.all(
        summaries.map((item) => getConversation(item.conversation_id)),
      )
      const nextChats = loaded.map((conversation) =>
        conversationToChat(conversation, availableIds))
      setChats(nextChats)
      setActiveChatId((current) => (
        nextChats.some((chat) => chat.id === current)
          ? current
          : nextChats[0]?.id || ''
      ))
    } catch (error) {
      setChatError(error.message || 'Unable to load saved conversations.')
    } finally {
      setChatsLoading(false)
      setChatsLoaded(true)
    }
  }, [])

  useEffect(() => {
    let active = true
    async function loadCurrentUser() {
      try {
        const result = await getCurrentUser()
        if (active) setAuthUser(result.user)
      } catch {
        if (active) setAuthUser(null)
      } finally {
        if (active) setAuthLoading(false)
      }
    }
    loadCurrentUser()
    return () => { active = false }
  }, [])

  useEffect(() => {
    let active = true
    async function initialize() {
      const [healthResult, datasetResult, graphResult] = await Promise.allSettled([
        checkHealth(),
        getDatasets(),
        getKnowledgeGraph(5000),
      ])
      if (!active) return

      if (healthResult.status === 'fulfilled') {
        setHealth(healthResult.value)
        setApiStatus(healthResult.value.status === 'healthy' ? 'connected' : 'disconnected')
      } else {
        setApiStatus('disconnected')
      }
      if (datasetResult.status === 'fulfilled') {
        setDatasets(datasetResult.value)
        setDatasetsError('')
      } else {
        setDatasetsError(datasetResult.reason?.message || 'Unable to load datasets.')
      }
      if (graphResult.status === 'fulfilled') {
        setGraph({
          nodes: graphResult.value.nodes,
          edges: graphResult.value.edges,
          nodeCount: Number(graphResult.value.node_count ?? graphResult.value.nodes.length),
          edgeCount: Number(graphResult.value.edge_count ?? graphResult.value.edges.length),
        })
      } else {
        setGraphError(graphResult.reason?.message || 'Unable to load graph summary.')
        setGraph({ nodes: [], edges: [], nodeCount: 0, edgeCount: 0 })
      }
      setGraphLoading(false)
      setDatasetsLoading(false)
      await loadChats(datasetResult.status === 'fulfilled' ? datasetResult.value : [])
    }
    initialize()
    return () => { active = false }
  }, [loadChats])

  useEffect(() => {
    if (!chatsLoaded) return
    try {
      localStorage.setItem(CHAT_STORAGE_KEY, JSON.stringify(chats))
    } catch (error) {
      console.error('Unable to cache conversation history:', error)
    }
  }, [chats, chatsLoaded])

  useEffect(() => {
    const container = chatMessagesRef.current
    if (container) container.scrollTop = container.scrollHeight
  }, [activeChatId, chats, chatLoading])

  const activeChat = chats.find((chat) => chat.id === activeChatId) || null
  const activeDatasets = useMemo(() => {
    const ids = activeChat?.selectedDatasetIds || []
    return ids.map((id) => datasets.find((dataset) => dataset.dataset_id === id)).filter(Boolean)
  }, [activeChat, datasets])
  const filteredDatasets = useMemo(() => {
    const term = datasetSearch.trim().toLowerCase()
    if (!term) return datasets
    return datasets.filter((dataset) => (
      [dataset.original_filename, dataset.sheet_name, dataset.table_name]
        .some((value) => String(value || '').toLowerCase().includes(term))
    ))
  }, [datasetSearch, datasets])
  const totalRows = datasets.reduce((total, dataset) => total + (Number(dataset.row_count) || 0), 0)
  const latestDatasets = [...datasets]
    .sort((left, right) => new Date(right.created_at || 0) - new Date(left.created_at || 0))
    .slice(0, 5)

  function navigate(page) {
    setActivePage(page)
    setMobileNavOpen(false)
  }

  async function createNewChat() {
    setChatError('')
    try {
      const conversation = await createConversation()
      const chat = conversationToChat(conversation)
      setChats((current) => [chat, ...current])
      setActiveChatId(chat.id)
      setChatInputError('')
      setActivePage('analyst')
      setMobileNavOpen(false)
    } catch (error) {
      setChatError(error.message || 'Unable to create a conversation.')
    }
  }

  async function removeChat(chat) {
    if (!chat || !window.confirm(`Delete “${chat.title || 'New chat'}” and its saved history?`)) return
    setChatError('')
    setChatNotice('')
    try {
      const result = await deleteConversation(chat.id)
      const remaining = chats.filter((item) => item.id !== chat.id)
      setChats(remaining)
      if (activeChatId === chat.id) setActiveChatId(remaining[0]?.id || '')
      if (result.cleanup_pending) {
        setChatNotice('Conversation removed; external graph cleanup is queued for retry.')
      }
    } catch (error) {
      setChatError(error.message || 'Unable to delete this conversation.')
    }
  }

  async function setDatasetSelected(datasetId, selected) {
    if (!activeChat) {
      setChatInputError('Start a conversation before selecting datasets.')
      return
    }
    const currentIds = activeChat.selectedDatasetIds || []
    const availableIds = new Set(datasets.map((dataset) => dataset.dataset_id))
    const validCurrentIds = currentIds.filter((id) => availableIds.has(id))
    const nextIds = selected
      ? [...new Set([...validCurrentIds, datasetId])]
      : validCurrentIds.filter((id) => id !== datasetId)
    if (nextIds.length > 5) {
      setChatInputError('A conversation can use up to five datasets.')
      return
    }
    try {
      await updateConversationDatasets(activeChat.id, nextIds)
      setChats((current) => current.map((chat) => (
        chat.id === activeChat.id
          ? { ...chat, selectedDatasetIds: nextIds }
          : chat
      )))
      setChatInputError('')
    } catch (error) {
      setChatInputError(error.message || 'Unable to update selected datasets.')
    }
  }

  function updateChat(chatId, updater) {
    setChats((current) => current.map((chat) => (
      chat.id === chatId ? updater(chat) : chat
    )))
  }

  function appendLocalMessage(chatId, message) {
    updateChat(chatId, (chat) => ({
      ...chat,
      messages: [...(chat.messages || []), message],
      title: chat.title === 'New chat' && message.role === 'user'
        ? message.content.slice(0, 48)
        : chat.title,
      updatedAt: new Date().toISOString(),
    }))
  }

  async function sendQuestion(text = question) {
    const query = text.trim()
    if (!query || chatLoading) return
    if (!activeChat) {
      setChatInputError('Create a conversation before asking a question.')
      return
    }
    if (!activeDatasets.length) {
      setChatInputError('Select at least one dataset before asking a question.')
      return
    }
    const conversationId = activeChat.id
    const requestId = crypto.randomUUID()
    const controller = new AbortController()
    activeRequestRef.current = controller
    setQuestion('')
    setChatInputError('')
    setChatLoading(true)
    appendLocalMessage(conversationId, {
      id: requestId,
      role: 'user',
      content: query,
      createdAt: new Date().toISOString(),
      pending: true,
    })
    try {
      const response = await askConversation(
        conversationId,
        query,
        5,
        requestId,
        controller.signal,
      )
      const latest = await getConversation(conversationId)
      const nextChat = conversationToChat(latest)
      setChats((current) => current.map((chat) => (
        chat.id === conversationId ? nextChat : chat
      )))
      if (!response?.answer) {
        setChatInputError('The AI service returned no answer for this question.')
      }
    } catch (error) {
      if (controller.signal.aborted) return
      appendLocalMessage(conversationId, {
        id: crypto.randomUUID(),
        role: 'assistant',
        content: `Request failed: ${error.message || 'Unable to answer this question.'}`,
        question: query,
        status: 'failed',
        createdAt: new Date().toISOString(),
      })
      setChatInputError(error.message || 'Unable to answer this question.')
    } finally {
      if (activeRequestRef.current === controller) {
        activeRequestRef.current = null
        setChatLoading(false)
      }
    }
  }

  function stopCurrentRequest() {
    activeRequestRef.current?.abort()
    activeRequestRef.current = null
    setChatLoading(false)
  }

  async function approveAndRetrySQLRelationship(relationship, prompt) {
    if (!activeChat?.id) return
    try {
      await approveConversationSQLRelationship(
        activeChat.id,
        relationship.relationship_id,
      )
      await runSQLAnalysis(prompt)
    } catch (error) {
      setSqlError(error.message || 'Could not approve this dataset relationship.')
    }
  }

  async function runSQLAnalysis(mode = 'analysis') {
    const prompt = sqlPrompt.trim()
    if (!prompt || sqlLoading) return
    if (!activeChat) {
      setSqlError('Create a conversation before running SQL analysis.')
      return
    }
    if (!activeDatasets.length) {
      setSqlError('Select at least one dataset before running SQL analysis.')
      return
    }
    const controller = new AbortController()
    activeRequestRef.current = controller
    setSqlLoading(true)
    setSqlError('')
    setSqlAnalysis(null)
    try {
      const response = await analyzeConversationSQL(
        activeChat.id,
        prompt,
        crypto.randomUUID(),
        mode,
        controller.signal,
      )
      setSqlAnalysis(response.analysis)
      await refreshConversation(activeChat.id)
    } catch (error) {
      if (!controller.signal.aborted) {
        setSqlError(error.message || 'SQL analysis failed.')
      }
    } finally {
      if (activeRequestRef.current === controller) {
        activeRequestRef.current = null
        setSqlLoading(false)
      }
    }
  }

  function acceptFile(file) {
    setUploadError('')
    setUploadSuccess('')
    setUploadProgress(0)
    if (!file) return
    const extension = file.name.slice(file.name.lastIndexOf('.')).toLowerCase()
    if (!ACCEPTED_EXTENSIONS.includes(extension)) {
      setUploadError('Choose a CSV, XLS, or XLSX spreadsheet.')
      return
    }
    if (file.size > MAX_FILE_SIZE) {
      setUploadError('The file exceeds the 10 MB upload limit.')
      return
    }
    if (file.size === 0) {
      setUploadError('The selected file is empty.')
      return
    }
    setSelectedFile(file)
  }

  async function handleUpload(event) {
    event?.preventDefault()
    if (!selectedFile || uploading) return
    setUploading(true)
    setUploadError('')
    setUploadSuccess('')
    try {
      const result = await uploadDataset(selectedFile, setUploadProgress)
      setUploadSuccess(result.message || 'Spreadsheet uploaded successfully.')
      setSelectedFile(null)
      if (fileInputRef.current) fileInputRef.current.value = ''
      await Promise.all([loadDatasets(false), loadGraphSummary()])
    } catch (error) {
      setUploadError(error.message || 'Upload failed. Please try again.')
    } finally {
      setUploading(false)
    }
  }

  async function openDatasetDetails(dataset) {
    setDatasetDetails({ dataset, loading: true, error: '', preview: null, schema: null, tab: 'preview' })
    const [preview, schema] = await Promise.allSettled([
      getDatasetPreview(dataset.dataset_id, 25),
      getDatasetSchema(dataset.dataset_id),
    ])
    const errors = [preview, schema]
      .filter((result) => result.status === 'rejected')
      .map((result) => result.reason?.message || 'Unable to load dataset details.')
    setDatasetDetails((current) => current?.dataset.dataset_id === dataset.dataset_id
      ? {
          ...current,
          loading: false,
          error: errors.join(' '),
          preview: preview.status === 'fulfilled' ? preview.value : null,
          schema: schema.status === 'fulfilled' ? schema.value.schema : null,
        }
      : current)
  }

  async function deleteDatasetRecord(dataset) {
    if (!window.confirm(`Delete “${getDatasetLabel(dataset)}” and its associated graph data? This cannot be undone.`)) return
    setDeletingDatasetId(dataset.dataset_id)
    setDatasetActionError('')
    setDatasetActionNotice('')
    try {
      const result = await deleteDataset(dataset.dataset_id)
      setDatasetDetails(null)
      const latestDatasets = await loadDatasets(false)
      await Promise.all([
        loadGraphSummary(),
        loadChats((latestDatasets || []).filter((item) => item.dataset_id !== dataset.dataset_id)),
      ])
      if (result.cleanup_pending) {
        setDatasetActionNotice('Dataset removed; external graph cleanup is queued for retry.')
      }
    } catch (error) {
      setDatasetActionError(error.message || 'Could not delete the dataset.')
    } finally {
      setDeletingDatasetId('')
    }
  }

  async function askAboutGraphDataset(datasetId) {
    try {
      let chat = chats.find((item) => item.selectedDatasetIds?.includes(datasetId))
      if (!chat) {
        const conversation = await createConversation()
        await updateConversationDatasets(conversation.conversation_id, [datasetId])
        chat = {
          ...conversationToChat(conversation),
          selectedDatasetIds: [datasetId],
        }
        setChats((current) => [chat, ...current])
      }
      setActiveChatId(chat.id)
      setActivePage('analyst')
    } catch (error) {
      setChatError(error.message || 'Unable to open a conversation for this dataset.')
    }
  }

  const inputClass = 'w-full rounded-lg border border-slate-300 bg-white px-3.5 py-2.5 text-sm text-slate-900 placeholder:text-slate-400 focus:border-violet-500 focus:outline-none focus:ring-2 focus:ring-violet-100 disabled:bg-slate-50'
  const activePageCopy = pageCopy[activePage] || pageCopy.overview
  async function submitAuth(event) {
    event.preventDefault()
    setAuthSubmitting(true)
    setAuthError('')
    try {
      const result = authMode === 'register'
        ? await registerUser(
            authForm.email,
            authForm.password,
            authForm.displayName,
          )
        : await loginUser(authForm.email, authForm.password)
      setAuthUser(result.user)
      setAuthForm({ email: '', password: '', displayName: '' })
    } catch (error) {
      setAuthError(error.message || 'Authentication failed.')
    } finally {
      setAuthSubmitting(false)
    }
  }

  async function handleLogout() {
    try {
      await logoutUser()
    } finally {
      setAuthUser(null)
      setChats([])
      setActiveChatId('')
    }
  }

  const selectedConversationIds = new Set(activeChat?.selectedDatasetIds || [])

  if (authLoading) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-slate-950">
        <LoadingState label="Checking session…" />
      </div>
    )
  }

  if (!authUser) {
    return (
      <main className="flex min-h-screen items-center justify-center bg-slate-950 px-4">
        <Card className="w-full max-w-md p-7">
          <div className="mb-6">
            <Badge tone="violet">GraphSheet AI</Badge>
            <h1 className="mt-3 text-2xl font-semibold text-slate-900">
              {authMode === 'register' ? 'Create account' : 'Sign in'}
            </h1>
            <p className="mt-2 text-sm text-slate-500">
              Access your private datasets, chats, SQL history, and graphs.
            </p>
          </div>
          <form className="space-y-4" onSubmit={submitAuth}>
            {authMode === 'register' && (
              <label className="block text-sm font-medium text-slate-700">
                Display name
                <input
                  className={`${inputClass} mt-1`}
                  value={authForm.displayName}
                  onChange={(event) => setAuthForm((current) => ({
                    ...current,
                    displayName: event.target.value,
                  }))}
                  autoComplete="name"
                  required
                />
              </label>
            )}
            <label className="block text-sm font-medium text-slate-700">
              Email
              <input
                type="email"
                className={`${inputClass} mt-1`}
                value={authForm.email}
                onChange={(event) => setAuthForm((current) => ({
                  ...current,
                  email: event.target.value,
                }))}
                autoComplete="email"
                required
              />
            </label>
            <label className="block text-sm font-medium text-slate-700">
              Password
              <input
                type="password"
                className={`${inputClass} mt-1`}
                value={authForm.password}
                onChange={(event) => setAuthForm((current) => ({
                  ...current,
                  password: event.target.value,
                }))}
                autoComplete={authMode === 'register' ? 'new-password' : 'current-password'}
                minLength={authMode === 'register' ? 10 : 1}
                required
              />
            </label>
            {authError && <Alert title="Authentication failed">{authError}</Alert>}
            <Button
              type="submit"
              variant="primary"
              className="w-full"
              disabled={authSubmitting}
            >
              {authSubmitting
                ? 'Please wait…'
                : authMode === 'register'
                  ? 'Create account'
                  : 'Sign in'}
            </Button>
          </form>
          <button
            type="button"
            className="mt-5 w-full text-center text-sm text-violet-700"
            onClick={() => {
              setAuthMode((current) => current === 'login' ? 'register' : 'login')
              setAuthError('')
            }}
          >
            {authMode === 'register'
              ? 'Already have an account? Sign in'
              : 'New here? Create an account'}
          </button>
        </Card>
      </main>
    )
  }

  return (
    <div className="min-h-screen bg-slate-50 text-slate-900 md:flex">
      {mobileNavOpen && (
        <button
          className="fixed inset-0 z-30 bg-slate-950/40 md:hidden"
          aria-label="Close navigation"
          onClick={() => setMobileNavOpen(false)}
        />
      )}
      <aside className={`fixed inset-y-0 left-0 z-40 flex w-64 flex-col bg-[#101a2d] text-slate-200 transition-[width,transform] md:sticky md:top-0 md:h-screen md:translate-x-0 ${mobileNavOpen ? 'translate-x-0' : '-translate-x-full'} ${sidebarCollapsed ? 'md:w-[76px]' : 'md:w-64'}`}>
        <div className={`flex h-16 items-center border-b border-white/10 ${sidebarCollapsed ? 'md:justify-center md:px-2' : 'justify-between px-5'}`}>
          <button
            type="button"
            className="flex min-w-0 items-center gap-3 rounded-md text-left focus-visible:outline-2 focus-visible:outline-violet-300"
            onClick={() => navigate('overview')}
            aria-label="GraphSheet AI overview"
          >
            <span className="grid size-9 shrink-0 place-items-center rounded-lg bg-violet-600 text-lg font-bold text-white">G</span>
            <span className={`${sidebarCollapsed ? 'md:hidden' : ''}`}>
              <span className="block text-sm font-semibold text-white">GraphSheet AI</span>
              <span className="block text-[10px] font-medium uppercase tracking-[0.13em] text-slate-400">Data workspace</span>
            </span>
          </button>
          <button
            type="button"
            className={`hidden rounded-md p-1.5 text-slate-400 hover:bg-white/10 hover:text-white md:block ${sidebarCollapsed ? 'md:hidden' : ''}`}
            onClick={() => setSidebarCollapsed(true)}
            aria-label="Collapse sidebar"
          >
            <ChevronLeft className="size-4" />
          </button>
        </div>

        {sidebarCollapsed && (
          <button
            type="button"
            className="hidden self-center rounded-md p-2 text-slate-400 hover:bg-white/10 hover:text-white md:block"
            onClick={() => setSidebarCollapsed(false)}
            aria-label="Expand sidebar"
          >
            <ChevronRight className="size-4" />
          </button>
        )}

        <div className={`mx-3 mt-4 flex items-center gap-3 rounded-lg border border-white/10 bg-white/[0.04] px-3 py-2.5 ${sidebarCollapsed ? 'md:justify-center md:px-1' : ''}`}>
          <span className="grid size-8 shrink-0 place-items-center rounded-md bg-slate-700 text-xs font-semibold text-white">WS</span>
          <span className={`min-w-0 flex-1 ${sidebarCollapsed ? 'md:hidden' : ''}`}>
            <span className="block truncate text-xs font-medium text-slate-100">Workspace</span>
            <span className="block truncate text-[11px] text-slate-400">Local data</span>
          </span>
          <ChevronDown className={`size-4 shrink-0 text-slate-500 ${sidebarCollapsed ? 'md:hidden' : ''}`} aria-hidden="true" />
        </div>

        <nav className="mt-6 flex-1 space-y-1 px-3" aria-label="Main navigation">
          <p className={`mb-2 px-3 text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-500 ${sidebarCollapsed ? 'md:hidden' : ''}`}>Workspace</p>
          {navigation.map(({ id, label, icon: Icon }) => (
            <button
              type="button"
              key={id}
              onClick={() => navigate(id)}
              className={`flex w-full items-center gap-3 rounded-lg px-3 py-2.5 text-left text-sm font-medium transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-violet-300 ${activePage === id ? 'bg-violet-600 text-white' : 'text-slate-300 hover:bg-white/[0.07] hover:text-white'} ${sidebarCollapsed ? 'md:justify-center md:px-0' : ''}`}
              aria-current={activePage === id ? 'page' : undefined}
              title={sidebarCollapsed ? label : undefined}
            >
              <Icon className="size-[18px] shrink-0" aria-hidden="true" />
              <span className={sidebarCollapsed ? 'md:hidden' : ''}>{label}</span>
            </button>
          ))}
        </nav>

        <div className={`border-t border-white/10 p-3 ${sidebarCollapsed ? 'md:px-2' : ''}`}>
          <div className={`mb-2 flex items-center justify-between px-2 ${sidebarCollapsed ? 'md:hidden' : ''}`}>
            <span className="text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-500">Recent chats</span>
            <button
              type="button"
              onClick={createNewChat}
              className="rounded p-1 text-slate-400 hover:bg-white/10 hover:text-white focus-visible:outline-2 focus-visible:outline-violet-300"
              aria-label="Start a new chat"
              title="Start a new chat"
            >
              <Plus className="size-4" />
            </button>
          </div>
          {!sidebarCollapsed && (
            <div className="max-h-36 space-y-1 overflow-y-auto">
              {chatsLoading ? (
                <p className="px-2 py-2 text-xs text-slate-500">Loading chats…</p>
              ) : chats.slice(0, 5).map((chat) => (
                <div key={chat.id} className={`group flex items-center gap-1 rounded-md ${activeChatId === chat.id ? 'bg-white/10' : 'hover:bg-white/[0.06]'}`}>
                  <button
                    type="button"
                    className="min-w-0 flex-1 truncate px-2 py-2 text-left text-xs text-slate-300 hover:text-white focus-visible:outline-2 focus-visible:outline-violet-300"
                    onClick={() => {
                      setActiveChatId(chat.id)
                      navigate('analyst')
                    }}
                    title={chat.title}
                  >
                    {chat.title || 'New chat'}
                  </button>
                  <button
                    type="button"
                    className="mr-1 rounded p-1 text-slate-500 opacity-0 hover:bg-rose-500/20 hover:text-rose-300 focus-visible:opacity-100 focus-visible:outline-2 focus-visible:outline-violet-300 group-hover:opacity-100"
                    onClick={() => removeChat(chat)}
                    aria-label={`Delete ${chat.title || 'New chat'}`}
                    title="Delete chat"
                  >
                    <Trash2 className="size-3.5" />
                  </button>
                </div>
              ))}
              {!chatsLoading && chats.length === 0 && (
                <p className="px-2 py-2 text-xs text-slate-500">No saved chats yet.</p>
              )}
            </div>
          )}
          <div className={`mt-3 flex items-center gap-2 rounded-md px-2 py-2 text-xs ${sidebarCollapsed ? 'md:justify-center md:px-0' : ''}`}>
            <span className={`size-2 rounded-full ${apiStatus === 'connected' ? 'bg-emerald-400' : apiStatus === 'checking' ? 'bg-amber-400' : 'bg-rose-400'}`} />
            <span className={`text-slate-400 ${sidebarCollapsed ? 'md:hidden' : ''}`}>
              {apiStatus === 'connected' ? 'API connected' : apiStatus === 'checking' ? 'Checking connection' : 'API unavailable'}
            </span>
          </div>
        </div>
      </aside>

      <main className="min-w-0 flex-1">
        <header className="sticky top-0 z-20 flex h-16 items-center justify-between gap-4 border-b border-slate-200 bg-white/95 px-4 backdrop-blur md:px-8">
          <div className="flex min-w-0 items-center gap-3">
            <button
              type="button"
              className="rounded-lg p-2 text-slate-600 hover:bg-slate-100 md:hidden"
              aria-label="Open navigation"
              onClick={() => setMobileNavOpen(true)}
            >
              <Menu className="size-5" />
            </button>
            <div className="min-w-0">
              <p className="truncate text-sm font-semibold text-slate-900">{activePageCopy.title}</p>
              <p className="hidden truncate text-xs text-slate-500 sm:block">Workspace <span className="px-1 text-slate-300">/</span> {activePageCopy.description}</p>
            </div>
          </div>
          <div className="flex shrink-0 items-center gap-2">
            <Badge tone={apiStatus === 'connected' ? 'success' : apiStatus === 'checking' ? 'warning' : 'error'} className="hidden sm:inline-flex">
              <span className={`mr-1.5 size-1.5 rounded-full ${apiStatus === 'connected' ? 'bg-emerald-600' : apiStatus === 'checking' ? 'bg-amber-600' : 'bg-rose-600'}`} />
              {apiStatus === 'connected' ? 'Connected' : apiStatus === 'checking' ? 'Connecting' : 'Offline'}
            </Badge>
            {activePage === 'datasets' && (
              <Button variant="primary" size="sm" onClick={() => fileInputRef.current?.click()}>
                <Upload className="size-4" /> Upload
              </Button>
            )}
          </div>
        </header>

        <div className={`mx-auto w-full max-w-[1440px] px-4 py-6 sm:px-6 lg:px-8 ${activePage === 'analyst' ? 'h-[calc(100vh-4rem)] min-h-[34rem] overflow-hidden' : ''}`}>
          {activePage === 'overview' && (
            <div className="space-y-7">
              <div className="flex flex-wrap items-end justify-between gap-4">
                <PageHeading
                  eyebrow="Your data workspace"
                  title="Welcome to GraphSheet AI"
                  description="Bring spreadsheets together, ask better questions, and uncover the relationships in your data."
                />
                <Button variant="primary" onClick={() => navigate('datasets')}>
                  <Upload className="size-4" /> Upload dataset
                </Button>
              </div>

              {datasetsError && (
                <Alert title="Live dataset data is unavailable">
                  <div className="flex flex-wrap items-center justify-between gap-3">
                    <span>{datasetsError}</span>
                    <Button size="sm" onClick={() => loadDatasets(true)}>Retry</Button>
                  </div>
                </Alert>
              )}

              <section className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4" aria-label="Workspace metrics">
                <MetricCard icon={Database} label="Datasets" value={datasetsError ? '—' : formatNumber(datasets.length)} loading={datasetsLoading} note="Stored in this workspace" tone="blue" />
                <MetricCard icon={Table2} label="Records" value={datasetsError ? '—' : formatNumber(totalRows)} loading={datasetsLoading} note="Across all stored datasets" tone="green" />
                <MetricCard icon={Network} label="Graph nodes" value={graphError ? '—' : formatNumber(graph.nodeCount)} loading={graphLoading} note={graphError ? 'Graph service unavailable' : 'From the live knowledge graph'} tone="violet" />
                <MetricCard icon={GitBranch} label="Relationships" value={graphError ? '—' : formatNumber(graph.edgeCount)} loading={graphLoading} note={graphError ? 'Graph service unavailable' : 'From the live knowledge graph'} tone="amber" />
              </section>

              <section>
                <div className="mb-3">
                  <h2 className="text-base font-semibold text-slate-900">Quick actions</h2>
                  <p className="mt-1 text-sm text-slate-500">Go directly to a working data tool.</p>
                </div>
                <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
                  {[
                    { title: 'Explore datasets', description: 'Inspect files, schemas, and sample rows.', icon: Database, page: 'datasets' },
                    { title: 'Ask your data', description: 'Get answers based on selected datasets.', icon: Sparkles, page: 'analyst' },
                    { title: 'Generate SQL', description: 'Build and run safe data analysis queries.', icon: Code2, page: 'sql' },
                    { title: 'Explore relationships', description: 'Inspect the live knowledge graph.', icon: Network, page: 'knowledge' },
                  ].map(({ title, description, icon: Icon, page }) => (
                    <button
                      type="button"
                      key={page}
                      onClick={() => navigate(page)}
                      className="group flex min-h-28 items-start gap-3 rounded-xl border border-slate-200 bg-white p-4 text-left shadow-sm transition hover:border-violet-300 hover:shadow focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-violet-600"
                    >
                      <span className="grid size-9 shrink-0 place-items-center rounded-lg bg-violet-50 text-violet-700">
                        <Icon className="size-[18px]" />
                      </span>
                      <span className="min-w-0">
                        <span className="flex items-center justify-between gap-2 text-sm font-semibold text-slate-900">{title}<ArrowRight className="size-4 shrink-0 text-slate-400 transition group-hover:translate-x-0.5 group-hover:text-violet-700" /></span>
                        <span className="mt-1 block text-xs leading-5 text-slate-500">{description}</span>
                      </span>
                    </button>
                  ))}
                </div>
              </section>

              <div className="grid gap-5 lg:grid-cols-[1.25fr_0.75fr]">
                <Card>
                  <div className="flex items-center justify-between gap-4 px-5 py-4">
                    <div>
                      <h2 className="text-sm font-semibold text-slate-900">Signed-in account</h2>
                      <p className="mt-1 text-xs text-slate-500">
                        {authUser.display_name} · {authUser.email}
                      </p>
                    </div>
                    <Button size="sm" onClick={handleLogout}>Sign out</Button>
                  </div>
                </Card>
                <Card>
                  <div className="flex items-center justify-between border-b border-slate-100 px-5 py-4">
                    <div>
                      <h2 className="text-sm font-semibold text-slate-900">Recent datasets</h2>
                      <p className="mt-1 text-xs text-slate-500">Latest spreadsheets stored in your workspace.</p>
                    </div>
                    <Button size="sm" onClick={() => navigate('datasets')}>View all <ArrowRight className="size-3.5" /></Button>
                  </div>
                  {datasetsLoading ? <LoadingState label="Loading recent datasets…" /> : latestDatasets.length ? (
                    <ul className="divide-y divide-slate-100">
                      {latestDatasets.map((dataset) => (
                        <li key={dataset.dataset_id} className="flex items-center gap-3 px-5 py-3.5">
                          <span className="grid size-9 shrink-0 place-items-center rounded-lg bg-slate-100 text-slate-600">
                            <FileSpreadsheet className="size-[18px]" />
                          </span>
                          <span className="min-w-0 flex-1">
                            <span className="block truncate text-sm font-medium text-slate-800">{getDatasetLabel(dataset)}</span>
                            <span className="mt-1 block text-xs text-slate-500">{formatNumber(dataset.row_count)} rows <span className="px-1">·</span> {formatDate(dataset.created_at)}</span>
                          </span>
                          <Button size="sm" variant="subtle" onClick={() => openDatasetDetails(dataset)}>Inspect</Button>
                        </li>
                      ))}
                    </ul>
                  ) : (
                    <EmptyState
                      icon={FileSpreadsheet}
                      title="No datasets yet"
                      description="Upload a CSV or Excel spreadsheet to start exploring your data."
                      action={<Button variant="primary" onClick={() => navigate('datasets')}><Upload className="size-4" /> Upload a dataset</Button>}
                    />
                  )}
                </Card>

                <Card className="p-5">
                  <div className="mb-4 flex items-center gap-2">
                    <span className="grid size-8 place-items-center rounded-lg bg-violet-50 text-violet-700"><Activity className="size-4" /></span>
                    <div>
                      <h2 className="text-sm font-semibold text-slate-900">Getting started</h2>
                      <p className="text-xs text-slate-500">A simple path from spreadsheet to insight.</p>
                    </div>
                  </div>
                  <ol className="space-y-4">
                    {[
                      ['Upload a spreadsheet', 'Add a CSV, XLS, or XLSX file.'],
                      ['Inspect its schema', 'Review columns, data types, and sample rows.'],
                      ['Ask a question', 'Choose the sheet in AI Analyst and ask in plain language.'],
                      ['Generate SQL', 'Request a safe SQL analysis and review its results.'],
                      ['Explore relationships', 'Browse dataset and column links in the knowledge graph.'],
                    ].map(([title, detail], index) => (
                      <li className="flex gap-3" key={title}>
                        <span className="grid size-6 shrink-0 place-items-center rounded-full bg-slate-100 text-xs font-semibold text-slate-600">{index + 1}</span>
                        <span><span className="block text-sm font-medium text-slate-800">{title}</span><span className="mt-0.5 block text-xs leading-5 text-slate-500">{detail}</span></span>
                      </li>
                    ))}
                  </ol>
                </Card>
              </div>
            </div>
          )}

          {activePage === 'datasets' && (
            <div className="space-y-6">
              <PageHeading
                eyebrow="Data management"
                title="Datasets"
                description="Upload CSV or Excel files, inspect their schemas and previews, and manage stored data."
              />
              <Card
                className={`border-dashed p-5 transition ${dragActive ? 'border-violet-400 bg-violet-50/60' : ''}`}
                onDragOver={(event) => { event.preventDefault(); setDragActive(true) }}
                onDragLeave={(event) => { if (!event.currentTarget.contains(event.relatedTarget)) setDragActive(false) }}
                onDrop={(event) => {
                  event.preventDefault()
                  setDragActive(false)
                  acceptFile(event.dataTransfer.files?.[0])
                }}
              >
                <form onSubmit={handleUpload} className="flex flex-col items-center text-center">
                  <span className="mb-3 grid size-11 place-items-center rounded-xl bg-violet-50 text-violet-700"><Upload className="size-5" /></span>
                  <h2 className="text-sm font-semibold text-slate-900">Upload a spreadsheet</h2>
                  <p className="mt-1 text-sm text-slate-500">Drag and drop a file here, or browse your computer. Up to 10 MB.</p>
                  <p className="mt-1 text-xs text-slate-400">CSV, XLS, XLSX</p>
                  <input
                    ref={fileInputRef}
                    className="sr-only"
                    type="file"
                    accept=".csv,.xls,.xlsx"
                    onChange={(event) => acceptFile(event.target.files?.[0])}
                    disabled={uploading}
                    aria-label="Choose a CSV or Excel spreadsheet"
                  />
                  <div className="mt-4 flex flex-wrap items-center justify-center gap-2">
                    <Button type="button" onClick={() => fileInputRef.current?.click()} disabled={uploading}>
                      {selectedFile ? selectedFile.name : 'Choose file'}
                    </Button>
                    <Button type="submit" variant="primary" disabled={!selectedFile || uploading}>
                      <Upload className="size-4" /> {uploading ? 'Uploading…' : 'Upload dataset'}
                    </Button>
                  </div>
                  {selectedFile && <p className="mt-2 text-xs text-slate-500">{(selectedFile.size / 1024).toFixed(1)} KB selected</p>}
                  {uploading && (
                    <div className="mt-4 w-full max-w-md">
                      <div className="mb-1 flex justify-between text-xs text-slate-500"><span>Uploading and processing</span><span>{uploadProgress}%</span></div>
                      <progress className="h-2 w-full accent-violet-700" value={uploadProgress} max="100" aria-label="Upload progress" />
                    </div>
                  )}
                </form>
                {uploadError && <Alert className="mt-4" title="Upload failed">{uploadError}</Alert>}
                {uploadSuccess && <Alert className="mt-4" tone="success" title="Upload complete">{uploadSuccess}</Alert>}
              </Card>

              {datasetsError && <Alert title="Could not load stored datasets">{datasetsError} <Button size="sm" className="ml-3" onClick={() => loadDatasets(true)}>Retry</Button></Alert>}
              {datasetActionError && <Alert title="Dataset action failed">{datasetActionError}</Alert>}
              {datasetActionNotice && <Alert tone="info" title="Cleanup pending">{datasetActionNotice}</Alert>}
              <Card>
                <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 px-5 py-4">
                  <div>
                    <h2 className="text-sm font-semibold text-slate-900">Stored datasets</h2>
                    <p className="mt-1 text-xs text-slate-500">{datasetsLoading ? 'Loading…' : `${formatNumber(datasets.length)} dataset${datasets.length === 1 ? '' : 's'}`}</p>
                  </div>
                  <div className="flex items-center gap-2">
                    <label className="relative block w-52 max-w-full">
                      <Search className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-slate-400" />
                      <input className={`${inputClass} py-2 pl-9`} type="search" value={datasetSearch} onChange={(event) => setDatasetSearch(event.target.value)} placeholder="Search datasets" aria-label="Search datasets" />
                    </label>
                    <Button size="sm" onClick={() => loadDatasets(false)} disabled={datasetsLoading} aria-label="Refresh datasets">
                      <RefreshCw className={`size-4 ${datasetsLoading ? 'animate-spin' : ''}`} />
                    </Button>
                  </div>
                </div>
                {datasetsLoading ? <LoadingState label="Loading datasets…" /> : filteredDatasets.length ? (
                  <div className="max-w-full overflow-auto">
                    <table className="w-full min-w-[760px] border-collapse text-left text-sm">
                      <thead className="bg-slate-50 text-xs font-semibold uppercase tracking-wide text-slate-500">
                        <tr>
                          <th className="px-5 py-3">Dataset</th>
                          <th className="px-4 py-3">Records</th>
                          <th className="px-4 py-3">Columns</th>
                          <th className="px-4 py-3">Uploaded</th>
                          <th className="px-4 py-3">Status</th>
                          <th className="px-4 py-3 text-right">Actions</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100">
                        {filteredDatasets.map((dataset) => {
                          const graphStatus = dataset.graph_build_status
                          return (
                            <tr className="hover:bg-slate-50/70" key={dataset.dataset_id}>
                              <td className="max-w-[280px] px-5 py-3.5">
                                <span className="block truncate font-medium text-slate-800">{getDatasetLabel(dataset)}</span>
                                <code className="mt-1 block truncate text-xs text-slate-400">{dataset.table_name || 'Table name unavailable'}</code>
                              </td>
                              <td className="px-4 py-3.5 text-slate-600">{formatNumber(dataset.row_count)}</td>
                              <td className="px-4 py-3.5 text-slate-600">{formatNumber(dataset.column_count)}</td>
                              <td className="px-4 py-3.5 text-slate-600">{formatDate(dataset.created_at)}</td>
                              <td className="px-4 py-3.5">
                                <Badge tone={graphStatus === 'failed' ? 'warning' : 'success'}>
                                  {graphStatus === 'failed' ? 'Graph needs attention' : 'Available'}
                                </Badge>
                              </td>
                              <td className="px-4 py-3.5">
                                <div className="flex justify-end gap-1">
                                  <Button size="sm" variant="subtle" onClick={() => openDatasetDetails(dataset)}>Preview & schema</Button>
                                  <Button size="sm" variant="danger" onClick={() => deleteDatasetRecord(dataset)} disabled={Boolean(deletingDatasetId)} aria-label={`Delete ${getDatasetLabel(dataset)}`}>
                                    {deletingDatasetId === dataset.dataset_id ? 'Deleting…' : <Trash2 className="size-4" />}
                                  </Button>
                                </div>
                              </td>
                            </tr>
                          )
                        })}
                      </tbody>
                    </table>
                  </div>
                ) : (
                  <EmptyState
                    icon={FileSpreadsheet}
                    title={datasets.length ? 'No matching datasets' : 'No datasets yet'}
                    description={datasets.length ? 'Try another search term.' : 'Upload a CSV or Excel spreadsheet to see it listed here.'}
                  />
                )}
              </Card>
            </div>
          )}

          {activePage === 'analyst' && (
            <div className="flex h-full min-h-0 flex-col gap-4 lg:flex-row">
              <section className="flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm">
                <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 px-5 py-4">
                  <div className="flex min-w-0 items-center gap-3">
                    <span className="grid size-9 shrink-0 place-items-center rounded-lg bg-violet-50 text-violet-700"><Sparkles className="size-[18px]" /></span>
                    <div className="min-w-0">
                      <h1 className="truncate text-sm font-semibold text-slate-900">AI Analyst</h1>
                      <p className="truncate text-xs text-slate-500">{activeChat?.title || 'Select a conversation to begin'}</p>
                    </div>
                  </div>
                  <Button size="sm" onClick={createNewChat}><Plus className="size-4" /> New chat</Button>
                </div>

                {chatError && <Alert className="mx-4 mt-3" title="Conversation history issue">{chatError}</Alert>}
                {chatNotice && <Alert className="mx-4 mt-3" tone="info" title="Cleanup pending">{chatNotice}</Alert>}
                <div ref={chatMessagesRef} className="min-h-0 flex-1 space-y-5 overflow-y-auto px-4 py-5 sm:px-6" aria-live="polite">
                  {chatsLoading ? <LoadingState label="Loading saved conversations…" /> : !activeChat ? (
                    <EmptyState
                      icon={MessageSquareText}
                      title="Start a conversation"
                      description="Your conversations are saved to the workspace database and can use selected spreadsheets."
                      action={<Button variant="primary" onClick={createNewChat}><Plus className="size-4" /> New conversation</Button>}
                    />
                  ) : activeChat.messages.length === 0 ? (
                    <div className="mx-auto flex max-w-lg flex-col items-center py-8 text-center">
                      <span className="grid size-12 place-items-center rounded-xl bg-violet-50 text-violet-700"><Bot className="size-6" /></span>
                      <h2 className="mt-4 text-base font-semibold text-slate-900">{activeDatasets.length ? 'What would you like to learn?' : 'Select datasets to get started'}</h2>
                      <p className="mt-1 max-w-md text-sm leading-6 text-slate-500">{activeDatasets.length ? 'Ask for a summary, comparison, calculation, or trend grounded in your selected sheets.' : 'Choose one or more uploaded sheets from the panel to the right, then ask a question.'}</p>
                      <div className="mt-5 grid w-full gap-2 sm:grid-cols-2">
                        {['Summarize the selected sheets', 'Compare key values across sheets', 'Find the highest values', 'Describe the main trends'].map((suggestion) => (
                          <button key={suggestion} type="button" disabled={!activeDatasets.length} onClick={() => setQuestion(suggestion)} className="rounded-lg border border-slate-200 px-3 py-2.5 text-left text-xs text-slate-600 hover:border-violet-300 hover:bg-violet-50/40 disabled:cursor-not-allowed disabled:opacity-50">{suggestion}</button>
                        ))}
                      </div>
                    </div>
                  ) : activeChat.messages.map((message) => (
                    <article key={message.id} className={`flex gap-3 ${message.role === 'user' ? 'flex-row-reverse' : ''}`}>
                      <span className={`grid size-8 shrink-0 place-items-center rounded-lg ${message.role === 'user' ? 'bg-slate-100 text-slate-600' : 'bg-violet-50 text-violet-700'}`}>
                        {message.role === 'user' ? <span className="text-[10px] font-semibold">YOU</span> : <Sparkles className="size-4" />}
                      </span>
                      <div className={`min-w-0 max-w-[88%] rounded-xl px-4 py-3 ${message.role === 'user' ? 'bg-violet-700 text-white' : 'bg-slate-50 text-slate-800'}`}>
                        <div className={`markdown-content max-w-none break-words text-sm leading-6 ${message.role === 'user' ? 'text-white' : 'text-slate-800'}`}>
                          <ReactMarkdown remarkPlugins={[remarkGfm]}>{message.content || ''}</ReactMarkdown>
                        </div>
                        {message.structuredAnswer && <StructuredAnswer answer={message.structuredAnswer} disabled={chatLoading} />}
                        {message.sqlAnalysis && (
                          <SQLAnalysisResults
                            analysis={message.sqlAnalysis}
                            onApproveRelationship={(relationship) => (
                              approveAndRetrySQLRelationship(relationship, message.question)
                            )}
                          />
                        )}
                        {message.sql && (
                          <details className="mt-3 rounded-lg border border-slate-200 bg-white p-3 text-slate-800">
                            <summary className="cursor-pointer text-xs font-semibold">View generated SQL</summary>
                            <pre className="mt-3 max-w-full overflow-auto rounded-md bg-slate-950 p-3 text-xs text-slate-100"><code>{message.sql}</code></pre>
                          </details>
                        )}
                        {message.sources?.length > 0 && (
                          <p className="mt-3 border-t border-slate-200 pt-2 text-xs text-slate-500">Grounded in {message.sources.length} evidence source{message.sources.length === 1 ? '' : 's'}.</p>
                        )}
                        {message.graphWarning && <p className="mt-2 text-xs text-amber-700">{message.graphWarning}</p>}
                      </div>
                    </article>
                  ))}
                  {chatLoading && <div className="flex items-center gap-2 pl-11 text-sm text-slate-500"><span className="size-2 animate-pulse rounded-full bg-violet-500" />Analyzing selected datasets…</div>}
                  {chatInputError && <Alert className="ml-11" title="Could not complete the request">{chatInputError}</Alert>}
                </div>

                {activeChat && (
                  <form
                    className="border-t border-slate-100 p-3 sm:p-4"
                    onSubmit={(event) => { event.preventDefault(); sendQuestion() }}
                  >
                    <label className="sr-only" htmlFor="analyst-question">Ask a question about selected datasets</label>
                    <textarea
                      id="analyst-question"
                      className={`${inputClass} min-h-20 resize-y`}
                      value={question}
                      onChange={(event) => setQuestion(event.target.value)}
                      onKeyDown={(event) => {
                        if (event.key === 'Enter' && !event.shiftKey) {
                          event.preventDefault()
                          event.currentTarget.form?.requestSubmit()
                        }
                      }}
                      placeholder="Ask a question about your selected datasets…"
                      disabled={chatLoading}
                    />
                    <div className="mt-2 flex items-center justify-between gap-3">
                      <span className="text-[11px] text-slate-400">Enter to send · Shift + Enter for a new line</span>
                      {chatLoading ? (
                        <Button type="button" variant="danger" size="sm" onClick={stopCurrentRequest}><X className="size-4" /> Stop</Button>
                      ) : (
                        <Button type="submit" variant="primary" size="sm" disabled={!question.trim() || !activeDatasets.length}>
                          <Send className="size-3.5" /> Ask
                        </Button>
                      )}
                    </div>
                  </form>
                )}
              </section>

              <aside className="flex max-h-64 w-full shrink-0 flex-col overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm lg:max-h-none lg:w-72">
                <div className="border-b border-slate-100 px-4 py-4">
                  <h2 className="text-sm font-semibold text-slate-900">Selected datasets</h2>
                  <p className="mt-1 text-xs leading-5 text-slate-500">Choose up to five datasets for this conversation.</p>
                </div>
                <label className="sr-only" htmlFor="analyst-dataset-search">Filter available datasets</label>
                <div className="relative px-3 py-3">
                  <Search className="pointer-events-none absolute left-6 top-1/2 size-4 -translate-y-1/2 text-slate-400" />
                  <input id="analyst-dataset-search" className={`${inputClass} py-2 pl-9`} type="search" value={datasetSearch} onChange={(event) => setDatasetSearch(event.target.value)} placeholder="Find a dataset" />
                </div>
                <div className="min-h-0 flex-1 space-y-1 overflow-y-auto px-3 pb-3">
                  {datasetsLoading ? <p className="px-2 py-3 text-xs text-slate-500">Loading datasets…</p> : filteredDatasets.map((dataset) => {
                    const selected = selectedConversationIds.has(dataset.dataset_id)
                    const atLimit = (activeChat?.selectedDatasetIds?.length || 0) >= 5
                    return (
                      <label key={dataset.dataset_id} className={`flex cursor-pointer items-start gap-2.5 rounded-lg border px-2.5 py-2.5 ${selected ? 'border-violet-200 bg-violet-50/70' : 'border-transparent hover:bg-slate-50'} ${!activeChat ? 'cursor-not-allowed opacity-50' : ''}`}>
                        <input className="mt-0.5 size-4 accent-violet-700" type="checkbox" checked={selected} disabled={!activeChat || (!selected && atLimit)} onChange={(event) => setDatasetSelected(dataset.dataset_id, event.target.checked)} />
                        <span className="min-w-0">
                          <span className="block truncate text-xs font-medium text-slate-800">{getDatasetLabel(dataset)}</span>
                          <span className="mt-1 block text-[11px] text-slate-500">{formatNumber(dataset.row_count)} rows · {formatNumber(dataset.column_count)} columns</span>
                        </span>
                      </label>
                    )
                  })}
                  {!datasetsLoading && filteredDatasets.length === 0 && <p className="px-2 py-3 text-xs text-slate-500">{datasets.length ? 'No matching datasets.' : 'Upload a spreadsheet to begin.'}</p>}
                </div>
                {chatError && <p className="border-t border-rose-100 px-4 py-2 text-xs text-rose-700" role="alert">{chatError}</p>}
                {chatNotice && activePage !== 'analyst' && <p className="border-t border-sky-100 px-4 py-2 text-xs text-sky-800" role="status">{chatNotice}</p>}
              </aside>
            </div>
          )}

          {activePage === 'sql' && (
            <div className="space-y-6">
              <PageHeading
                eyebrow="Query workspace"
                title="SQL Studio"
                description="Describe the analysis you need. The existing backend generates a read-only SQL plan, validates it, and executes it against the selected datasets."
              />
              <div className="grid gap-5 xl:grid-cols-[minmax(0,1.1fr)_minmax(300px,0.9fr)]">
                <Card className="p-5">
                  <div className="mb-4 flex items-start justify-between gap-3">
                    <div>
                      <h2 className="text-sm font-semibold text-slate-900">Analysis request</h2>
                      <p className="mt-1 text-xs leading-5 text-slate-500">Choose datasets in AI Analyst, then describe what you want to calculate.</p>
                    </div>
                    <Badge tone="violet">Read-only SQL</Badge>
                  </div>
                  {!activeChat && (
                    <Alert className="mb-4" title="No active conversation">
                      <span>Start a conversation to select datasets for SQL analysis.</span>
                      <Button className="ml-3" size="sm" onClick={createNewChat}>Create chat</Button>
                    </Alert>
                  )}
                  {activeChat && activeDatasets.length === 0 && (
                    <Alert className="mb-4" title="Select datasets first">
                      <Button size="sm" onClick={() => navigate('analyst')}>Choose datasets in AI Analyst</Button>
                    </Alert>
                  )}
                  <label className="mb-2 block text-sm font-medium text-slate-700" htmlFor="sql-prompt">What should the query return?</label>
                  <textarea
                    id="sql-prompt"
                    className={`${inputClass} min-h-36 resize-y font-mono text-sm`}
                    value={sqlPrompt}
                    onChange={(event) => setSqlPrompt(event.target.value)}
                    placeholder="For example: Show the total sales by region, ordered from highest to lowest."
                    disabled={sqlLoading}
                  />
                  <div className="mt-3 flex flex-wrap items-center justify-between gap-3">
                    <span className="text-xs text-slate-500">{activeDatasets.length ? `${activeDatasets.length} dataset${activeDatasets.length === 1 ? '' : 's'} in scope` : 'No datasets in scope'}</span>
                    <div className="flex gap-2">
                      <Button onClick={() => { setSqlPrompt(''); setSqlAnalysis(null); setSqlError('') }} disabled={sqlLoading || (!sqlPrompt && !sqlAnalysis)}>Clear</Button>
                      <Button variant="primary" onClick={() => runSQLAnalysis('analysis')} disabled={sqlLoading || !sqlPrompt.trim() || !activeDatasets.length}>
                        {sqlLoading ? <><RefreshCw className="size-4 animate-spin" /> Running…</> : <><PlayIcon /> Generate & execute</>}
                      </Button>
                      <Button onClick={() => runSQLAnalysis('code_generation')} disabled={sqlLoading || !sqlPrompt.trim() || !activeDatasets.length}>
                        Generate SQL only
                      </Button>
                    </div>
                  </div>
                  {sqlError && <Alert className="mt-4" title="SQL analysis failed">{sqlError}</Alert>}
                  {sqlLoading && <LoadingState label="Generating and safely executing SQL…" />}
                </Card>

                <Card className="min-w-0 p-5">
                  <div className="mb-4 flex items-center justify-between gap-3">
                    <div>
                      <h2 className="text-sm font-semibold text-slate-900">Generated SQL</h2>
                      <p className="mt-1 text-xs text-slate-500">SQL is generated and executed by the existing analysis service.</p>
                    </div>
                    {sqlAnalysis?.queries?.[0]?.sql && (
                      <Button size="sm" onClick={async () => {
                        try {
                          await navigator.clipboard.writeText(sqlAnalysis.queries.map((item) => item.sql).filter(Boolean).join('\n\n'))
                        } catch {
                          setSqlError('Could not copy SQL. Select and copy the query manually.')
                        }
                      }}>
                        <Copy className="size-4" /> Copy SQL
                      </Button>
                    )}
                  </div>
                  {sqlAnalysis?.queries?.length ? (
                    <div className="max-h-[34rem] space-y-4 overflow-auto">
                      {sqlAnalysis.queries.map((query, index) => (
                        <div key={query.query_id || index} className="overflow-hidden rounded-lg border border-slate-200">
                          <div className="flex items-center justify-between gap-3 border-b border-slate-800 bg-slate-900 px-3 py-2">
                            <span className="truncate text-xs font-medium text-slate-200">{query.title || `Query ${index + 1}`}</span>
                            <Badge tone={query.execution_status === 'success' ? 'success' : query.execution_status === 'failed' ? 'error' : 'neutral'}>{(query.execution_status || 'pending').replaceAll('_', ' ')}</Badge>
                          </div>
                          <pre className="max-w-full overflow-auto bg-slate-950 p-4 text-xs leading-5 text-slate-100"><code>{query.sql || 'No SQL was generated for this request.'}</code></pre>
                          {query.error && <p className="border-t border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700">{query.error}</p>}
                        </div>
                      ))}
                      <SQLAnalysisResults
                        analysis={sqlAnalysis}
                        onApproveRelationship={(relationship) => (
                          approveAndRetrySQLRelationship(relationship, sqlAnalysis.original_prompt || sqlPrompt)
                        )}
                      />
                    </div>
                  ) : (
                    <EmptyState icon={Code2} title="Your query will appear here" description="Write an analysis request and run it to see the generated SQL and real results." />
                  )}
                </Card>
              </div>
              <p className="text-xs leading-5 text-slate-500">Direct execution of manually authored SQL is not exposed by the current API. This screen uses the existing natural-language SQL analysis endpoint, which validates and executes generated read-only queries.</p>
            </div>
          )}

          {activePage === 'knowledge' && (
            <div className="space-y-5">
              <PageHeading
                eyebrow="Explore connections"
                title="Knowledge Graph"
                description="Inspect the live graph built from your uploaded datasets and their inferred relationships."
              />
              <Suspense fallback={<LoadingState label="Loading graph explorer…" />}>
                <KnowledgeGraph chat={null} onQuery={(datasetId) => {
                  if (!datasetId) return
                  askAboutGraphDataset(datasetId)
                }} />
              </Suspense>
            </div>
          )}

          {activePage === 'settings' && (
            <div className="space-y-6">
              <PageHeading
                eyebrow="Workspace"
                title="Settings"
                description="Configuration and service status supported by this deployment."
              />
              <Card>
                <div className="border-b border-slate-100 px-5 py-4">
                  <h2 className="text-sm font-semibold text-slate-900">Service status</h2>
                  <p className="mt-1 text-xs text-slate-500">Live health information reported by FastAPI.</p>
                </div>
                <dl className="divide-y divide-slate-100">
                  <div className="flex flex-wrap items-center justify-between gap-3 px-5 py-4">
                    <dt className="text-sm text-slate-700">API</dt>
                    <dd><Badge tone={apiStatus === 'connected' ? 'success' : apiStatus === 'checking' ? 'warning' : 'error'}>{apiStatus === 'connected' ? 'Connected' : apiStatus === 'checking' ? 'Checking' : 'Unavailable'}</Badge></dd>
                  </div>
                  <div className="flex flex-wrap items-center justify-between gap-3 px-5 py-4">
                    <dt className="text-sm text-slate-700">SQLite database</dt>
                    <dd className="text-sm text-slate-500">{health?.checks?.sqlite?.status || 'Status not reported'}</dd>
                  </div>
                  <div className="flex flex-wrap items-center justify-between gap-3 px-5 py-4">
                    <dt className="text-sm text-slate-700">Knowledge graph store</dt>
                    <dd className="text-sm text-slate-500">{health?.checks?.neo4j?.configured ? 'Configured' : 'SQLite graph available'}</dd>
                  </div>
                </dl>
              </Card>
              <Card className="p-5">
                <h2 className="text-sm font-semibold text-slate-900">Data and configuration</h2>
                <p className="mt-2 max-w-3xl text-sm leading-6 text-slate-600">
                  CSV and Excel uploads are supported up to 10 MB. Database paths, AI provider credentials, and deployment settings are managed by the server environment and are not exposed in this UI. This installation does not provide user profile or preference controls.
                </p>
                <Button className="mt-4" onClick={() => { setHealth(null); checkHealth().then(setHealth).then(() => setApiStatus('connected')).catch(() => setApiStatus('disconnected')) }}>
                  <RefreshCw className="size-4" /> Refresh status
                </Button>
              </Card>
            </div>
          )}
        </div>
      </main>

      {datasetDetails && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/50 p-3 sm:p-6" role="presentation" onMouseDown={(event) => { if (event.target === event.currentTarget) setDatasetDetails(null) }}>
          <section className="flex max-h-[92vh] w-full max-w-5xl flex-col overflow-hidden rounded-xl bg-white shadow-xl" role="dialog" aria-modal="true" aria-labelledby="dataset-detail-title">
            <header className="flex items-start justify-between gap-4 border-b border-slate-200 px-5 py-4">
              <div className="min-w-0">
                <p className="text-xs font-medium uppercase tracking-wide text-violet-700">{datasetDetails.tab === 'preview' ? 'Data preview' : 'Schema inspection'}</p>
                <h2 className="mt-1 truncate text-base font-semibold text-slate-900" id="dataset-detail-title">{getDatasetLabel(datasetDetails.dataset)}</h2>
              </div>
              <button type="button" className="rounded-lg p-2 text-slate-500 hover:bg-slate-100 hover:text-slate-900 focus-visible:outline-2 focus-visible:outline-violet-600" onClick={() => setDatasetDetails(null)} aria-label="Close dataset details"><X className="size-5" /></button>
            </header>
            <div className="flex gap-2 border-b border-slate-100 px-5 py-3">
              <Button size="sm" variant={datasetDetails.tab === 'preview' ? 'primary' : 'secondary'} onClick={() => setDatasetDetails((current) => ({ ...current, tab: 'preview' }))}><Table2 className="size-4" /> Preview</Button>
              <Button size="sm" variant={datasetDetails.tab === 'schema' ? 'primary' : 'secondary'} onClick={() => setDatasetDetails((current) => ({ ...current, tab: 'schema' }))}><Code2 className="size-4" /> Schema</Button>
            </div>
            <div className="min-h-40 flex-1 overflow-auto p-4 sm:p-5">
              {datasetDetails.loading ? <LoadingState label="Loading dataset details…" /> : datasetDetails.error ? <Alert title="Some details could not be loaded">{datasetDetails.error}</Alert> : datasetDetails.tab === 'preview' ? (
                <Table
                  columns={datasetDetails.preview?.rows?.length ? Object.keys(datasetDetails.preview.rows[0]) : []}
                  rows={datasetDetails.preview?.rows || []}
                  emptyMessage="No preview rows are available for this dataset."
                />
              ) : (
                <div className="overflow-hidden rounded-lg border border-slate-200">
                  <table className="w-full min-w-[520px] text-left text-sm">
                    <thead className="bg-slate-50 text-xs font-semibold uppercase tracking-wide text-slate-500"><tr><th className="px-4 py-3">Column</th><th className="px-4 py-3">Type</th><th className="px-4 py-3">Nulls</th><th className="px-4 py-3">Unique values</th><th className="px-4 py-3">Key</th></tr></thead>
                    <tbody className="divide-y divide-slate-100">
                      {(datasetDetails.schema?.columns || []).map((column) => (
                        <tr key={column.name}>
                          <td className="px-4 py-3 font-medium text-slate-800">{column.name}</td>
                          <td className="px-4 py-3 text-slate-600">{column.sqlite_type || 'UNKNOWN'}</td>
                          <td className="px-4 py-3 text-slate-600">{formatNumber(column.null_count)}</td>
                          <td className="px-4 py-3 text-slate-600">{formatNumber(column.unique_count)}</td>
                          <td className="px-4 py-3">{column.is_potential_key ? <Badge tone="success"><Check className="mr-1 size-3" /> Candidate</Badge> : <span className="text-slate-400">—</span>}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                  {!datasetDetails.schema?.columns?.length && <EmptyState icon={Code2} title="Schema unavailable" description="The API did not return column details for this dataset." />}
                </div>
              )}
            </div>
            <footer className="flex flex-wrap justify-between gap-2 border-t border-slate-100 px-5 py-3 text-xs text-slate-500">
              <span>{formatNumber(datasetDetails.dataset.row_count)} rows · {formatNumber(datasetDetails.dataset.column_count)} columns</span>
              <span>{datasetDetails.schema?.table_name || datasetDetails.dataset.table_name || ''}</span>
            </footer>
          </section>
        </div>
      )}
    </div>
  )
}

function PlayIcon() {
  return <ArrowRight className="size-4" aria-hidden="true" />
}

export default App
