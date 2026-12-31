# Numero OSINT

Herramienta **pasiva** de investigación de números de teléfono (OSINT). Analiza
metadatos offline, muestra un mapa con coordenadas aproximadas de la zona del
número, genera variantes de búsqueda, enlaces a plataformas públicas, dorks
ampliados para motores de búsqueda y, opcionalmente, consulta APIs de validación
con tus propias claves.

> **Uso legítimo:** solo información pública y metadatos. No accede a sistemas
> ajenos, no evade autenticación, no rastrea ubicaciones en tiempo real ni
> realiza llamadas/mensajes. Úsala respetando la privacidad, los términos de
> servicio de cada plataforma y la legislación aplicable. No la uses para acoso,
> doxxing ni vigilancia no autorizada.

## Funciones

| Función | Descripción |
| --- | --- |
| Validación | Comprueba si el número es posible/válido y explica el motivo (longitud, código de país…). |
| Formatos | E.164, internacional, nacional y RFC 3966. |
| País y región | País localizado (es/en) y región aproximada del número (geocoder de `phonenumbers`). |
| Tipo de línea | Móvil, fijo, VoIP, toll-free, premium, UAN, buscapersonas, buzón de voz… |
| Operador | Operador original según metadatos offline (puede no estar disponible en todos los países). |
| Zona horaria | Zonas horarias asociadas al número. |
| Mapa aproximado | Coordenadas aproximadas de la zona del número, radio de incertidumbre y enlaces a OpenStreetMap/Google Maps. Offline usa un gazetteer de localidades/regiones (GeoNames + Natural Earth) y, si no hay detalle, el centroide del país; con `--geo` (o el check de la GUI) afina con el polígono de OpenStreetMap Nominatim. |
| Variantes | 8 representaciones del número (solo dígitos, prefijo 00, bloques, guiones…) para buscar en fuentes públicas. |
| Enlaces directos | Vinculados al número y listos para abrir: WhatsApp (`wa.me`), Telegram (`t.me/+…`), Signal (`signal.me`), Viber, FaceTime, Skype, llamar (`tel:`) y SMS (`sms:`). |
| Búsquedas en redes | Enlaces de búsqueda con el número en Facebook, Instagram, X, TikTok, LinkedIn, Threads, Reddit, YouTube, Pinterest, Truecaller, Sync.me y Tellows. |
| Dorks ampliados | ~65 consultas listas para Google, Bing, DuckDuckGo, Brave, Startpage y Yandex: básicas, redes, documentos, nube, código, boletines oficiales, directorios y anuncios, filtraciones, spam y específicas por país (ES, MX, AR, CO, CL, PE, VE, EC, UY, US, GB, BR, FR, DE, IT, PT, MA). |
| APIs online (opcional) | Numverify, Veriphone y AbstractAPI con tu propia clave. |
| Lote | Procesa archivos de texto o CSV (`--batch`). |
| Exportación | Terminal (Rich), JSON, CSV, Markdown y HTML autocontenido con estilo oscuro. |
| Interfaz gráfica | Ventana nativa (PyQt6) con pestañas, mapa esquemático, enlaces clicables, dorks filtrables por categoría, lote, exportación y gestión de claves API. |
| Modo interactivo | REPL con comandos (`:region`, `:lang`, `:links`, `:online`, `:geo`, `:providers`). |
| Idiomas | Metadatos en español o inglés (`--lang es|en`). |

## Requisitos

Python 3.10+ y las librerías de `requirements.txt`:

```bash
pip install -r requirements.txt
```

La interfaz gráfica usa **PyQt6** (incluido en `requirements.txt`). La CLI y el
modo interactivo de terminal no necesitan PyQt6.

## Interfaz gráfica (GUI)

```bash
cd numero-osint
./numero-osint-gui
```

También puedes abrirla con `python3 -m numero_osint.gui`.

Qué ofrece la ventana:

- **Entrada de números:** uno o varios (uno por línea o separados por comas,
  `Ctrl+Enter` para analizar) o carga de un archivo con **Cargar lote…**.
- **Opciones:** región para números sin prefijo, idioma de metadatos, enlaces
  OSINT/dorks, **Afinar mapa con OpenStreetMap (online)** y consultas online.
  El mapa offline (gazetteer de localidades/regiones y centroide del país)
  siempre se calcula; marcar la casilla de OpenStreetMap afina la zona con los
  límites del lugar cuando el geocoder lo conoce.
- **Lista de números analizados** a la izquierda (verde = válido, amarillo =
  posible, rojo = no válido); al seleccionar uno se muestra su detalle.
- **Pestañas de detalle:**
  - **Resumen:** cabecera con estado y tabla de metadatos (doble clic copia).
  - **Mapa:** vista esquemática con el punto aproximado y el radio, coordenadas,
    zona, precisión, fuente y botones **Abrir en OpenStreetMap**, **Abrir en
    Google Maps**, **Copiar coordenadas** y **Copiar enlace OSM**.
  - **Variantes:** formatos alternativos del número (doble clic copia).
  - **Enlaces y redes:** enlaces directos y búsquedas agrupados, con botones
    **Abrir** (navegador/app) y **Copiar**.
  - **Dorks:** ~65 consultas con filtro por categoría, selector de motor
    (Google, Bing, DuckDuckGo, Brave, Startpage, Yandex) y botón **Buscar**;
    doble clic copia la consulta.
  - **Online y claves:** gestión de claves de Numverify, Veriphone y
    AbstractAPI (se guardan en `~/.config/numero-osint/config.json`) y
    resultados online del número seleccionado.
- **Exportar ▾:** genera el informe en HTML, JSON, CSV, Markdown o TXT de
  enlaces para todos los números analizados.

## Uso rápido (terminal)

```bash
cd numero-osint

# Análisis básico (tabla en terminal)
./numero-osint +34600111222

# Número nacional indicando región
./numero-osint 600111222 --region ES

# Varios números y exportar a JSON
./numero-osint +34600111222 +14155552671 --format json -o informe.json

# Informe HTML autocontenido
./numero-osint +14155552671 --format html -o informe.html

# Afinar el mapa con OpenStreetMap (online) y exportar el informe
./numero-osint +14155552671 --geo --format html -o informe-mapa.html

# Markdown / CSV
./numero-osint +34600111222 --format md -o informe.md
./numero-osint --batch ejemplos/numeros-ejemplo.txt --format csv -o numeros.csv

# Solo los enlaces del número (directos primero y luego búsquedas en redes)
./numero-osint +34600111222 --links-only
./numero-osint +34600111222 --links-only -o enlaces.txt

# Sin enlaces ni dorks (solo metadatos)
./numero-osint +34600111222 --no-links

# Metadatos en inglés
./numero-osint +34600111222 --lang en

# Modo interactivo
./numero-osint --interactive

# Ver proveedores online y si tienen clave configurada
./numero-osint --providers
```

También se puede ejecutar como módulo: `python3 -m numero_osint +34600111222`.

El acceso directo **Numero OSINT** del escritorio abre la interfaz gráfica.
Para abrir el modo interactivo de terminal en una ventana de terminal puedes
usar `./launch.sh` (o `./numero-osint --interactive` desde una terminal).

## Mapa aproximado y dorks ampliados

**Mapa aproximado.** Cada número interpretado incluye coordenadas aproximadas
de la zona asociada (país, región o localidad), un radio de incertidumbre y
enlaces a OpenStreetMap y Google Maps. Hay dos niveles:

1. **Offline (por defecto):**
   - Si `phonenumbers` identifica una **localidad** (p. ej. «San Francisco,
     CA», «São Paulo» o «Ciudad de México, CDMX»), se busca en el gazetteer
     offline de ~34 000 ciudades (GeoNames `cities15000`), desambiguando por
     el sufijo administrativo (`CA`, `NY`…) y población. El radio se estima a
     partir de la población de la localidad.
   - Si identifica una **región/estado** (p. ej. «California», «Oregon»,
     «Texas»), se usa su centroide y un radio calculado a partir de su área
     (Natural Earth `admin_1_states_provinces`).
   - Si no hay más detalle que el país (p. ej. móviles en España, Francia o
     Japón), se usa el centroide del país (`geo_data.py`) con radio estimado
     a partir de su superficie.
2. **Online (`--geo`, `:geo on` o casilla de la GUI):** consulta la API pública
   de Nominatim (OpenStreetMap) con la ubicación del geocoder de `phonenumbers`
   (p. ej. «San Francisco, CA» o «Buenos Aires»), elige el mejor candidato
   (evitando barrios o localidades homónimas de menor entidad) y calcula el
   radio a partir del **área del polígono** del lugar, no solo de su caja
   envolvente. Respeta un máximo de una petición por segundo, cachea por
   ubicación y, si falla o no hay resultados, vuelve al gazetteer offline o al
   centroide del país.

Los datos aparecen en la tabla del terminal, en la pestaña **Mapa** de la GUI y
en los informes: sección propia en Markdown/HTML (con mapa OSM incrustado en
HTML), campos `map_*` en CSV y el objeto `map` en JSON.

> El mapa es siempre **aproximado**: describe la zona asociada al número según
> los metadatos disponibles, nunca la ubicación del dispositivo ni una posición
> exacta de la persona. Un móvil sin asignación geográfica en el plan de
> numeración (habitual en España, Francia, Alemania, Japón, etc.) no permite
> saber su provincia ni su ciudad a partir del número; la herramienta no
> inventa esa precisión y lo indica en la nota del mapa.

Datos offline de localidades: **GeoNames** `cities15000` (CC BY 4.0,
https://www.geonames.org/). Regiones: **Natural Earth** (dominio público,
https://www.naturalearthdata.com/).

**Dorks ampliados.** Se pasa de ~25 a ~65 consultas por número, organizadas en
categorías: básico, redes sociales, documentos, documentos en la nube, código y
repositorios, boletines y webs oficiales, directorios/anuncios/reseñas,
filtraciones y pastebins, contexto, reportes de spam, nacional y dorks
específicos del país (con el número en formato nacional). Cada consulta incluye
enlaces para Google, Bing, DuckDuckGo, Brave, Startpage y Yandex. En la GUI
puedes filtrar por categoría; en los informes HTML se listan todos los motores.

## Consultas online (opcional)

Las APIs solo se usan si ejecutas `--online` **y** existe una clave configurada.
La prioridad es: flag de línea de comandos → variable de entorno → archivo de
configuración.

| Proveedor | Flag | Variable de entorno | Clave en `config.json` |
| --- | --- | --- | --- |
| Numverify | `--numverify-key` | `NUMVERIFY_API_KEY` | `numverify` |
| Veriphone | `--veriphone-key` | `VERIPHONE_API_KEY` | `veriphone` |
| AbstractAPI | `--abstractapi-key` | `ABSTRACTAPI_KEY` | `abstractapi` |

Archivo de configuración: `~/.config/numero-osint/config.json` (ver
`config.example.json`; también acepta `{"keys": {"numverify": "..."}}`).

```bash
export NUMVERIFY_API_KEY="tu_clave"
./numero-osint +34600111222 --online
./numero-osint +34600111222 --online --format md
```

Cada proveedor hace una única petición por número; si una API falla o agota su
cuota, el error se muestra en la tabla y el resto continúa.

## Estructura del proyecto

```
numero-osint/
├── numero-osint              # lanzador de la CLI
├── numero-osint-gui          # lanzador de la interfaz gráfica (PyQt6)
├── launch.sh                 # abre el modo interactivo en una terminal gráfica
├── numero_osint/
│   ├── __init__.py           # versión y nombre
│   ├── __main__.py           # python3 -m numero_osint
│   ├── cli.py                # argumentos, REPL, lotes y orquestación
│   ├── core.py               # análisis offline y variantes (phonenumbers)
│   ├── geo.py                # mapa y coordenadas aproximadas (gazetteer + OSM)
│   ├── geo_data.py           # centroides y radios aproximados por país
│   ├── geo_places.py         # búsqueda offline de localidades y regiones
│   ├── geo_places.json.gz    # datos GeoNames (ciudades) + Natural Earth (regiones)
│   ├── links.py              # enlaces OSINT y dorks ampliados
│   ├── online.py             # proveedores API opcionales
│   ├── report.py             # tablas Rich y exportadores JSON/CSV/MD/HTML
│   └── gui.py                # interfaz gráfica PyQt6
├── ejemplos/numeros-ejemplo.txt
├── config.example.json
├── requirements.txt
├── LICENSE
└── README.md
```

## Notas y limitaciones

- Los datos de país, región, operador y tipo de línea provienen de metadatos
  offline de `phonenumbers`; pueden estar desactualizados o no existir para
  algunos países (especialmente operador en móviles).
- La región es aproximada (a nivel de país/área), nunca una ubicación GPS.
  Las coordenadas del mapa son un centroide de país, una región o una
  localidad con su radio de incertidumbre; no representan la posición real del
  dispositivo. Los radios offline se estiman a partir de la población de la
  localidad o del área de la región, por lo que son orientativos.
- La geocodificación con OpenStreetMap (`--geo`) requiere internet y respeta el
  límite de uso de Nominatim (1 petición/s); si no hay red, se usa el gazetteer
  offline o el centroide del país. Los números no geográficos (toll-free,
  internacionales…) pueden no tener coordenadas.
- Los números cuyo plan de numeración no asigna una ubicación concreta a ese
  prefijo (muchos móviles, VoIP, números portados…) solo pueden situarse a
  nivel de país; no es posible obtener una coordenada más precisa sin datos
  adicionales.
- Los enlaces a plataformas y los dorks son búsquedas manuales: la herramienta
  no scrapea ni automatiza esas plataformas.
- Los planes gratuitos y la disponibilidad de las APIs online pueden cambiar;
  consulta la web de cada proveedor.

## Licencia y atribuciones

El código se distribuye bajo **GPL-3.0** (ver `LICENSE`), coherente con el uso
de PyQt6 (GPL v3). Dependencias de terceros: `phonenumbers` (Apache 2.0),
`rich` (MIT), `requests` (Apache 2.0), `babel` (BSD) y `PyQt6` (GPL v3).
Los datos offline incluidos en `numero_osint/geo_places.json.gz` proceden de
**GeoNames** `cities15000` (CC BY 4.0) y **Natural Earth** (dominio público);
consulta sus páginas para las condiciones completas de atribución.
