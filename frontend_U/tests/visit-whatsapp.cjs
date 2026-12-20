const { chromium } = require('playwright')
const assert = require('node:assert/strict')
;(async () => {
  const browser = await chromium.launch()
  for (const width of [1440, 768, 390]) {
    const page = await browser.newPage({ viewport: { width, height: 900 } })
    const errors = []
    page.on('pageerror', error => errors.push(error.message))
    await page.addInitScript(() => localStorage.setItem('token', 'test.' + btoa(JSON.stringify({exp:Math.floor(Date.now()/1000)+3600})) + '.synthetic'))
    const visit = { id:1, numero_tarea:'QA-001', cliente_nombre:'Cliente de prueba', cliente_direccion:'Dirección de prueba',
      cliente_telefono:'3000000000', cliente:{nombre:'Cliente de prueba',telefono:'3000000000',direccion:'Dirección de prueba'},
      tipo_tarea:'revision', tipo_tarea_display:'Revisión', fecha:'2026-12-01', hora:'10:00', estado:'finalizada',
      estado_display:'Finalizada', valor_visita:null,costo_inicial:null,costo_final:null, tecnico:null, tecnico_nombre:null,
      tiene_reporte:true,evidencias_count:0,evidencias:[], fecha_creacion:'2026-12-01', pdf_disponible:true,
      whatsapp_notificacion_estado:'manual', whatsapp_gateway_status:'connected' }
    let sendCount = 0
    await page.route('**/api/**', async route => {
      const url = new URL(route.request().url())
      let json = {}
      if (url.pathname.endsWith('/user/perfil')) json={id:99,estado:1,tipo_usuario:4,nombre_completo:'Admin QA'}
      else if (url.pathname.endsWith('/visits/')) json=[visit]
      else if (url.pathname.endsWith('/visits/1/')) json=visit
      else if (url.pathname.endsWith('/visits/1/whatsapp/')) {
        const data = route.request().postDataJSON()
        if(data.action==='authorize') visit.whatsapp_authorized_at='2026-12-01T12:00:00Z'
        if(data.action==='send') {sendCount++;visit.whatsapp_notificacion_estado='pendiente'}
        json=visit
      } else if (url.pathname.includes('/visits/')) json=[]
      await route.fulfill({status:200,json})
    })
    await page.goto('http://localhost:4173/admin/visitas')
    await page.getByRole('button',{name:'Ver detalle'}).first().click()
    await page.getByText('Notificación por WhatsApp',{exact:true}).waitFor()
    assert(await page.getByRole('button',{name:'Enviar información y PDF'}).isDisabled())
    page.once('dialog', dialog=>dialog.accept('Autorización ficticia de prueba'))
    await page.getByRole('button',{name:'Registrar autorización'}).click()
    await page.getByText('Autorización: Registrada').waitFor()
    await page.getByRole('button',{name:'Enviar información y PDF'}).click()
    await page.getByText('Estado: pendiente',{exact:true}).waitFor()
    assert(await page.getByRole('button',{name:'Enviar información y PDF'}).isDisabled())
    assert.equal(sendCount,1)
    assert.deepEqual(errors,[])
    await page.screenshot({path:'/evidence/visit-whatsapp-'+width+'.png'})
    await page.close()
    console.log('PASS '+width)
  }
  await browser.close()
})().catch(error=>{console.error(error);process.exit(1)})
