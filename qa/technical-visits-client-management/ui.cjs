const { chromium } = require('/tools/node_modules/playwright')
const assert = require('node:assert/strict')

async function run() {
  const browser = await chromium.launch({ args: ['--no-sandbox'] })
  try {
    for (const viewport of [{ width: 1280, height: 900 }, { width: 390, height: 844 }]) {
      const page = await browser.newPage({ viewport })
      await page.addInitScript(() => localStorage.setItem('token', 'mock.' + btoa(JSON.stringify({ exp: Math.floor(Date.now() / 1000) + 3600 })) + '.mock'))
      const client = { id: 2, nombre: 'Cliente de prueba', identificacion: '123456789', telefono: '3001234567', correo: 'qa@example.test', direccion: 'Calle 10', ciudad: 'Bogotá', barrio: 'Centro', direcciones: [{ id: 8, direccion: 'Carrera 20', ciudad: 'Bogotá', barrio: 'Norte' }] }
      const visit = { id: 1, numero_tarea: '1000', estado: 'finalizada', estado_display: 'Finalizada', tipo_tarea: 'revision_periodica', tipo_tarea_display: 'Revisión periódica', cliente_nombre: client.nombre, cliente_direccion: client.direccion, fecha: '2026-12-23', hora: '09:00:00', cliente: client, evidencias: [], tecnico: null, tiene_reporte: true, cambios_estado: [], valor_visita: null }
      let sent = false
      await page.route('**/*', route => {
        const url = new URL(route.request().url())
        if (url.hostname !== 'localhost') return route.abort()
        if (!url.pathname.startsWith('/api/')) return route.continue()
        const p = url.pathname
        if (p === '/api/user/perfil') return route.fulfill({ json: { id: 1, tipo_usuario: 4, estado: 1, nombre_completo: 'Admin QA' } })
        if (p.endsWith('/clientes/')) return route.fulfill({ json: { next: null, results: [client] } })
        if (p.endsWith('/clientes/buscar/')) return route.fulfill({ json: [client] })
        if (p.endsWith('/clientes/2/historial/')) return route.fulfill({ json: { next: null, results: [{ id: 1, numero_tarea: '1000', fecha: visit.fecha, estado: visit.estado }] } })
        if (p.endsWith('/visits/1/estado/')) {
          assert.deepEqual(route.request().postDataJSON(), { estado: 'reabierta', motivo: 'Corregir informe' })
          sent = true
          return route.fulfill({ json: { ...visit, estado: 'reabierta', estado_display: 'Reabierta', cambios_estado: [{ id: 1, usuario: 1, anterior: 'finalizada', nuevo: 'reabierta', motivo: 'Corregir informe', cambiado_en: '2026-12-23T12:00:00Z', informe_disponible: true }] } })
        }
        if (p.endsWith('/visits/1/')) return route.fulfill({ json: visit })
        if (p.endsWith('/visits/')) return route.fulfill({ json: [visit] })
        return route.fulfill({ json: [] })
      })
      await page.goto('http://localhost:3001/admin/visitas')
      await page.getByRole('button', { name: 'Clientes', exact: true }).click()
      await page.getByRole('button', { name: /Cliente de prueba.*3001234567/ }).click()
      await page.getByText('Direcciones registradas', { exact: true }).waitFor()
      await page.getByText('Historial de visitas', { exact: true }).waitFor()
      await page.screenshot({ path: '/evidence/clientes-' + viewport.width + '.png' })
      await page.getByRole('button', { name: 'Agendar visita' }).click()
      await page.getByLabel('Dirección registrada').selectOption('8')
      assert((await page.locator('textarea').evaluateAll(nodes => nodes.map(node => node.value))).includes('Carrera 20'))
      await page.keyboard.press('Escape')
      await page.getByRole('button', { name: 'Ver detalle' }).click()
      await page.getByLabel('Nuevo estado').selectOption('reabierta')
      await page.getByPlaceholder('Motivo del cambio').fill('Corregir informe')
      await page.getByRole('button', { name: 'Reabrir visita' }).click()
      await page.getByRole('button', { name: 'Informe anterior' }).waitFor()
      assert(sent)
      await page.screenshot({ path: '/evidence/reapertura-' + viewport.width + '.png' })
      await page.close()
      console.log('PASS viewport ' + viewport.width)
    }
  } finally { await browser.close() }
}
run().catch(error => { console.error(error); process.exitCode = 1 })
