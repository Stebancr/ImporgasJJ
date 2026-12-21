const { chromium } = require('playwright');
const assert = require('node:assert/strict');
const path = require('node:path');

const equipment = {
  id: 1, installation_visit: 10, cliente: 'Cliente ficticio', telefono: '3000000000', equipo: 'Calentador',
  brand: 'Marca de prueba', reference: 'Modelo de prueba', serial_number: '', address: 'Calle ficticia',
  installed_on: '2024-02-29', last_maintenance_on: null, next_maintenance_on: '2025-02-28', maintenance_interval_years: 1,
  active: true, reminders_enabled: false, consent_valid: false, status: 'waiting', sent_at: null, last_attempt: null,
  last_message: null, error: 'Autorización pendiente.', history: [],
};
(async () => {
  const browser = await chromium.launch({ headless: true });
  for (const width of [1440, 768, 390]) {
    const page = await browser.newPage({ viewport: { width, height: 900 } });
    const fakeToken = `e30.${Buffer.from(JSON.stringify({ exp: Math.floor(Date.now()/1000)+3600 })).toString('base64url')}.fake`;
    await page.addInitScript(token => localStorage.setItem('token', token), fakeToken);
    let row = { ...equipment };
    let scheduled = 0;
    await page.route('**/api/**', async route => {
      const url = new URL(route.request().url());
      const method = route.request().method();
      const json = data => route.fulfill({ json: data });
      if (url.pathname.includes('/user/perfil')) return json({ id: 1, nombre_completo: 'Administrador QA', tipo_usuario: 4, estado: 1 });
      if (url.pathname.endsWith('/visits/mantenimientos/')) return json({ count: 1, results: [row] });
      if (url.pathname.endsWith('/visits/tecnicos/')) return json([{ id: 2, nombre_completo: 'Técnico QA', usuario: 'qa' }]);
      if (url.pathname.endsWith('/visits/tipos/')) return json([{ id: 1, codigo: 'mantenimiento_calentador', nombre: 'Mantenimiento', activo: true }]);
      if (url.pathname.endsWith('/visits/mantenimientos/1/') && method === 'POST') {
        const action = route.request().postDataJSON().action;
        if (action === 'authorize') { row = { ...row, consent_valid: true, reminders_enabled: true, status: 'pending', error: '' }; return json(row); }
        if (action === 'schedule') { scheduled++; return json({ visit_id: 20, numero_tarea: '1019' }); }
        return json(row);
      }
      if (url.pathname.endsWith('/visits/mantenimientos/1/') && method === 'PATCH') { row = { ...row, ...route.request().postDataJSON() }; return json(row); }
      return json({ count: 0, results: [] });
    });
    await page.goto('http://127.0.0.1:3000/admin/mantenimientos');
    await page.getByRole('heading', { name: 'Mantenimientos programados' }).waitFor();
    await page.getByText('Calentador · Cliente ficticio').waitFor();
    assert.equal(await page.locator('body').evaluate(el => el.scrollWidth <= innerWidth + 1), true, `Horizontal overflow ${width}`);
    await page.screenshot({ path: path.join('/evidence', `maintenance-${width}.png`) });
    await page.getByRole('button', { name: 'Gestionar equipo' }).click();
    await page.getByLabel('Evidencia de autorización', { exact: true }).fill('Autorización ficticia');
    await page.getByRole('button', { name: 'Autorizar / reactivar' }).click();
    await page.getByText('Autorización de recordatorios: Activa').waitFor();
    await page.screenshot({ path: path.join('/evidence', `maintenance-detail-${width}.png`) });
    await page.getByRole('button', { name: 'Agendar mantenimiento' }).click();
    await page.getByLabel('Fecha', { exact: true }).fill('2027-03-15');
    await page.getByLabel('Servicio', { exact: true }).selectOption('mantenimiento_calentador');
    await page.getByRole('button', { name: 'Agendar', exact: true }).click();
    await page.getByRole('dialog').waitFor({ state: 'hidden' });
    assert.equal(scheduled, 1);
    await page.close();
    console.log(`PASS ${width}px list, consent, schedule`);
  }
  await browser.close();
})().catch(error => { console.error(error.message); process.exit(1); });
