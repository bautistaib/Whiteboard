# Whiteboard TTRPG

Whiteboard colaborativo en tiempo real para sesiones de TTRPG por Discord. Self-hosted: corre en la PC del DM con Docker, los jugadores entran por un link. Todo persiste: campañas, escenas, tokens, dibujos y mapas.

**Esto es todo lo que necesitás si sos el DM.** No hace falta saber programar: son dos instalaciones, un `git clone` y hacer doble click en un archivo.

## Puesta en marcha (una sola vez)

### 1. Instalar Docker Desktop

Descargalo de [docker.com/products/docker-desktop](https://www.docker.com/products/docker-desktop/) e instalalo con las opciones por defecto. Reiniciá si te lo pide.

### 2. Instalar Git

Descargalo de [git-scm.com/download/win](https://git-scm.com/download/win) e instalalo con **siguiente, siguiente, siguiente** (las opciones por defecto están bien).

### 3. Bajar el código

Abrí el menú inicio, escribí `cmd` y apretá Enter. En la ventana negra pegá:

```
cd %USERPROFILE%\Documents
git clone https://github.com/bautistaib/Whiteboard.git
```

Esto crea la carpeta `Documentos\ttrpg-board` con todo lo necesario.

### 4. Levantar el server

Abrí la carpeta `Documentos\ttrpg-board` y hacé **doble click en `empezar.bat`**.

La primera vez tarda varios minutos (está construyendo el server dentro de Docker). Cuando termina se te abre el navegador solo en `http://localhost:8000`.

> Si te dice que Docker no está corriendo: abrí Docker Desktop, esperá a que cargue, y volvé a hacer doble click.

### 5. Crear tu campaña y compartir el link

1. En `http://localhost:8000`, ponéle nombre a la campaña y tocá **Crear campaña**.
2. La primera caja es **"Link para compartir con la mesa"**: esperá unos segundos a que diga *"Generando el link público…"* y aparece el link `https://….trycloudflare.com/j/…`. Copialo y pegalo en Discord.
3. Guardá tu **link de DM** (secreto, es tu llave de entrada — no lo compartas).
4. Cada jugador entra por el link público, escribe su nombre y listo.

> El link de DM y el link local de jugadores (`localhost:8000/…`) **solo funcionan en tu PC**. El que va por Discord es siempre el de la caja azul (o el banner azul que aparece arriba del tablero cuando entrás como DM).

## El día de la sesión

1. Abrí Docker Desktop (si no está corriendo).
2. Doble click en `empezar.bat` (tarda 2 segundos, no vuelve a construir nada).
3. El banner azul muestra el link público del día — **cambia cada vez que se reinicia el server**, así que compartilo de nuevo por Discord.

## Delegar permisos durante la partida

Entrá como DM, abrí **Permisos** en la barra superior y elegí a alguien que haya entrado con el enlace de jugador. Por ejemplo, activá **Reunir a la mesa** y **Guiar la cámara** para que dirija una parte de la sesión. El jugador ve las herramientas en el acto y puede consultar **Mis permisos**.

También podés delegar la administración de escenas, mapas y grilla, biblioteca, objetos ajenos e invitaciones. **Borrar esta campaña** es un permiso independiente que permite eliminar todo su contenido. La asignación de permisos y la regla general para mover tokens siguen en manos del DM.

Los permisos se guardan al reiniciar el servidor. Podés quitárselos a alguien incluso mientras está desconectado. El tablero reconoce su navegador mediante una cookie del sitio. Si cambia de navegador, borra las cookies o el túnel genera otro dominio, tendrá que volver a entrar para que le asignes permisos a esa nueva identidad.

## Actualizar a una versión nueva

Doble click en `actualizar.bat`. Baja los cambios, reconstruye y reinicia el server. **Tus datos no se pierden** (viven en la carpeta `data`).

## Backup

Copiá la carpeta `data` (dentro de `Documentos\ttrpg-board`). Ahí está absolutamente todo: la base de datos y las imágenes. Para restaurar, la copiás de vuelta.

## Qué tiene

- **Participantes en línea**. El botón 👥 muestra quién está conectado, en qué escena está y si tiene el tablero visible. Si entrás con el mismo navegador y rol en dos pestañas, ambas muestran tu escena.
- **Escenas por participante**. Abrí una pestaña de escena para visitar ese tablero. Podés explorar un mapa mientras el resto sigue jugando en otro. Los dibujos, tokens, cursores y pings se comparten con quienes estén en tu escena. Las tiradas públicas y la biblioteca siguen siendo de toda la campaña. Si volvés a entrar con el mismo navegador y rol, retomás tu escena mientras el servidor siga en marcha.
- **Reunir a la mesa**. Como DM o jugador con permiso, abrí la escena de destino y pulsá **Reunir a todos aquí**. Todos pasan a tu escena y después pueden volver a elegir otra. Quien entre por primera vez arrancará en la última escena donde se reunió la mesa.
- **Canvas en tiempo real**: mover un token o dibujar se ve al instante en los demás. Cada uno tiene su propia cámara (pan y zoom independientes). Se ven los cursores de los demás con su nombre.
- **Grilla cuadrada o hexagonal** (flat-top y pointy-top): tamaño, color, opacidad, snap-to-grid y calibración sobre el mapa (offset + tamaño de celda, con preview en vivo).
- **Medición**: click y arrastrar muestra distancia en celdas y metros (configurable, default 1,5 m/celda; en hex usa distancia hexagonal real).
- **Tokens con biblioteca**: subís la imagen una vez y queda para siempre. Personajes con **formas/variantes** (ej: druida y sus transformaciones): click derecho → *Cambiar forma* y el swap es instantáneo, conservando posición, dueño y badges.
- **Barras de vida**. Como DM, hacé click derecho sobre un token y elegí **Agregar barra de vida**. Podés fijar la vida actual y máxima, cambiar la visibilidad o quitar la barra. Si está oculta, solo vos la ves y editás. Si está visible, todos pueden cambiar la vida actual, aunque el movimiento del token esté restringido. Hacé click o tocá la barra para abrir **Editar vida**. En **Ajustar vida**, ingresá una cantidad y usá **Restar** para el daño o **Sumar** para la curación.
- **Fondos y mapas**. En el panel de grilla (#), el DM puede ajustar la escala y la opacidad del mapa. La rueda acerca o aleja la vista de quien la usa.
- **Marcadores de escena**. Cualquier participante puede visitar el destino desde un marcador del mapa o desde la lista de la biblioteca. Para colocar, mover o quitar marcadores, entrá como DM o con permiso para editar mapas.
- **Agregar imágenes**. Arrastrá archivos desde una carpeta y soltalos donde quieras ubicarlos en el tablero. También podés copiar una imagen o captura y pegarla con **Ctrl+V** en el centro de tu vista. Con la herramienta de selección, **Ctrl+C / Ctrl+V** copia imágenes y tokens entre escenas de la misma campaña. En Mac usá **⌘**. Podés agregar hasta 16 imágenes a la vez, de hasta 10 MB cada una, y deshacer el grupo con **Ctrl+Z**.
- **Dibujo**: lápiz, resaltador, rectángulos, círculos, líneas, flechas y texto. Opacidad, trazo punteado y relleno de formas. Con el **modo avanzado** (🎨): estabilizador, ancho por presión o velocidad, spray, balde de pintura, mezcla multiplicar/pantalla, simetría y cuentagotas. Cualquier dibujo se puede **convertir en token** reutilizable.
- **Calidad de vida en combate**: duplicar tokens (Ctrl+D), multi-selección y movimiento en grupo, badges de estado (☠️🔥🧊…), plantillas de área (círculo/cono/línea medidas en celdas), *"seguir al DM"* (sincroniza tu cámara con la del DM), **ping** con click de la rueda (o mantener presionado en táctil), y **deshacer/rehacer por usuario** (Ctrl+Z / Ctrl+Shift+Z).
- **Dados 3D**. Abrí **🎲 Dados** y elegí la visibilidad antes de tirar. **Pública** comparte toda la tirada. **Pantalla** muestra la fórmula, la etiqueta y dados sin números al resto de la mesa. **Privada** reserva para vos la fórmula, la animación, el sonido y el resultado. El parlante y el control de volumen de la barra superior ajustan el sonido en tu navegador.
- **Tirar y repetir**. Elegí un dado rápido (d4 a d100) o escribí una fórmula como `1d20+5` o `2d6+1d4-2`. Ventaja y desventaja tiran `2d20kh1` y `2d20kl1`. En fórmulas como `4d6kh3`, `kh` conserva los dados mayores y `kl` los menores. Los dados descartados quedan grises en la bandeja y tachados en el historial. El d100 usa dos dados de diez caras para las decenas y unidades. Pueden rodar hasta ocho bandejas simultáneas, cada una con el nombre y color de quien tiró. Podés seguir tirando con el panel abierto. El historial muestra las últimas 50 tiradas visibles para vos, con sus totales y un botón ↻ para repetir la fórmula. Se conserva entre escenas y al reconectar desde el mismo navegador, hasta que se reinicie el servidor.

## Controles rápidos

| Acción | Cómo |
|---|---|
| Mover la cámara | **Arrastrar con click derecho** desde cualquier punto, incluso sobre un área o token. Rueda para zoom, ✋ (H / Esc) para mover con el botón izquierdo |
| Ping | Click de la rueda (o mantener presionado) |
| Menú de un token | Click derecho sobre el token (formas, badges, duplicar…) |
| Escribir texto | Herramienta T (o tecla T) → click donde quieras escribir; Enter confirma, Esc cancela. Doble click en un texto lo edita |
| Puntito / trazo | Con el lápiz: un click hace un puntito, arrastrar hace un trazo |
| Borrar un objeto entero | Borrador (E) → click sobre el objeto |
| Borrar parte de un trazo | Borrador → arrastrar sobre el trazo (como el borrador de Paint) |
| Color, grosor, opacidad y más | Elegí cualquier herramienta de dibujo y aparece el panel de opciones con preview en vivo (⚙ para reabrirlo) |
| Resaltador | Tecla N — trazo grueso semitransparente, con su propio color/grosor/opacidad |
| Modo avanzado de dibujo | Botón 🎨 — suma spray (S), balde de pintura (F), estabilizador, presión/velocidad, mezcla y simetría |
| Cuentagotas | Alt+click con una herramienta de dibujo — copia el color del canvas |
| Línea recta / forma perfecta | Mantener **Shift** al arrastrar línea/flecha (45°) o rect/circle (cuadrado/círculo) |
| Rotar/escalar el mapa | Panel de grilla → "Editar fondo", con el rol DM o el permiso **Editar mapas y grilla** |
| Multi-selección | Arrastrar un rectángulo o Shift+click |
| Volver a la escena anterior | Alt + flecha izquierda |
| Duplicar token | Ctrl+D |
| Copiar / pegar imágenes y tokens seleccionados | Ctrl+C / Ctrl+V (⌘ en Mac); también pega imágenes o capturas del portapapeles |
| Exportar lo visible como PNG | Botón 📷 de la barra de herramientas (ideal para el recap en Discord) |
| Tirar dados | Botón **🎲 Dados** arriba → dado rápido o fórmula + Enter. Esc cierra el panel |
| Borrar una escena | ✕ junto a la escena, con el rol DM o el permiso **Administrar escenas**. Quienes la estaban viendo regresan a la escena predeterminada de la campaña |
| Deshacer / rehacer | Ctrl+Z / Ctrl+Shift+Z |
| Borrar selección | Supr |
| Cambiar de herramienta | V/H/P/R/O/L/A/T/E/M |

## Preguntas frecuentes

**¿El link público es seguro?**
La URL es aleatoria y cambia en cada arranque, y encima lleva el token de jugador en el path. Para una mesa de amigos es suficiente. No pongas datos sensibles en el tablero.

**¿Puedo desactivar el túnel (solo red local)?**
Sí: editá `docker-compose.yml` con el Bloc de notas, descomentá las dos líneas de `environment` / `TUNNEL=off` y volvé a correr `empezar.bat`. Los jugadores tendrán que estar en tu red y entrar por tu IP local.

**¿Se perdió el link de DM?**
Abrí `http://localhost:8000` en la PC donde corre el server: la lista de campañas siempre se ve desde ahí (las visitas por el link público no la ven). Si no tenés acceso a esa PC, abrí una terminal en la carpeta y corré:

```
docker compose exec ttrpg-board python -c "import sqlite3; print('\n'.join('http://localhost:8000/dm/' + r[0] for r in sqlite3.connect('/data/ttrpg.db').execute('select dm_token from campaigns')))"
```

**¿Cómo lo apago del todo?**
`docker compose down` en la carpeta (o el botón de stop en Docker Desktop). Los datos quedan guardados en `data`.

## Para desarrolladores

Ver [`docs/DEV.md`](docs/DEV.md) (stack, arquitectura, protocolo de sincronización, tests y desarrollo local).
