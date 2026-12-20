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
    let qrCommands = 0
    let directRequested = false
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
        json=data.action==='open_conversation' ? {session_id:17,status:'waiting'} : visit
      } else if (url.pathname.endsWith('/crm-chat/sessions/')) {
        directRequested = url.searchParams.get('session_id') === '17'
        json=[{id:17,user_name:'Cliente de prueba',user_cedula:'',status:'waiting',channel:'whatsapp_web',priority:'normal',queue_id:null,contact_id:1,avatar_url:'',external_thread_id:'573000000000@s.whatsapp.net',agent_name:'',unread_by_agent:0,created_at:'2026-12-01',updated_at:'2026-12-01',last_message:null}]
      } else if (url.pathname.endsWith('/messages/')) json={messages:[]}
      else if (url.pathname.endsWith('/whatsapp-web/status/')) json={connection_id:'primary',status:qrCommands ? 'qr_ready':'error',last_error:qrCommands?'':'Se agotaron los intentos de reconexión.',...(qrCommands?{qr_data_url:'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=',qr_expires_at:new Date(Date.now()+30000).toISOString()}: {})}
      else if (url.pathname.endsWith('/whatsapp-web/commands/qr/')) {qrCommands++;json={status:'connecting'}}
      else if (url.pathname.includes('/visits/') || url.pathname.includes('/meta/') || url.pathname.includes('/queues/')) json=[]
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
    await page.getByRole('button',{name:'Abrir conversación de WhatsApp'}).click()
    await page.waitForURL('**/admin/chat?session=17')
    await page.getByText('Cliente de prueba',{exact:true}).filter({visible:true}).first().waitFor()
    assert(directRequested)
    await page.screenshot({path:'/evidence/visit-conversation-'+width+'.png'})
    if (width === 1440) {
      await page.goto('http://localhost:4173/admin/chat/integraciones')
      await page.getByText('Se agotaron los intentos de reconexión.',{exact:true}).waitFor()
      await page.getByRole('button',{name:'Generar nuevo QR'}).click()
      await page.getByAltText('Código QR temporal para vincular WhatsApp Web').waitFor()
      assert.equal(qrCommands,1)
      await page.screenshot({path:'/evidence/qr-recovery-simulated.png'})
    }
    await page.close()
    console.log('PASS '+width)
  }
  await browser.close()
})().catch(error=>{console.error(error);process.exit(1)})
