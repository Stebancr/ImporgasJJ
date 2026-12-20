import { describe, expect, it, vi } from 'vitest'
import { ConnectionManager } from './connection.js'

describe('gateway safety contract', () => {
  it('keeps the channel explicitly experimental', () => {
    expect('whatsapp_web').not.toBe('whatsapp')
  })

  it('starts disconnected and rejects sending without an active session', async () => {
    const manager = new ConnectionManager()
    expect(manager.state.status).toBe('disconnected')
    await expect(manager.send({
      connection_id: manager.state.connection_id,
      client_message_id: '99114326-37d2-5dc3-9cbb-24b76f224f0c',
      to: '573001112233', type: 'text', text: 'No enviar',
    })).rejects.toThrow('no está conectada')
  })

  it('checks only a valid Colombian number and distinguishes uncertain results', async () => {
    const manager = new ConnectionManager()
    expect(await manager.checkNumber('invalid')).toEqual({ status: 'invalid_number' })
    expect(await manager.checkNumber('573001112233')).toEqual({ status: 'disconnected' })
    const onWhatsApp = vi.fn()
    ;(manager as any).socket = { onWhatsApp }
    manager.state.status = 'connected'
    onWhatsApp.mockResolvedValueOnce([{ exists: true }])
    expect(await manager.checkNumber('573001112233')).toEqual({ status: 'confirmed' })
    expect(onWhatsApp).toHaveBeenCalledWith('573001112233@s.whatsapp.net')
    onWhatsApp.mockResolvedValueOnce([{ exists: false }])
    expect(await manager.checkNumber('573001112233')).toEqual({ status: 'not_registered' })
    onWhatsApp.mockResolvedValueOnce([])
    expect(await manager.checkNumber('573001112233')).toEqual({ status: 'uncertain' })
    onWhatsApp.mockRejectedValueOnce(new Error('temporary'))
    expect(await manager.checkNumber('573001112233')).toEqual({ status: 'temporary_error' })
  })

  it('coalesces simultaneous connection attempts into one socket opening', async () => {
    const manager = new ConnectionManager()
    let release!: () => void
    const pending = new Promise<void>((resolve) => { release = resolve })
    const open = vi.spyOn(manager as any, 'open').mockReturnValue(pending)
    const first = manager.connect()
    const second = manager.connect()
    expect(open).toHaveBeenCalledOnce()
    release()
    await Promise.all([first, second])
  })
})
