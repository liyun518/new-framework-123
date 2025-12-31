import http from 'node:http'
import https from 'node:https'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const __filename = fileURLToPath(import.meta.url)
const __dirname = path.dirname(__filename)

const PORT = Number(process.env.PORT || 80)
const BACKEND_URL = process.env.BACKEND_URL || 'http://nofx:8080'
const STATIC_DIR = process.env.STATIC_DIR || path.join(__dirname, 'dist')

const MIME_TYPES = {
  '.html': 'text/html; charset=utf-8',
  '.js': 'application/javascript; charset=utf-8',
  '.css': 'text/css; charset=utf-8',
  '.json': 'application/json; charset=utf-8',
  '.svg': 'image/svg+xml',
  '.png': 'image/png',
  '.jpg': 'image/jpeg',
  '.jpeg': 'image/jpeg',
  '.gif': 'image/gif',
  '.ico': 'image/x-icon',
  '.woff': 'font/woff',
  '.woff2': 'font/woff2',
}

function sendJSON(res, statusCode, data) {
  const body = JSON.stringify(data)
  res.writeHead(statusCode, {
    'Content-Type': 'application/json; charset=utf-8',
    'Content-Length': Buffer.byteLength(body),
    'Cache-Control': 'no-store',
  })
  res.end(body)
}

function readRequestBody(req) {
  return new Promise((resolve, reject) => {
    const chunks = []
    req.on('data', (chunk) => chunks.push(chunk))
    req.on('end', () => resolve(Buffer.concat(chunks)))
    req.on('error', reject)
  })
}

function proxyToBackend(req, res) {
  const upstream = new URL(req.url, BACKEND_URL)

  const options = {
    protocol: upstream.protocol,
    hostname: upstream.hostname,
    port: upstream.port,
    method: req.method,
    path: upstream.pathname + upstream.search,
    headers: {
      ...req.headers,
      host: upstream.host,
    },
  }

  const client = upstream.protocol === 'https:' ? https : http

  const upstreamReq = client.request(options, (upstreamRes) => {
    const headers = { ...upstreamRes.headers }
    delete headers['content-length']

    res.writeHead(upstreamRes.statusCode || 502, headers)
    upstreamRes.pipe(res)
  })

  upstreamReq.on('error', (err) => {
    sendJSON(res, 502, { error: 'bad_gateway', message: err?.message || String(err) })
  })

  req.pipe(upstreamReq)
}

function fetchBinanceFuturesKlines({ symbol, interval, limit }) {
  return new Promise((resolve, reject) => {
    const safeLimit = Math.max(1, Math.min(Number(limit || 500), 1500))
    const url = new URL('https://fapi.binance.com/fapi/v1/klines')
    url.searchParams.set('symbol', symbol)
    url.searchParams.set('interval', interval)
    url.searchParams.set('limit', String(safeLimit))

    https
      .get(url, (r) => {
        let raw = ''
        r.setEncoding('utf8')
        r.on('data', (chunk) => (raw += chunk))
        r.on('end', () => {
          if (r.statusCode && r.statusCode >= 400) {
            return reject(new Error(`binance_http_${r.statusCode}: ${raw.slice(0, 200)}`))
          }

          try {
            const arr = JSON.parse(raw)
            if (!Array.isArray(arr)) {
              return reject(new Error('binance_invalid_response'))
            }

            const mapped = arr.map((k) => ({
              openTime: Number(k[0]),
              open: Number(k[1]),
              high: Number(k[2]),
              low: Number(k[3]),
              close: Number(k[4]),
              volume: Number(k[5]),
              closeTime: Number(k[6]),
            }))
            resolve(mapped)
          } catch (e) {
            reject(e)
          }
        })
      })
      .on('error', reject)
  })
}

function serveStatic(req, res) {
  const url = new URL(req.url, 'http://localhost')
  const pathname = decodeURIComponent(url.pathname)

  let filePath = path.join(STATIC_DIR, pathname)
  if (pathname.endsWith('/')) filePath = path.join(filePath, 'index.html')

  // prevent path traversal
  if (!filePath.startsWith(STATIC_DIR)) {
    res.writeHead(403)
    return res.end('Forbidden')
  }

  // try direct file
  if (fs.existsSync(filePath) && fs.statSync(filePath).isFile()) {
    const ext = path.extname(filePath).toLowerCase()
    const contentType = MIME_TYPES[ext] || 'application/octet-stream'

    res.writeHead(200, {
      'Content-Type': contentType,
      'Cache-Control': ext === '.html' ? 'no-store' : 'public, max-age=31536000, immutable',
    })
    return fs.createReadStream(filePath).pipe(res)
  }

  // SPA fallback
  const indexPath = path.join(STATIC_DIR, 'index.html')
  if (fs.existsSync(indexPath)) {
    res.writeHead(200, { 'Content-Type': 'text/html; charset=utf-8', 'Cache-Control': 'no-store' })
    return fs.createReadStream(indexPath).pipe(res)
  }

  res.writeHead(404)
  res.end('Not Found')
}

const server = http.createServer(async (req, res) => {
  try {
    if (!req.url) return sendJSON(res, 400, { error: 'bad_request' })

    const url = new URL(req.url, 'http://localhost')

    if (url.pathname === '/health') {
      res.writeHead(200, { 'Content-Type': 'text/plain; charset=utf-8' })
      return res.end('ok')
    }

    if (url.pathname === '/api/klines') {
      const symbol = (url.searchParams.get('symbol') || '').toUpperCase()
      const interval = url.searchParams.get('interval') || '5m'
      const limit = url.searchParams.get('limit') || '500'
      const exchange = (url.searchParams.get('exchange') || 'binance').toLowerCase()

      if (!symbol || symbol === 'ALL') {
        return sendJSON(res, 400, { error: 'invalid_symbol', message: 'symbol is required' })
      }
      if (exchange !== 'binance') {
        return sendJSON(res, 400, { error: 'unsupported_exchange', message: 'only binance supported' })
      }

      const data = await fetchBinanceFuturesKlines({ symbol, interval, limit })
      return sendJSON(res, 200, data)
    }

    if (url.pathname.startsWith('/api/')) {
      return proxyToBackend(req, res)
    }

    return serveStatic(req, res)
  } catch (err) {
    return sendJSON(res, 500, { error: 'internal_error', message: err?.message || String(err) })
  }
})

server.listen(PORT, '0.0.0.0', () => {
  console.log(`[frontend] listening on ${PORT}`)
  console.log(`[frontend] backend=${BACKEND_URL}`)
  console.log(`[frontend] static=${STATIC_DIR}`)
})
