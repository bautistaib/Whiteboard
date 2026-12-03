# Whiteboard TTRPG — Especificación (MVP)

## Objetivo

Whiteboard colaborativo en tiempo real para sesiones de TTRPG por Discord, self-hosted por el DM vía Docker. Reemplaza whiteboards gratuitos efímeros: todo persiste, hay grilla para combate, tokens reutilizables y mapas de fondo. **No es un clon de Roll20**: es un whiteboard libre con superpoderes, no un motor de reglas.

## Roles

- **DM (host):** crea campañas y escenas, edita todo, mueve cualquier objeto, gestiona la biblioteca de assets.
- **Jugador (3–6 por sesión):** dibuja, mueve tokens (los propios siempre; opcionalmente cualquiera — configurable por el DM), sube imágenes a la biblioteca.

El DM puede delegar permisos individuales por campaña desde el tablero. Reunir a todos en una escena, administrar escenas, configurar mapas y grilla, editar objetos ajenos, administrar recursos de biblioteca, transmitir la cámara, compartir el enlace público y borrar la campaña se conceden por separado. Los cambios se aplican en vivo y se guardan para el navegador del jugador. El DM puede revocar permisos a participantes desconectados. La administración de permisos, la regla general de movimiento de tokens y la configuración de la instalación corresponden al DM.

## Features del MVP

### 1. Campañas y escenas persistentes
- Una **campaña** agrupa escenas y una biblioteca de assets.
- Una **escena** = un canvas: fondo, config de grilla, tokens, dibujos.
- Todo se guarda automáticamente en el server. Cerrar el navegador o reiniciar el server no pierde nada.
- Cada participante elige su escena. Sus pestañas en el mismo navegador y rol comparten la elección, que el servidor recuerda durante la sesión. El DM o quien tenga permiso puede reunir a todos en la escena que está viendo. Esa escena pasa a ser la predeterminada de la campaña y se guarda al reiniciar.

### 2. Canvas colaborativo en tiempo real
- Sincronización por WebSocket: mover un token o dibujar se ve en <200 ms en los demás clientes.
- Pan y zoom independientes por cliente (cada uno mira donde quiere).
- Se puede mover la cámara con el botón derecho incluso al iniciar el arrastre encima de un objeto o área. Un clic derecho sin arrastre abre el menú del objeto editable.
- Cursores de los demás visibles con nombre (útil para "miren acá").
- La barra muestra quién entró a la mesa y cuántos participantes tienen el tablero visible. La lista distingue las pestañas en segundo plano y cuenta las visibles, incluso si una persona abre varias.

### 3. Grilla y combate
- Tipo de grilla por escena: **cuadrada o hexagonal** (hex en ambas orientaciones: flat-top y pointy-top).
- Config: tamaño de celda en px, color, opacidad, on/off.
- **Snap-to-grid** para tokens (toggle global por escena): centro de celda en cuadrada, centro de hex en hexagonal.
- **Herramienta de medición:** click y arrastrar muestra distancia en celdas y en metros (metros por celda configurable, default 1.5 m). En hex, la distancia se calcula como distancia hexagonal (coordenadas axiales), no euclídea.
- Implementación: abstracción `GridSystem` con interfaz común (`snap(point)`, `distance(a, b)`, `render()`), dos implementaciones. La cuadrada se hace primero; la hex entra por la misma interfaz sin tocar el resto del código.

### 4. Tokens
- Biblioteca de assets **por campaña**: se sube la imagen del personaje una vez y queda para siempre.
- Arrastrar desde la biblioteca al canvas crea un token.
- Token: imagen, nombre visible (toggle), tamaño en celdas (1x1, 2x2, etc.), dueño.
- Barra de vida opcional por token, con vida actual entre cero y la máxima. El DM la agrega, la quita, fija el máximo y controla su visibilidad. Una barra oculta solo se muestra al DM. Cuando es visible, todos pueden editar la vida actual independientemente de los permisos de movimiento. El editor permite fijar el valor o sumarle y restarle una cantidad.
- Rotar, redimensionar, eliminar.
- **Personajes con formas (variantes):** varios assets pueden agruparse como un mismo personaje (caso: druida con transformaciones). Cada variante tiene label y tamaño en celdas propio. El token referencia al personaje + su forma activa; click derecho → "cambiar forma" abre una mini-galería y el swap es instantáneo, conservando posición, dueño y badges (el tamaño se adapta al de la variante). En la biblioteca, el personaje aparece como un solo item expandible.

### 5. Fondos / mapas
- Subir imagen como fondo de escena (solo DM).
- El DM ajusta la escala y opacidad del mapa por escena. Puede colocar marcadores vinculados a otras escenas de la campaña. Cualquier participante puede abrir el destino en su propia vista desde el mapa o la lista de marcadores.
- **Calibración de grilla:** el DM ajusta offset y tamaño de celda hasta que la grilla coincida con el mapa (sliders + preview en vivo).
- El fondo queda en su propia capa, no seleccionable por jugadores.

### 6. Dibujo
- El tablero permite pegar capturas e imágenes, copiar imágenes y tokens seleccionados y soltar archivos de imagen en un punto del lienzo.
- Lápiz a mano alzada (color, grosor, opacidad, trazo punteado), resaltador, formas (rectángulo, círculo, línea, flecha, con relleno opcional), texto.
- **Modo avanzado** (opt-in por usuario): estabilizador de trazo, ancho por presión (stylus) o velocidad (mouse), spray, balde de pintura (rasteriza el relleno como objeto `image` en la capa de dibujos), modos de mezcla (multiplicar/pantalla), simetría espejo/cuádruple, cuentagotas (Alt+click), restricciones con Shift.
- Borrador (tamaño propio) y selección/eliminación de objetos propios (el DM borra cualquiera). El borrado parcial es una sola operación de undo (op `batch`).
- Capas fijas, de abajo hacia arriba: **fondo → grilla → dibujos → tokens**.
- Los dibujos persisten con la escena (los que dibujan su personaje pueden guardarlo como asset: "convertir dibujo en token").

### 7. Acceso (lo más simple posible)
- Sin cuentas ni passwords.
- El DM crea la campaña y obtiene dos links: **link de DM** (secreto, rol admin) y **link de jugadores** (para compartir por Discord).
- Al entrar por primera vez, cada uno escribe su nombre; se guarda en localStorage del navegador.
- El rol viene embebido en el token del link. Suficiente para un grupo de amigos; no es un modelo de amenaza serio.

### 8. Calidad de vida en combate
- **Duplicar token** (Ctrl+D / botón): clona el token seleccionado en la celda contigua. Esencial para hordas de enemigos.
- **Multi-select y mover en grupo:** selección por rectángulo o Shift+click; el grupo se mueve junto respetando snap.
- **Badges de estado:** marcadores chicos (color + emoji) apilables sobre un token — veneno, caído, invisible. Sin semántica de reglas, es puro visual.
- **Plantillas de área de efecto:** círculo, cono y línea medidos en celdas, con relleno semitransparente. Se colocan, rotan y eliminan como cualquier objeto.
- **Seguir la cámara de la mesa** sincroniza tu cámara con quien guía la vista en tu escena. Se desactiva al mover la cámara manualmente.
- **Ping** con la rueda del mouse o una pulsación larga en el tablero. La señal aparece unos tres segundos para quienes están en la misma escena y queda fuera de la persistencia y el undo.
- **Undo por usuario (Ctrl+Z):** deshace la última acción *propia*, sin importar qué hicieron los demás en el medio. Ctrl+Shift+Z rehace. Detalle de diseño:
  - El server mantiene una pila de undo **por usuario** (cap ~50): cada operación aplicada guarda su inversa (crear→borrar, borrar→recrear con snapshot, mover→mover de vuelta, editar→props anteriores).
  - Ctrl+Z aplica la inversa más reciente del usuario en su escena visible. Quienes estén en esa escena reciben la operación. Al volver a otra escena se puede continuar su historial dentro del límite compartido por usuario.
  - Best-effort ante conflictos: si el objeto ya no existe (otro lo borró), ese item se descarta y se deshace el anterior; si otro lo modificó después, la inversa pisa con last-writer-wins. Semántica simple y predecible, sin transformación de operaciones.

### 9. Dados integrados (ampliación de scope)

- DM y jugadores pueden hacer tiradas públicas desde un panel integrado al whiteboard, con dados rápidos d4/d6/d8/d10/d12/d20/d100 y fórmulas de sumas/restas de dados y modificadores (`1d20+5`, `2d6+1d4-2`).
- `khN` / `klN` conserva los N dados mayores/menores; accesos rápidos de ventaja/desventaja (`2d20kh1` / `2d20kl1`). No aplica reglas de ningún sistema.
- El servidor valida la fórmula y genera todos los resultados aleatorios; transmite autor, etiqueta opcional y fórmula normalizada a los destinatarios de cada tirada. En tiradas públicas incluye total y desglose con dados descartados. El cliente nunca calcula resultados ni encola tiradas sin conexión.
- **Modo pantalla:** disponible para DM y jugadores, solo quien tira ve las caras, el total y el desglose. Los demás (incluido el DM si no tiró) ven la misma animación con caras sin números y `??` como total, también en el historial. El servidor filtra valores, subtotales y descartados por `clientId` antes de enviar resultados o snapshots; reconectar y cambiar de escena conserva esa visibilidad. La fórmula y etiqueta siguen siendo públicas. La selección aplica a dados rápidos, fórmulas, ventaja/desventaja y repeticiones.
- **Modo privado.** DM y jugadores pueden tirar solo para sí. La animación, el sonido, la etiqueta, la fórmula y el historial privado llegan exclusivamente a quien tiró. Cada navegador controla su sonido desde la barra superior y recuerda el volumen y el silencio.
- Toda la mesa ve las tiradas compartidas en 3D, aunque el panel esté cerrado. Movimientos reproducibles a partir del ID de tirada y tiempo del servidor; las caras finales siempre corresponden a los valores recibidos. d4/d6/d8/d10/d12/d20 con geometría propia; d100 como decenas + unidades (00 y 0 = 100); dados especiales como fichas 3D rotuladas. Los descartados quedan grises. Respetar movimiento reducido; si no hay render 3D, mostrar el resultado textual. Los snapshots no vuelven a animar el historial.
- **Tiradas simultáneas:** cada tirada tiene su bandeja con nombre, resultado y color del jugador; los dados usan ese mismo color. El servidor asigna un color por `clientId` dentro de la campaña y lo conserva en memoria al renombrar o reconectar. Cada animación dura ~4 s y empieza sin esperar a las otras; agregar una tirada no reinicia las existentes y cada una desaparece a su tiempo. Hasta 8 vistas concurrentes; una ráfaga conserva las 8 más recientes y todo resultado sigue disponible en el historial, identificado por nombre y color.
- Historial acotado a las últimas 50 tiradas visibles de cada participante **por campaña, solo en memoria**, compartido entre escenas y reenviado en snapshots al conectar/reconectar. Se pierde al reiniciar el servidor. No crea tablas ni objetos de escena y no participa del undo/redo.
- Límites: 200 caracteres, 20 términos, 100 dados en total, 2–1000 caras por dado y modificadores de hasta 100000 por término; etiquetas de hasta 80 caracteres. La fórmula debe incluir al menos un dado.

## Fuera del MVP (backlog v2)

- Fog of war (revelado progresivo por el DM) — **confirmado para v2**
- Auras: radio configurable alrededor de un token (antorcha, aura), se mueve con él
- Marcador de turno: highlight de "le toca a este" que el DM pasa a mano (no es tracker de iniciativa)
- Notas adhesivas con visibilidad (visible/oculta para jugadores) — embrión de la capa oculta del DM
- Export de escena a PNG (para el recap post-sesión en Discord)
- Tracker de iniciativa
- Export/import de campaña (un .zip con el SQLite + assets)
- Capa oculta del DM (preparar cosas sin que se vean)
- Integración con el bot de Discord existente

**No-goals permanentes:** fichas de personaje, motor de reglas, chat, audio/video (todo eso ya lo resuelve Discord o queda fuera de alcance).

## Arquitectura

### Stack
- **Backend:** Python 3.12, FastAPI, WebSockets nativos de Starlette.
- **Persistencia:** SQLite (WAL mode) + imágenes en disco bajo `/data`. Cero servicios externos.
- **Frontend:** React + TypeScript + Konva (react-konva) para el canvas. Vite como bundler.
- **Un solo contenedor:** el backend sirve el frontend buildeado como estáticos. Menos piezas = menos debugging para el DM.

### Modelo de sincronización
- **Estado autoritativo en el servidor.** Los clientes identifican la escena de origen en las operaciones del tablero. El servidor valida la vista del emisor, aplica la operación y transmite el cambio a quienes comparten esa escena. Presencia, dados y biblioteca mantienen su alcance por campaña y sus permisos de visibilidad.
- **Optimistic updates** solo para el drag propio (fluidez); el resto espera confirmación del server.
- Al conectar o reconectar, el cliente recibe un **snapshot completo** de su escena. Si su elección ya no existe o el servidor se reinició, recibe el tablero predeterminado de la campaña.
- Throttle de eventos de drag (~30 Hz) con posición final garantizada al soltar.
- Los trazos se mandan **al soltar** (un op por trazo; no hay streaming en progreso). Existe una op compuesta `batch` (1–16 sub-ops, atómica, una sola entrada de undo) para borrado parcial y simetría. Límite de 256 KB por payload.

### Modelo de datos (SQLite)
```
campaigns(id, name, dm_token, player_token, created_at)
scenes(id, campaign_id, name, background_asset_id, grid_config_json, is_active, sort_order)
assets(id, campaign_id, filename, kind[token|map|other|fill], uploaded_by, created_at)
characters(id, campaign_id, name)
character_variants(id, character_id, asset_id, label, size_cells, sort_order)
objects(id, scene_id, type[token|path|shape|text|aoe|group|image], z_index, owner, data_json, updated_at)
```
- Un token con formas guarda `character_id` + `active_variant_id` en su `data_json`.
- Un token con barra de vida guarda `health: {current, max, visible}` en su `data_json`.
- Un `group` es un dibujo compuesto: su `data_json` guarda `parts` (lista de {type, data} de paths/shapes/textos con coords relativas al origen del grupo). Se crea con "Fusionar selección".
- Las pilas de undo viven solo en memoria (se pierden al reiniciar el server — aceptable).
- `data_json` guarda geometría y props específicas por tipo. Flexible y suficiente a esta escala.
- Persistencia write-through con debounce (~1 s) desde el estado en memoria.

### Uploads
- Límite 10 MB por imagen; recompresión server-side a WebP (mapas y rellenos del balde máx. 4096 px de lado, tokens máx. 512 px). Los rellenos (`kind=fill`) no se listan como mapas en la biblioteca.
- Servidas con cache headers agresivos (son inmutables).

## Deploy (experiencia del DM)

Publicar la imagen en GHCR (`ghcr.io/<user>/ttrpg-board`). El DM **nunca buildea**: Bauti buildea y pushea, el DM solo baja.

Instrucciones completas para el DM (van en el README):
1. Instalar Docker Desktop (link).
2. Descargar `docker-compose.yml` (un archivo, un servicio, volumen `./data`, `restart: unless-stopped`).
3. `docker compose up -d`
4. Abrir `http://localhost:8000`, crear campaña, compartir el link de jugadores.
5. Actualizar: `docker compose pull && docker compose up -d`
6. Backup: copiar la carpeta `data`.

### Exposición a internet: Cloudflare quick tunnel (decidido)
El server corre en la PC del DM; los jugadores acceden por un **quick tunnel de Cloudflare** (gratis, sin cuenta, URL `*.trycloudflare.com` que cambia en cada arranque — aceptado).

**Integrado en la imagen para que el DM no corra nada extra:**
- El binario `cloudflared` va incluido en la imagen Docker.
- Al arrancar, el backend lanza `cloudflared tunnel --url http://localhost:8000` como subproceso, parsea la URL pública de su salida (línea con `https://….trycloudflare.com`) y la guarda en estado.
- La UI local del DM (`http://localhost:8000`) muestra un banner: **"Link para compartir con la mesa: https://….trycloudflare.com/j/<player_token>"** con botón de copiar. El DM lo pega en Discord y listo.
- Si el túnel se cae, el backend lo relanza y la UI actualiza el link (los jugadores tendrían que reabrir — aceptable).
- Variable de entorno `TUNNEL=off` para desactivarlo (desarrollo local).

Caveats asumidos: quick tunnels no tienen SLA (para una mesa de amigos, irrelevante) y la URL rotativa hace de password de facto junto con el token de jugador en el path.

## Criterios de aceptación del MVP

1. El DM levanta el server con las instrucciones del README sin intervención de Bauti.
2. 5 clientes simultáneos mueven tokens sin lag perceptible ni desync.
3. Reiniciar el contenedor a mitad de sesión: al reconectar, todo está exactamente igual.
4. Un jugador sube la imagen de su personaje una vez y la reutiliza en la sesión siguiente sin re-subirla.
5. El DM sube un mapa, calibra la grilla y los tokens snapean correctamente sobre él.
6. Un jugador que dibuja su personaje lo convierte en token y lo reutiliza después.

## Orden de implementación sugerido (para Cursor)

1. Esqueleto: FastAPI + SQLite + servir frontend estático + Dockerfile.
2. Campañas/escenas + links de acceso por token.
3. Canvas Konva con pan/zoom + sync WS de un tipo de objeto (shapes).
4. Grilla cuadrada + snap + medición, detrás de la abstracción `GridSystem`.
5. Assets: upload, biblioteca, tokens desde biblioteca, personajes con formas.
6. Fondos + calibración de grilla.
7. Dibujo a mano alzada + texto + dibujo→token.
8. Grilla hexagonal (segunda implementación de `GridSystem`: snap, distancia axial, render, calibración).
9. QoL de combate: duplicar, multi-select, badges, plantillas de AoE, "seguir al DM", ping.
10. Undo/redo por usuario (pilas server-side con inversas).
11. Robustez: reconexión, throttle, persistencia con debounce, límites de upload.
12. Integración de cloudflared: subproceso, parseo de URL, banner con link copiable en la UI del DM.
13. Compose + README para el DM + publicación en GHCR.
