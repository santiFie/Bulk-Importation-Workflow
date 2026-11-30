# Worker (`apps/worker`) y cola de jobs

[← Índice](README.md)

El worker es el proceso que ejecuta el **trabajo largo**: hoy un run de diagnóstico y, desde la fase 2, el pipeline de importación. No tiene puertos abiertos ni atiende usuarios. Toma pedidos de una cola guardada en PostgreSQL y escribe el resultado de vuelta en la base.

```
procrastinate --app=apps.worker.main.app worker --concurrency=2
```

## 1. ¿Por qué un proceso aparte?

Si los runs corrieran dentro de la api:

- **Un deploy o reinicio de la api cortaría los runs en curso.** Con un worker aparte, la api se reinicia sin afectarlos.
- **El trabajo pesado** (parsear PDFs, armar SAF, llamar a LLMs) **le quitaría CPU y memoria a la api.** Eso degradaría la respuesta para todos los usuarios.
- **Un crash por memoria** en un archivo corrupto se llevaría puesta la api completa.
- **No se podría escalar** el procesamiento sin escalar también la api.

La comparación completa está en `docs/architecture/backend.md` §4 y en el [ADR 0003](../adr/0003-procrastinate.md).

## 2. Procrastinate en 5 minutos

[Procrastinate](https://procrastinate.readthedocs.io/) es una cola de tareas que usa **PostgreSQL como broker**: no hace falta sumar Redis ni RabbitMQ. Sus tablas viven en el schema `procrastinate` de nuestra base (migración `0002`).

### 2.1 Piezas

| Pieza | Dónde | Qué es |
|---|---|---|
| `queue_app` | `packages/platform/queue.py` | Instancia única de `procrastinate.App`. La importan la api (para encolar) y el worker (para ejecutar). Su connector fija `search_path=procrastinate`. |
| Tarea | `apps/worker/tasks.py` | Función `async` decorada con `@queue_app.task(name=..., queue=...)` |
| Job | tabla `procrastinate.procrastinate_jobs` | Una invocación concreta de una tarea, con sus argumentos en JSON |
| Worker | proceso `worker` | Loop que toma jobs y ejecuta la tarea correspondiente |

### 2.2 Qué pasa por debajo

```mermaid
sequenceDiagram
  autonumber
  participant A as api
  participant J as procrastinate_jobs
  participant W1 as worker (slot 1)
  participant W2 as worker (slot 2)

  A->>J: INSERT job (status=todo, task=diagnostic_run, args JSON, lock="run:<id>")
  J-->>W1: NOTIFY (trigger de la tabla)
  J-->>W2: NOTIFY
  W1->>J: SELECT ... FOR UPDATE SKIP LOCKED → status=doing
  W2->>J: SELECT ... FOR UPDATE SKIP LOCKED → (fila bloqueada, la saltea)
  W1->>W1: ejecuta diagnostic_run(**args)
  W1->>J: status=succeeded (o failed si lanzó una excepción)
```

1. **Encolar** (`defer_async`) es un `INSERT` en `procrastinate_jobs`. Un trigger de la tabla emite un `NOTIFY`.
2. **Despertar sin polling:** los workers están en `LISTEN` y se enteran en milisegundos sin gastar CPU. Además hacen un sondeo de respaldo periódico, por si se perdió una notificación.
3. **Toma atómica:** `FOR UPDATE SKIP LOCKED` garantiza que dos workers (o dos slots del mismo worker) **nunca** tomen el mismo job.
4. **Estados de un job:** `todo` → `doing` → `succeeded` | `failed` | `aborted` (también `cancelled` si se cancela antes de empezar).

### 2.3 Concurrencia y locks

- `--concurrency=2`: cada proceso worker ejecuta hasta 2 jobs a la vez, en el mismo event loop (las tareas son `async`).
  - Para más capacidad: subir la concurrencia o sumar réplicas del servicio `worker`.
  - Las réplicas pueden estar incluso en otra máquina, siempre que lleguen a la misma base.
- **Lock por run:** la api encola con `lock=f"run:{run_id}"`. Procrastinate no ejecuta en paralelo dos jobs con el mismo lock. Esto va a importar en la fase 2, cuando se reanude un run tras un HITL: nunca puede haber dos ejecuciones del mismo thread a la vez.
- **Cola:** las tareas de runs van a la cola `runs` (`RUNS_QUEUE`). El worker de desarrollo escucha todas las colas. Más adelante se pueden separar, por ejemplo con un worker dedicado a importaciones: `worker --queues=runs`.

### 2.4 Reintentos

Por defecto **no hay reintentos automáticos**: si la tarea lanza una excepción, el job queda `failed` y el run queda `failed` con el mensaje.

Si una tarea tiene que reintentar, se declara en la tarea:

```python
@queue_app.task(name="...", queue=RUNS_QUEUE, retry=procrastinate.RetryStrategy(max_attempts=3, wait=10))
```

Solo conviene reintentar cuando la tarea es **idempotente**, es decir, cuando ejecutarla dos veces no duplica efectos (por ejemplo, ítems importados en DSpace).

### 2.5 Apagado

- Ante `SIGINT`/`SIGTERM`, el worker deja de tomar jobs nuevos y espera a que terminen los que están en curso (*graceful shutdown*).
- Si se mata de golpe (`SIGKILL`, OOM), el job queda en `doing`. Procrastinate detecta workers caídos por su *heartbeat* y permite reintentar esos jobs.
- **Limitación actual:** en ese caso el run asociado queda en `running` en nuestra tabla `runs`. La fase 2 suma una tarea periódica que marca como fallidos los runs huérfanos.

En desarrollo el worker corre bajo `watchfiles`, que lo reinicia cuando cambia código en `apps/` o `packages/`. El reinicio corta el job en curso: es solo para desarrollo.

## 3. Contrato de una tarea que ejecuta un run

`apps/worker/tasks.py` documenta y aplica estas reglas. Toda tarea nueva tiene que respetarlas.

1. **El job solo lleva ids** (`run_id`, `user_id`) y parámetros simples. **Nunca** permisos, objetos serializados ni secretos: los argumentos quedan guardados en `procrastinate_jobs`.
2. **Recargar la identidad al empezar.** `load_current_user(session, user_id)` reconstruye el `CurrentUser` con permisos frescos. Si el usuario fue desactivado mientras el job esperaba, el run falla. En la fase 2 ese `CurrentUser` se pasa al grafo por el *runtime context* de LangGraph, nunca por el `State`.
3. **Escribir el estado solo con `packages/platform/runs/service.py`:**
   - `mark_running` al empezar.
   - `append_event` para cada avance.
   - `finish_run` o `fail_run` al terminar.
4. **Una transacción por evento** (`async with session_scope()`): el evento se confirma enseguida y el navegador lo ve en vivo. Si se acumulan eventos en una sola transacción, nadie los ve hasta el final.
5. **Ante una excepción:** marcar el run como fallido (`fail_run`) en una sesión nueva y **relanzar**, para que Procrastinate también marque el job como `failed`.

### Ejemplo: la tarea de diagnóstico

```python
@queue_app.task(name=DIAGNOSTIC_TASK, queue=RUNS_QUEUE)
async def diagnostic_run(run_id: str, user_id: str, steps: int = 5, fail: bool = False) -> None:
    async with session_scope() as session:                 # transacción 1
        run = await runs.get_run(session, uuid.UUID(run_id))
        user = await load_current_user(session, uuid.UUID(user_id))
        if user is None:
            await runs.fail_run(session, run, "El usuario ... ya no está activo.")
            return
        await runs.mark_running(session, run)              # evento status=running

    try:
        for step in range(1, steps + 1):
            await asyncio.sleep(1)
            async with session_scope() as session:         # una transacción por paso
                await runs.append_event(session, run_uuid, RunEventType.PROGRESS, {...})
    except Exception as exc:
        async with session_scope() as session:
            await runs.fail_run(session, run, str(exc))    # run → failed
        raise                                              # job → failed

    async with session_scope() as session:
        await runs.finish_run(session, run, {"steps": steps})  # run → succeeded
```

## 4. Cómo agregar una tarea nueva

1. **Nombre** en `packages/platform/queue.py`, por ejemplo `BULK_IMPORT_TASK = "bulk_import_run"`. La api encola **por nombre** (`queue_app.configure_task(NOMBRE, ...)`), sin importar el módulo de tareas. Así la api no carga dependencias pesadas que solo usa el worker, como el pipeline.
2. **Tarea** en `apps/worker/tasks.py` (o en un módulo nuevo que se agregue a `import_paths` en `queue.py`), siguiendo el contrato de la sección 3.
3. **Flujo de lanzamiento** en `apps/api/flows.py`, siguiendo `launch_diagnostic`:
   1. Crear el run y hacer `commit` **antes** de encolar, así el worker siempre lo encuentra.
   2. Encolar con `lock=f"run:{run.id}"` y `queue=RUNS_QUEUE`.
   3. Si encolar falla, marcar el run como fallido.
4. **Endpoint y vista** que llamen al flujo (ver [api.md](api.md) §5).
5. **Test de integración** de punta a punta en `tests/integration/platform/`.

## 5. Operación y diagnóstico

```bash
# Logs del worker
make platform-logs

# Estado de los jobs
make platform-psql
platform=# SELECT id, task_name, status, queue_name, lock, attempts, scheduled_at
             FROM procrastinate.procrastinate_jobs ORDER BY id DESC LIMIT 20;

# Historial de un job (cuándo se encoló, empezó y terminó)
platform=# SELECT type, at FROM procrastinate.procrastinate_events WHERE job_id = 42 ORDER BY at;

# Workers vivos (heartbeat)
platform=# SELECT * FROM procrastinate.procrastinate_workers;

# Shell interactivo de Procrastinate (listar, reintentar o cancelar jobs)
docker compose -f docker-compose.platform.yml exec worker procrastinate --app=apps.worker.main.app shell
```

| Síntoma | Causa probable | Qué mirar |
|---|---|---|
| El run queda en `queued` para siempre | El worker no está corriendo, o no conoce la tarea | `make platform-logs`; que el nombre en `queue.py` coincida con el de `@queue_app.task` |
| El run queda en `running` y el job en `doing` | El worker se cayó en medio del job | `procrastinate_workers`; reintentar el job desde el shell |
| El job aparece `failed` | La tarea lanzó una excepción | Traceback en los logs del worker; `runs.error` en la base |
| Los eventos llegan todos juntos al final | La tarea escribe varios eventos en una sola transacción | Contrato §3, regla 4 |
