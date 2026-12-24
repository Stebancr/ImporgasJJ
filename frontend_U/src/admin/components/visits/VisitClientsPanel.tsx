import { useEffect, useState } from 'react'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { visitsService, type ClienteVisita, type DireccionCliente } from '@/admin/services/admin_visits'

const empty = (): ClienteVisita => ({ nombre: '', identificacion: '', telefono: '', correo: '', direccion: '', ciudad: '', barrio: '', indicaciones_llegada: '', observaciones: '' })
const blankAddress = (): DireccionCliente => ({ direccion: '', ciudad: '', barrio: '', indicaciones_llegada: '' })
const fields = [['nombre','Nombre completo'], ['identificacion','Documento'], ['telefono','Teléfono'], ['correo','Correo'], ['direccion','Dirección principal'], ['ciudad','Ciudad'], ['barrio','Barrio'], ['indicaciones_llegada','Indicaciones'], ['observaciones','Observaciones']] as const
const addressFields = [['direccion','Dirección'], ['ciudad','Ciudad'], ['barrio','Barrio'], ['indicaciones_llegada','Indicaciones']] as const

export default function VisitClientsPanel({ onSchedule }: { onSchedule: (client: ClienteVisita) => void }) {
  const [clients, setClients] = useState<ClienteVisita[]>([])
  const [page, setPage] = useState(1)
  const [hasNext, setHasNext] = useState(false)
  const [term, setTerm] = useState('')
  const [profile, setProfile] = useState<ClienteVisita | null>(null)
  const [address, setAddress] = useState<DireccionCliente | null>(null)
  const [history, setHistory] = useState<Awaited<ReturnType<typeof visitsService.getContactHistory>>>()
  const [historyPage, setHistoryPage] = useState(1)
  const [busy, setBusy] = useState(false)
  const [feedback, setFeedback] = useState('')
  const load = async (next: number) => {
    setBusy(true)
    try { const data = await visitsService.listContacts(next); setClients(data.results); setPage(next); setHasNext(Boolean(data.next)) }
    catch { setFeedback('No pudimos cargar los clientes.') }
    finally { setBusy(false) }
  }
  useEffect(() => { void load(1) }, [])
  useEffect(() => {
    setHistory(undefined)
    if (!profile?.id) return
    let current = true
    visitsService.getContactHistory(profile.id, historyPage).then(value => { if (current) setHistory(value) }).catch(() => { if (current) setFeedback('No pudimos cargar el historial.') })
    return () => { current = false }
  }, [profile?.id, historyPage])
  const select = (client: ClienteVisita) => { setProfile(client); setAddress(null); setHistoryPage(1); setFeedback('') }
  const save = async () => {
    if (!profile) return
    setBusy(true); setFeedback('')
    try {
      const saved = profile.id ? await visitsService.updateContact(profile.id, profile) : await visitsService.createContact(profile)
      setProfile(saved); await load(1); setFeedback('Cliente guardado.')
    } catch { setFeedback('No se pudo guardar. Revisa los datos y posibles coincidencias por documento, teléfono o correo.') }
    finally { setBusy(false) }
  }
  return <div className="space-y-4">
    <div className="flex flex-wrap gap-2">
      <Input className="min-w-0 flex-1" aria-label="Buscar clientes" placeholder="Nombre, documento, teléfono o correo" value={term} onChange={event => setTerm(event.target.value)} />
      <Button disabled={busy || term.trim().length < 2} onClick={async () => {
        setBusy(true); setFeedback('')
        try { setClients(await visitsService.searchContacts(term.trim())); setHasNext(false) } catch { setFeedback('No pudimos buscar clientes.') } finally { setBusy(false) }
      }}>Buscar</Button>
      <Button variant="outline" disabled={busy} onClick={() => { setTerm(''); void load(1) }}>Ver todos</Button>
      <Button variant="outline" onClick={() => select(empty())}>Crear cliente</Button>
    </div>
    <div aria-live="polite" className="text-sm">{busy ? 'Cargando…' : feedback}</div>
    <div className="grid gap-2">{clients.map(client => <Button variant="outline" key={client.id} className="h-auto justify-start whitespace-normal text-left" onClick={() => select(client)}>{client.nombre} · {client.telefono} · {client.identificacion}</Button>)}</div>
    {!busy && !clients.length && <p className="text-sm text-muted-foreground">No hay clientes para mostrar.</p>}
    <div className="flex gap-2"><Button variant="outline" disabled={busy || page === 1} onClick={() => load(page - 1)}>Anterior</Button><Button variant="outline" disabled={busy || !hasNext} onClick={() => load(page + 1)}>Siguiente</Button></div>
    {profile && <div className="space-y-3 rounded-lg border p-3">
      <h3 className="font-medium">{profile.id ? 'Editar cliente' : 'Nuevo cliente'}</h3>
      <div className="grid gap-3 sm:grid-cols-2">{fields.map(([key,label]) => <label key={key} className="text-sm">{label}<Input value={profile[key] ?? ''} onChange={e => setProfile({ ...profile, [key]: e.target.value })} /></label>)}</div>
      <div className="flex flex-wrap gap-2"><Button disabled={busy} onClick={save}>Guardar cliente</Button>{profile.id && <Button variant="outline" onClick={() => onSchedule(profile)}>Agendar visita</Button>}</div>
      {profile.id && <>
        <h3 className="font-medium">Direcciones registradas</h3>
        {profile.direcciones?.map(value => <div key={value.id} className="flex justify-between gap-2 border-b py-2"><span>{value.direccion} · {value.ciudad} · {value.barrio}</span><Button variant="outline" size="sm" onClick={() => setAddress(value)}>Editar</Button></div>)}
        <Button variant="outline" onClick={() => setAddress(blankAddress())}>Agregar dirección</Button>
        {address && <div className="grid gap-2 sm:grid-cols-2">{addressFields.map(([key,label]) => <label key={key} className="text-sm">{label}<Input value={address[key] ?? ''} onChange={e => setAddress({ ...address, [key]: e.target.value })} /></label>)}
          <Button disabled={busy || !address.direccion.trim()} onClick={async () => { setBusy(true); try { await visitsService.saveAddress(profile.id!, address); setProfile(await visitsService.getContact(profile.id!)); setAddress(null); setFeedback('Dirección guardada.') } catch { setFeedback('No pudimos guardar la dirección.') } finally { setBusy(false) } }}>Guardar dirección</Button>
        </div>}
        <h3 className="font-medium">Historial de visitas</h3>
        {history?.results.map(visit => <p className="text-sm" key={visit.id}>#{visit.numero_tarea} · {visit.fecha} · {visit.estado.replace(/_/g, ' ')}</p>)}
        {history && !history.results.length && <p className="text-sm">Sin visitas registradas.</p>}
        <div className="flex gap-2"><Button variant="outline" disabled={historyPage === 1} onClick={() => setHistoryPage(value => value - 1)}>Anterior</Button><Button variant="outline" disabled={!history?.next} onClick={() => setHistoryPage(value => value + 1)}>Siguiente</Button></div>
      </>}
    </div>}
  </div>
}
