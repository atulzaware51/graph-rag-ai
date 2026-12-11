import http from 'node:http'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import express from 'express'
import { Server as SocketIOServer } from 'socket.io'
import { YSocketIO } from 'y-socket.io/dist/server'

const app = express()
const httpServer = http.createServer(app)
const io = new SocketIOServer(httpServer, {
  cors: {
    origin: '*',
    methods: ['GET', 'POST'],
  },
})

app.get('/health', (_request, response) => {
  response.status(200).json({ status: 'ok' })
})

const __dirname = path.dirname(fileURLToPath(import.meta.url))
app.use(express.static(path.join(__dirname, 'public')))

const ySocketIO = new YSocketIO(io)
ySocketIO.initialize()

const port = Number(process.env.PORT || 3000)
httpServer.listen(port, '0.0.0.0', () => {
  console.log(`Collaborative editor listening on port ${port}`)
})
