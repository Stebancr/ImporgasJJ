import { EventEmitter } from 'node:events'
import { Boom } from '@hapi/boom'
import makeWASocket, { Browsers, DisconnectReason, fetchLatestWaWebVersion, makeCacheableSignalKeyStore } from '@whiskeysockets/baileys'
import pino from 'pino'
import QRCode from 'qrcode'
import { env } from '../config/env.js'
import { crmPost } from '../crm/client.js'
import { clearAuthState, loadAuthState } from './auth-state.js'
import { IncomingMessageQueue } from './incoming-queue.js'
import { maskJid, processIncoming, sendOutbound } from './messages.js'
import { loadOutboundResults, saveOutboundResults } from './outbound-state.js'

export type GatewayStatus = 'disconnected'|'waiting_for_qr'|'qr_ready'|'connecting'|'connected'|'logged_out'|'reconnecting'|'error'
export type State = { connection_id:string; status:GatewayStatus; qr_data_url?:string; qr_expires_at?:string; phone_number?:string; last_connected_at?:string; last_error?:string }

export class ConnectionManager extends EventEmitter {
  private socket: ReturnType<typeof makeWASocket> | null = null
  private connecting: Promise<void> | null = null
  private retry = 0
  private generation = 0
  private qrRevision = 0
  private qrTimer?: NodeJS.Timeout
  private outbound: Map<string, { external_message_id:string; status:string }> | null = null
  private outboundByExternal = new Map<string, string>()
  private outboundInFlight = new Map<string, Promise<{ external_message_id:string; status:string }>>()
  private allowReconnect = true
  private crmSyncTimers = new Set<NodeJS.Timeout>()
  private reconnectTimer?: NodeJS.Timeout
  private profilePictures = new Map<string, { url: string; expiresAt: number }>()
  private readonly incomingQueue = new IncomingMessageQueue(4)
  state: State = { connection_id: env.WHATSAPP_CONNECTION_ID, status: 'disconnected' }

  private publish(patch: Partial<State>) {
    this.state = { ...this.state, ...patch }
    this.emit('state', this.state)
    const payload = { ...this.state, qr_data_url: undefined }
    void crmPost('/internal/whatsapp/status/', payload).catch(() => {
      // Django puede estar reiniciándose mientras Baileys ya conserva la
      // sesión. Reintentar el último estado evita que el gateway quede
      // conectado, pero la integración permanezca inactiva en el CRM.
      const retry = (attempt: number) => {
        const timer = setTimeout(() => {
          this.crmSyncTimers.delete(timer)
          // El estado puede haber cambiado mientras Django arrancaba. Enviar
          // siempre el valor actual evita que un reintento antiguo (por
          // ejemplo, "connecting") sobrescriba una conexión ya abierta.
          const currentPayload = { ...this.state, qr_data_url: undefined }
          void crmPost('/internal/whatsapp/status/', currentPayload).catch(() => {
            if (attempt < 5) retry(attempt + 1)
          })
        }, Math.min(30_000, 1000 * 2 ** attempt))
        this.crmSyncTimers.add(timer)
      }
      retry(0)
    })
  }

  private async ensureOutboundState() {
    if (!this.outbound) this.outbound = await loadOutboundResults()
    this.outboundByExternal.clear()
    for (const [clientMessageId, result] of this.outbound) {
      if (result.external_message_id) this.outboundByExternal.set(result.external_message_id, clientMessageId)
    }
  }

  private crmClientMessageId(externalMessageId: string): string | undefined {
    return this.outboundByExternal.get(externalMessageId)
  }

  private async profilePictureUrl(socket: NonNullable<ReturnType<typeof makeWASocket>>, jid: string): Promise<string> {
    const cached = this.profilePictures.get(jid)
    if (cached && cached.expiresAt > Date.now()) return cached.url
    let url = ''
    let timeout: NodeJS.Timeout | undefined
    try {
      const result = await Promise.race([
        socket.profilePictureUrl(jid, 'image'),
        new Promise<undefined>(resolve => { timeout = setTimeout(() => resolve(undefined), 2000) }),
      ])
      const parsed = result ? new URL(result) : null
      if (parsed?.protocol === 'https:') url = parsed.toString()
    } catch {
      // La privacidad del contacto o una cuenta sin foto son resultados
      // normales. No convertirlos en un error de conexión del gateway.
    } finally {
      if (timeout) clearTimeout(timeout)
    }
    this.profilePictures.set(jid, {
      url,
      expiresAt: Date.now() + (url ? 6 * 60 * 60 * 1000 : 60 * 60 * 1000),
    })
    console.log(JSON.stringify({
      event: 'gateway.profile_picture_checked', jid: maskJid(jid), available: Boolean(url),
    }))
    return url
  }

  async connect(forceQr = false, manual = false): Promise<void> {
    if (this.connecting) {
      if (!forceQr) return this.connecting
      await this.connecting
      if (this.state.status === 'connecting' || this.state.status === 'qr_ready' || this.state.status === 'connected') return
      return this.connect(true)
    }
    if (this.state.status === 'connected') return
    if (forceQr || manual) this.retry = 0
    this.connecting = this.open(forceQr).finally(() => { this.connecting = null })
    return this.connecting
  }

  private async open(forceQr: boolean): Promise<void> {
    this.allowReconnect = true
    if (this.reconnectTimer) {
      clearTimeout(this.reconnectTimer)
      this.reconnectTimer = undefined
    }
    if (forceQr) this.retry = 0
    if (this.qrTimer) clearTimeout(this.qrTimer)
    this.qrTimer = undefined
    const generation = ++this.generation
    const previous = this.socket
    this.socket = null
    previous?.end(undefined)
    this.publish({ status: 'connecting', last_error: '', qr_data_url: undefined, qr_expires_at: undefined })
    const { state, saveCreds } = await loadAuthState(env.WHATSAPP_CONNECTION_ID)
    await this.ensureOutboundState()
    if (generation !== this.generation) return
    // The version bundled with Baileys can expire before its next release.
    let version: [number, number, number] | undefined
    try {
      const current = await fetchLatestWaWebVersion({ signal: AbortSignal.timeout(8000) })
      if (current.isLatest && current.version.length === 3 && current.version.every(Number.isSafeInteger)) {
        version = current.version
      }
    } catch {
      // Keep the library default when the official version lookup is unavailable.
    }
    if (generation !== this.generation) return
    console.log(JSON.stringify({ event: 'gateway.protocol_version', source: version ? 'whatsapp_web' : 'bundled', version }))
    const logger = pino({ level: 'silent' })
    const sock = makeWASocket({
      auth: { creds: state.creds, keys: makeCacheableSignalKeyStore(state.keys, logger) },
      logger,
      ...(version ? { version } : {}),
      browser: Browsers.ubuntu('IMPORGAS CRM'),
      markOnlineOnConnect: false,
      syncFullHistory: false,
      generateHighQualityLinkPreview: false,
    })
    this.socket = sock
    sock.ev.on('creds.update', async () => {
      if (generation !== this.generation) return
      try {
        await saveCreds()
        console.log(JSON.stringify({
          event: 'gateway.credentials_saved',
          connection_id: env.WHATSAPP_CONNECTION_ID,
          registered: Boolean(state.creds.registered),
        }))
      } catch (error: any) {
        const safeError = String(error?.message || error).slice(0, 300)
        console.error(JSON.stringify({
          event: 'gateway.credentials_save_failed',
          connection_id: env.WHATSAPP_CONNECTION_ID,
          error: safeError,
        }))
        this.publish({ status: 'error', last_error: 'No fue posible guardar las credenciales de WhatsApp.' })
      }
    })
    await this.ensureOutboundState()
    sock.ev.on('messages.upsert', ({ messages, type }) => {
      if (generation !== this.generation) return
      const resolvePhoneJid = (jid: string) => sock.signalRepository.lidMapping.getPNForLID(jid)
      for (const message of messages) {
        const eventSource = type === 'notify' ? 'notify' : 'append'
        console.log(JSON.stringify({
          event: 'gateway.baileys_message', source: eventSource,
          jid: maskJid(message.key.remoteJid), external_message_id: message.key.id || '-',
          from_me: Boolean(message.key.fromMe),
        }))
        const process = async () => {
          const profilePictureUrl = !message.key.fromMe && eventSource === 'notify'
            ? await this.profilePictureUrl(sock, String(message.key.remoteJid || ''))
            : ''
          return processIncoming(env.WHATSAPP_CONNECTION_ID, message, resolvePhoneJid, {
            eventSource,
            profilePictureUrl,
            crmClientMessageId: id => this.crmClientMessageId(id),
          })
        }
        this.incomingQueue.enqueueLive(() => process()
          .then(result => console.log(JSON.stringify({ event: 'gateway.message', result, external_message_id: message.key.id || '-' })))
          .catch(error => {
            const safeError = String(error?.message || error).slice(0, 300)
            console.error(JSON.stringify({ event: 'gateway.message_failed', external_message_id: message.key.id || '-', error: safeError }))
            this.publish({ last_error: safeError })
          }))
      }
    })
    sock.ev.on('messaging-history.set', ({ messages }) => {
      if (generation !== this.generation) return
      console.log(JSON.stringify({ event: 'gateway.history_received', messages: messages.length }))
      const resolvePhoneJid = (jid: string) => sock.signalRepository.lidMapping.getPNForLID(jid)
      this.incomingQueue.enqueueHistory(messages, message => processIncoming(env.WHATSAPP_CONNECTION_ID, message, resolvePhoneJid, {
          eventSource: 'history',
          crmClientMessageId: id => this.crmClientMessageId(id),
        }).then(result => console.log(JSON.stringify({
          event: 'gateway.history_message', result, external_message_id: message.key.id || '-',
        }))).catch(error => console.error(JSON.stringify({
          event: 'gateway.history_failed', external_message_id: message.key.id || '-',
          error: String(error?.message || error).slice(0, 300),
        }))))
    })
    sock.ev.on('chats.upsert', chats => console.log(JSON.stringify({ event: 'gateway.chats_upsert', count: chats.length })))
    sock.ev.on('chats.update', chats => console.log(JSON.stringify({ event: 'gateway.chats_update', count: chats.length })))
    sock.ev.on('contacts.upsert', contacts => console.log(JSON.stringify({ event: 'gateway.contacts_upsert', count: contacts.length })))
    sock.ev.on('connection.update', async ({ connection, lastDisconnect, qr }) => {
      if (sock !== this.socket || generation !== this.generation) return
      const statusCode = (lastDisconnect?.error as Boom | undefined)?.output?.statusCode
      const reason = statusCode
        ? String((DisconnectReason as Record<number, string>)[statusCode] || 'unknown')
        : '-'
      console.log(JSON.stringify({
        event: 'gateway.connection_update',
        connection: connection || '-',
        qr: Boolean(qr),
        disconnect_code: statusCode || '-',
        disconnect_reason: reason,
        registered: Boolean(state.creds.registered),
        retry: this.retry,
      }))
      if (qr && connection !== 'open' && connection !== 'close') {
        const revision = ++this.qrRevision
        const qrData = await QRCode.toDataURL(qr, { errorCorrectionLevel: 'M', margin: 2, width: 320 })
        if (generation !== this.generation || sock !== this.socket || revision !== this.qrRevision || this.state.status === 'connected') return
        this.retry = 0
        const expires = new Date(Date.now() + env.WHATSAPP_QR_TTL_SECONDS * 1000).toISOString()
        this.publish({ status: 'qr_ready', qr_data_url: qrData, qr_expires_at: expires })
        if (this.qrTimer) clearTimeout(this.qrTimer)
        this.qrTimer = setTimeout(() => {
          if (generation === this.generation && revision === this.qrRevision && this.state.status === 'qr_ready') this.publish({ status: 'waiting_for_qr', qr_data_url: undefined, qr_expires_at: undefined })
        }, env.WHATSAPP_QR_TTL_SECONDS * 1000)
      } else if (connection === 'open') {
        this.retry = 0
        if (this.qrTimer) clearTimeout(this.qrTimer)
        const phone = String(sock.user?.id || '').split(':')[0]?.split('@')[0] || ''
        this.publish({ status: 'connected', phone_number: phone, last_connected_at: new Date().toISOString(), qr_data_url: undefined, qr_expires_at: undefined })
      } else if (connection === 'close') {
        if (!this.allowReconnect) return
        if (this.qrTimer) clearTimeout(this.qrTimer)
        this.qrTimer = undefined
        if (this.reconnectTimer) clearTimeout(this.reconnectTimer)
        this.reconnectTimer = undefined
        this.publish({ qr_data_url: undefined, qr_expires_at: undefined })
        if (statusCode === DisconnectReason.restartRequired) {
          this.retry = 0
          this.publish({ status: 'reconnecting', last_error: '' })
          this.reconnectTimer = setTimeout(() => {
            this.reconnectTimer = undefined
            if (this.allowReconnect) void this.connect()
          }, 250)
          return
        }
        if (statusCode === DisconnectReason.loggedOut || statusCode === DisconnectReason.badSession) {
          // Conservar el volumen para diagnóstico y recuperación manual. Solo
          // logout() o un QR forzado, ambos iniciados por un administrador,
          // eliminan credenciales persistidas.
          this.publish({
            status: 'logged_out', phone_number: '', qr_data_url: undefined,
            last_error: `WhatsApp cerró o invalidó la sesión (${reason}). Revisa la sesión y autoriza su desvinculación antes de vincular otra cuenta.`,
          })
          return
        }
        this.retry += 1
        if (this.retry > 8) { this.publish({ status: 'error', last_error: 'Se agotaron los intentos de reconexión.' }); return }
        this.publish({ status: 'reconnecting', last_error: 'Conexión temporalmente interrumpida.' })
        const delay = Math.min(60_000, 1000 * 2 ** (this.retry - 1))
        this.reconnectTimer = setTimeout(() => {
          this.reconnectTimer = undefined
          if (this.allowReconnect) void this.connect()
        }, delay)
      }
    })
  }

  async logout(): Promise<void> {
    this.allowReconnect = false
    this.generation += 1
    if (this.qrTimer) clearTimeout(this.qrTimer)
    if (this.reconnectTimer) clearTimeout(this.reconnectTimer)
    this.reconnectTimer = undefined
    const socket = this.socket
    this.socket = null
    if (socket) await socket.logout().catch(() => undefined)
    await clearAuthState(env.WHATSAPP_CONNECTION_ID)
    this.publish({ status: 'logged_out', phone_number: '', last_error: '', qr_data_url: undefined, qr_expires_at: undefined })
  }

  async checkNumber(phone: string): Promise<{ status: string }> {
    if (!/^573\d{9}$/.test(phone)) return { status: 'invalid_number' }
    const socket = this.socket
    if (!socket || this.state.status !== 'connected') return { status: 'disconnected' }
    try {
      const result = await socket.onWhatsApp(phone + '@s.whatsapp.net')
      if (!Array.isArray(result) || result.length !== 1) return { status: 'uncertain' }
      if (result[0]?.exists === true) return { status: 'confirmed' }
      if (result[0]?.exists === false) return { status: 'not_registered' }
      return { status: 'uncertain' }
    } catch {
      return { status: 'temporary_error' }
    }
  }

  async send(payload: any) {
    if (payload.connection_id !== env.WHATSAPP_CONNECTION_ID) throw new Error('Conexión desconocida.')
    const socket = this.socket
    if (!socket || this.state.status !== 'connected') throw new Error('La sesión de WhatsApp Web no está conectada.')
    const key = String(payload.client_message_id || '')
    if (!key) throw new Error('client_message_id es obligatorio.')
    if (!this.outbound) await this.ensureOutboundState()
    if (this.outbound!.has(key)) return this.outbound!.get(key)
    const pending = this.outboundInFlight.get(key)
    if (pending) return pending
    const operation = this.sendOnce(socket, payload, key)
    this.outboundInFlight.set(key, operation)
    try {
      return await operation
    } finally {
      this.outboundInFlight.delete(key)
    }
  }

  private async sendOnce(socket: NonNullable<ReturnType<typeof makeWASocket>>, payload: any, key: string) {
    const proposedExternalId = `CRM${key.replace(/-/g, '').slice(0, 29).toUpperCase()}`
    this.outboundByExternal.set(proposedExternalId, key)
    let sent
    try {
      sent = await sendOutbound(socket, payload, proposedExternalId)
    } catch (error) {
      this.outboundByExternal.delete(proposedExternalId)
      throw error
    }
    const externalMessageId = sent?.key?.id || proposedExternalId
    if (externalMessageId !== proposedExternalId) this.outboundByExternal.delete(proposedExternalId)
    this.outboundByExternal.set(externalMessageId, key)
    const result = { external_message_id: externalMessageId, status: 'sent' }
    this.outbound!.set(key, result)
    if (this.outbound!.size > 5000) this.outbound!.delete(this.outbound!.keys().next().value!)
    await saveOutboundResults(this.outbound!)
    console.log(JSON.stringify({ event: 'gateway.outbound_sent', external_message_id: externalMessageId, jid: maskJid(payload.to) }))
    return result
  }
}

export const connectionManager = new ConnectionManager()
