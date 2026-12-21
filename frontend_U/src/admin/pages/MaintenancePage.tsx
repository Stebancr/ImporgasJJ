import { useCallback, useEffect, useState } from 'react'
import api from '@/admin/services/admin_api'
import {
  visitsService,
  type Tecnico,
  type TipoVisita,
} from '@/admin/services/admin_visits'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Label } from '@/components/ui/label'
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogFooter,
} from '@/components/ui/dialog'

interface Equipment {
  id: number
  installation_visit: number
  cliente: string
  telefono: string
  equipo: string
  brand: string
  reference: string
  serial_number: string
  installed_on: string
  last_maintenance_on: string | null
  next_maintenance_on: string
  maintenance_interval_years: number
  active: boolean
  reminders_enabled: boolean
  consent_valid: boolean
  status: string
  sent_at: string | null
  last_attempt: string | null
  last_message: string | null
  error: string
  history: { id: number; numero_tarea: string; fecha: string; estado: string }[]
}
const statusLabel: Record<string, string> = {
  pending: 'Pendiente',
  waiting: 'En espera',
  processing: 'En proceso',
  sent: 'Aceptado por WhatsApp',
  failed: 'Fallido',
  uncertain: 'Entrega incierta',
  cancelled: 'Cancelado',
}
const filters = [
  ['', 'Todos'],
  ['upcoming', 'Próximos'],
  ['overdue', 'Vencidos'],
  ['completed', 'Completados'],
  ['sent', 'Enviados'],
  ['pending', 'Pendientes'],
  ['failed', 'Fallidos'],
  ['active', 'Activos'],
]
const fieldClass = 'w-full rounded-md border bg-background p-2 text-sm'

export default function MaintenancePage() {
  const [rows, setRows] = useState<Equipment[]>([])
  const [filter, setFilter] = useState('')
  const [offset, setOffset] = useState(0)
  const [count, setCount] = useState(0)
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [selected, setSelected] = useState<Equipment | null>(null)
  const [mode, setMode] = useState<'detail' | 'schedule'>('detail')
  const [installation, setInstallation] = useState(false)
  const [technicians, setTechnicians] = useState<Tecnico[]>([])
  const [types, setTypes] = useState<TipoVisita[]>([])
  const [schedule, setSchedule] = useState({
    fecha: '',
    hora: '09:00',
    tipo_tarea: '',
    tecnico_id: '',
    whatsapp_consent_source: '',
  })
  const [source, setSource] = useState('')
  const load = useCallback(async () => {
    setLoading(true)
    setError('')
    try {
      const { data } = await api.get<{ results: Equipment[]; count: number }>(
        '/visits/mantenimientos/',
        { params: { filter, offset, limit: 25 } },
      )
      setRows(data.results)
      setCount(data.count)
    } catch {
      setError('No se pudo consultar los mantenimientos.')
    } finally {
      setLoading(false)
    }
  }, [filter, offset])
  useEffect(() => {
    void load()
  }, [load])
  const doAction = async (
    action: string,
    extra: Record<string, unknown> = {},
  ) => {
    if (!selected || busy) return
    setBusy(true)
    setError('')
    try {
      const { data } = await api.post(
        `/visits/mantenimientos/${selected.id}/`,
        { action, ...extra },
      )
      if (action === 'open_conversation') {
        window.location.assign(`/admin/chat?session=${data.session_id}`)
        return
      }
      if (action === 'schedule' || action === 'schedule_installation') {
        setSelected(null)
        await load()
        return
      }
      setSelected(data as Equipment)
      await load()
    } catch {
      setError(
        'No fue posible completar la acción. Revisa los datos y el estado del equipo.',
      )
    } finally {
      setBusy(false)
    }
  }
  const save = async () => {
    if (!selected || busy) return
    setBusy(true)
    setError('')
    try {
      const { data } = await api.patch<Equipment>(
        `/visits/mantenimientos/${selected.id}/`,
        {
          brand: selected.brand,
          reference: selected.reference,
          serial_number: selected.serial_number,
          next_maintenance_on: selected.next_maintenance_on,
          maintenance_interval_years: selected.maintenance_interval_years,
          active: selected.active,
        },
      )
      setSelected(data)
      await load()
    } catch {
      setError('Revisa la fecha y el intervalo de mantenimiento.')
    } finally {
      setBusy(false)
    }
  }
  const openSchedule = async (install = false) => {
    setInstallation(install)
    setMode('schedule')
    setBusy(true)
    try {
      const [team, kinds] = await Promise.all([
        visitsService.getTecnicos(),
        visitsService.getTipos(),
      ])
      setTechnicians(team)
      setTypes(
        kinds.filter(
          (t) =>
            t.activo &&
            (install
              ? t.codigo.startsWith('instalacion_')
              : t.codigo.startsWith('mantenimiento_') ||
                t.codigo === 'revision_periodica'),
        ),
      )
      setSchedule({
        fecha: '',
        hora: '09:00',
        tipo_tarea: '',
        tecnico_id: '',
        whatsapp_consent_source: '',
      })
    } catch {
      setError('No se pudieron consultar técnicos o tipos de servicio.')
    } finally {
      setBusy(false)
    }
  }
  return (
    <div className="space-y-4 p-4 md:p-6">
      <header className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold">Mantenimientos programados</h1>
          <p className="text-sm text-muted-foreground">
            Equipos instalados, próximos servicios y recordatorios de WhatsApp.
          </p>
        </div>
        <Button
          variant="outline"
          onClick={() => void load()}
          disabled={loading}
        >
          Actualizar
        </Button>
      </header>
      <Label htmlFor="maintenance-filter">Filtrar equipos</Label>
      <select
        id="maintenance-filter"
        className={fieldClass}
        value={filter}
        onChange={(e) => {
          setFilter(e.target.value)
          setOffset(0)
        }}
      >
        {filters.map(([value, label]) => (
          <option key={value} value={value}>
            {label}
          </option>
        ))}
      </select>
      {error && !selected && (
        <p role="alert" className="text-red-600">
          {error}
        </p>
      )}
      {loading ? (
        <p role="status">Cargando mantenimientos…</p>
      ) : rows.length === 0 ? (
        <p>No hay equipos para este filtro.</p>
      ) : (
        <div className="grid gap-3 lg:grid-cols-2">
          {rows.map((row) => (
            <Card key={row.id}>
              <CardHeader>
                <CardTitle>
                  {row.equipo} · {row.cliente}
                </CardTitle>
                <p className="text-sm text-muted-foreground">
                  {row.telefono} · {row.active ? 'Activo' : 'Retirado'}
                </p>
              </CardHeader>
              <CardContent className="space-y-2">
                <dl className="grid grid-cols-2 gap-1 text-sm">
                  <dt>Instalación</dt>
                  <dd>{row.installed_on}</dd>
                  <dt>Último mantenimiento</dt>
                  <dd>{row.last_maintenance_on || 'Pendiente'}</dd>
                  <dt>Próximo mantenimiento</dt>
                  <dd className="font-semibold">{row.next_maintenance_on}</dd>
                  <dt>Recordatorio</dt>
                  <dd>{statusLabel[row.status] || row.status}</dd>
                  <dt>Último envío</dt>
                  <dd>
                    {row.sent_at
                      ? new Date(row.sent_at).toLocaleString('es-CO')
                      : 'Pendiente'}
                  </dd>
                </dl>
                {row.error && (
                  <p className="text-sm text-amber-700">{row.error}</p>
                )}
                <Button
                  variant="outline"
                  onClick={() => {
                    setSelected(row)
                    setMode('detail')
                    setSource('')
                    setError('')
                  }}
                >
                  Gestionar equipo
                </Button>
              </CardContent>
            </Card>
          ))}
        </div>
      )}
      <div className="flex items-center justify-between">
        <Button
          variant="outline"
          disabled={!offset || loading}
          onClick={() => setOffset(Math.max(0, offset - 25))}
        >
          Anterior
        </Button>
        <span className="text-sm">{count} equipos</span>
        <Button
          variant="outline"
          disabled={offset + 25 >= count || loading}
          onClick={() => setOffset(offset + 25)}
        >
          Siguiente
        </Button>
      </div>
      <Dialog
        open={!!selected}
        onOpenChange={(open) => {
          if (!open && !busy) setSelected(null)
        }}
      >
        <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-xl">
          <DialogHeader>
            <DialogTitle>
              {mode === 'schedule'
                ? installation
                  ? 'Agendar otra instalación'
                  : 'Agendar mantenimiento'
                : 'Gestionar equipo'}
            </DialogTitle>
          </DialogHeader>
          {selected && (
            <div className="space-y-3">
              <p className="font-medium">
                {selected.equipo} · {selected.cliente}
              </p>
              {error && (
                <p role="alert" className="text-red-600">
                  {error}
                </p>
              )}
              {mode === 'schedule' ? (
                <>
                  <Label htmlFor="schedule-date">Fecha</Label>
                  <Input
                    id="schedule-date"
                    type="date"
                    value={schedule.fecha}
                    onChange={(e) =>
                      setSchedule((s) => ({ ...s, fecha: e.target.value }))
                    }
                  />
                  <Label htmlFor="schedule-time">Hora</Label>
                  <Input
                    id="schedule-time"
                    type="time"
                    value={schedule.hora}
                    onChange={(e) =>
                      setSchedule((s) => ({ ...s, hora: e.target.value }))
                    }
                  />
                  <Label htmlFor="schedule-kind">Servicio</Label>
                  <select
                    id="schedule-kind"
                    className={fieldClass}
                    value={schedule.tipo_tarea}
                    onChange={(e) =>
                      setSchedule((s) => ({ ...s, tipo_tarea: e.target.value }))
                    }
                  >
                    <option value="">Selecciona</option>
                    {types.map((t) => (
                      <option key={t.codigo} value={t.codigo}>
                        {t.nombre}
                      </option>
                    ))}
                  </select>
                  <Label htmlFor="schedule-tech">Técnico</Label>
                  <select
                    id="schedule-tech"
                    className={fieldClass}
                    value={schedule.tecnico_id}
                    onChange={(e) =>
                      setSchedule((s) => ({ ...s, tecnico_id: e.target.value }))
                    }
                  >
                    <option value="">Pendiente de asignación</option>
                    {technicians.map((t) => (
                      <option key={t.id} value={t.id}>
                        {t.nombre_completo || t.usuario}
                      </option>
                    ))}
                  </select>
                  <Label htmlFor="schedule-consent">
                    Evidencia de autorización para la visita (opcional)
                  </Label>
                  <Input
                    id="schedule-consent"
                    maxLength={200}
                    value={schedule.whatsapp_consent_source}
                    onChange={(e) =>
                      setSchedule((s) => ({
                        ...s,
                        whatsapp_consent_source: e.target.value,
                      }))
                    }
                  />
                  <DialogFooter>
                    <Button
                      variant="outline"
                      disabled={busy}
                      onClick={() => setMode('detail')}
                    >
                      Volver
                    </Button>
                    <Button
                      disabled={
                        busy ||
                        !schedule.fecha ||
                        !schedule.hora ||
                        !schedule.tipo_tarea
                      }
                      onClick={() =>
                        void doAction(
                          installation ? 'schedule_installation' : 'schedule',
                          {
                            ...schedule,
                            tecnico_id: schedule.tecnico_id
                              ? Number(schedule.tecnico_id)
                              : null,
                          },
                        )
                      }
                    >
                      {busy ? 'Guardando…' : 'Agendar'}
                    </Button>
                  </DialogFooter>
                </>
              ) : (
                <>
                  <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                    {(
                      [
                        ['brand', 'Marca'],
                        ['reference', 'Modelo'],
                        ['serial_number', 'Número de serie'],
                      ] as const
                    ).map(([key, label]) => (
                      <div key={key}>
                        <Label htmlFor={key}>{label}</Label>
                        <Input
                          id={key}
                          maxLength={100}
                          value={selected[key]}
                          onChange={(e) =>
                            setSelected({ ...selected, [key]: e.target.value })
                          }
                        />
                      </div>
                    ))}
                    <div>
                      <Label htmlFor="next-date">Próxima fecha</Label>
                      <Input
                        id="next-date"
                        type="date"
                        value={selected.next_maintenance_on}
                        onChange={(e) =>
                          setSelected({
                            ...selected,
                            next_maintenance_on: e.target.value,
                          })
                        }
                      />
                    </div>
                    <div>
                      <Label htmlFor="interval">Intervalo (años)</Label>
                      <Input
                        id="interval"
                        type="number"
                        min={1}
                        max={10}
                        value={selected.maintenance_interval_years}
                        onChange={(e) =>
                          setSelected({
                            ...selected,
                            maintenance_interval_years: Number(e.target.value),
                          })
                        }
                      />
                    </div>
                    <label className="flex items-center gap-2">
                      <input
                        type="checkbox"
                        checked={selected.active}
                        onChange={(e) =>
                          setSelected({ ...selected, active: e.target.checked })
                        }
                      />
                      Equipo activo
                    </label>
                  </div>
                  <Button
                    disabled={
                      busy ||
                      !selected.next_maintenance_on ||
                      selected.maintenance_interval_years < 1 ||
                      selected.maintenance_interval_years > 10
                    }
                    onClick={() => void save()}
                  >
                    Guardar equipo
                  </Button>
                  <p>
                    Autorización de recordatorios:{' '}
                    {selected.consent_valid && selected.reminders_enabled
                      ? 'Activa'
                      : 'Pendiente o suspendida'}
                  </p>
                  <Label htmlFor="maintenance-consent">
                    Evidencia de autorización
                  </Label>
                  <Input
                    id="maintenance-consent"
                    maxLength={200}
                    value={source}
                    onChange={(e) => setSource(e.target.value)}
                  />
                  <div className="flex flex-wrap gap-2">
                    <Button
                      disabled={busy || !source.trim() || !selected.active}
                      onClick={() => void doAction('authorize', { source })}
                    >
                      Autorizar / reactivar
                    </Button>
                    <Button
                      variant="outline"
                      disabled={busy || !selected.reminders_enabled}
                      onClick={() => void doAction('suspend')}
                    >
                      Suspender
                    </Button>
                    <Button
                      variant="outline"
                      disabled={
                        busy ||
                        !selected.active ||
                        !['pending', 'waiting', 'failed'].includes(
                          selected.status,
                        )
                      }
                      onClick={() => void doAction('retry')}
                    >
                      Reintentar envío
                    </Button>
                    <Button
                      variant="outline"
                      disabled={
                        busy ||
                        !selected.active ||
                        selected.status !== 'sent' ||
                        !selected.consent_valid
                      }
                      onClick={() => {
                        if (
                          window.confirm(
                            '¿Reenviar el recordatorio de mantenimiento?',
                          )
                        )
                          void doAction('resend', {
                            confirm: true,
                            request_id: crypto.randomUUID(),
                          })
                      }}
                    >
                      Reenviar con confirmación
                    </Button>
                    <Button
                      variant="outline"
                      disabled={busy}
                      onClick={() => void doAction('open_conversation')}
                    >
                      Abrir conversación
                    </Button>
                    <Button
                      disabled={busy || !selected.active}
                      onClick={() => void openSchedule()}
                    >
                      Agendar mantenimiento
                    </Button>
                    <Button
                      variant="outline"
                      disabled={busy}
                      onClick={() => void openSchedule(true)}
                    >
                      Agendar otra instalación
                    </Button>
                  </div>
                  <h3 className="font-semibold">Último mensaje</h3>
                  <p className="whitespace-pre-wrap break-words text-sm">
                    {selected.last_message || 'Sin mensaje registrado'}
                  </p>
                  {selected.last_attempt && (
                    <p className="text-sm">
                      Último intento:{' '}
                      {new Date(selected.last_attempt).toLocaleString('es-CO')}
                    </p>
                  )}
                  <h3 className="font-semibold">Historial de visitas</h3>
                  <p className="text-sm">
                    Instalación: #{selected.installation_visit}
                  </p>
                  {selected.history.length ? (
                    <ul className="text-sm space-y-1">
                      {selected.history.map((v) => (
                        <li key={v.id}>
                          #{v.numero_tarea} · {v.fecha} · {v.estado}
                        </li>
                      ))}
                    </ul>
                  ) : (
                    <p className="text-sm text-muted-foreground">
                      Aún no hay mantenimientos registrados.
                    </p>
                  )}
                </>
              )}
            </div>
          )}
        </DialogContent>
      </Dialog>
    </div>
  )
}
