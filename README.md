# App de Facturación -> ARCA

App de escritorio para emitir Facturas C en ARCA (ex AFIP) a partir de las
transferencias que uno recibe. Pensada para monotributistas que cobran por
transferencia directa y tienen que facturar a mano cobro por cobro.

Hay **dos variantes** que comparten todo el motor (login contra WSAA, emisión
por WSFEv1, historial local, asistente de certificado) y se diferencian solo en
de dónde salen los movimientos:

| Variante | Se abre con | Fuente de los movimientos |
|---|---|---|
| Mercado Pago | `python gui.py` | API de Mercado Pago (automática) |
| Banco Galicia | `python gui_galicia.py` | Excel exportado del Home Banking |

La variante de Galicia existe porque el banco no tiene API pública de
movimientos: la persona baja el Excel del Home Banking y la app lo lee.

## Cómo funciona (Mercado Pago)

1. Se abre la app cuando hace falta (no corre en segundo plano, no hay servidor).
2. Trae la lista de transferencias recibidas en Mercado Pago en un rango de
   fechas configurable.
3. La persona elige manualmente cuáles son turnos reales (la cuenta de MP
   suele tener movimientos personales mezclados) — no se automatiza al 100%
   a propósito.
4. Por cada transferencia elegida, emite la Factura C correspondiente en ARCA
   (WSFEv1) y guarda un historial local para no facturar dos veces lo mismo.

Cada factura sale **con la fecha del cobro** (en hora argentina: Mercado Pago
informa las horas en -04:00), así que se puede facturar, por ejemplo, una vez
por semana. ARCA pone dos límites a esa fecha: no más de 10 días de antigüedad
para servicios, y nunca anterior a la de la última factura del punto de venta.
Por eso se factura de la transferencia más vieja a la más nueva, y si la fecha
de un cobro no se puede usar, sale con la fecha válida más cercana y el
resultado lo avisa.

**Remitentes ocultos:** las transferencias de los mails que se cargan en
"Remitentes ocultos" (o con el botón "Ocultar" de cada fila) no aparecen al
buscar. Sirve para las que nunca se facturan, como las que la persona se manda
desde otra cuenta. Se guardan en `remitentes_ocultos.json`; es solo un filtro
de la lista, no toca el historial.

También tiene una pestaña de historial de facturación (con filtro por
período) que puede reconstruirse en vivo consultando directamente a ARCA,
además de leer el registro local.

## Cómo funciona (Banco Galicia)

1. En el Home Banking: Cuentas → Movimientos → se elige el período y se
   exporta a Excel.
2. Se abre la app (`python gui_galicia.py`) y se elige ese archivo. Aparecen
   todos los **créditos** del extracto (los débitos se ignoran: nunca se
   facturan), con fecha, importe, nombre y CUIT del titular que transfirió.
3. Se tildan los que hay que facturar. Todos vienen ya con el perfil de
   facturación puesto (ver abajo); si alguna vez hace falta una excepción, se
   puede cambiar movimiento por movimiento, o fijar otro valor para todos en
   la barra "Cómo facturar":
   - **Concepto**: Productos, Servicios, o Productos y Servicios.
   - **Receptor**: consumidor final, o identificado con el DNI o el CUIT del
     titular que sale del extracto (con su condición frente al IVA).
   - **Detalle**, que queda guardado en el historial local.
   - **Fecha de la factura**: hoy (lo normal) o la del movimiento.
4. Se emiten las Facturas C y se guarda el historial local, igual que en la
   variante de Mercado Pago.

### Perfil de facturación

Todo lo que se factura por acá sale siempre igual, así que ese es el estado
inicial de la pantalla (`PERFIL`, arriba de todo en `gui_galicia.py`):

| Dato | Valor | Cómo viaja a ARCA |
|---|---|---|
| Tipo de comprobante | Factura C | `CbteTipo = 11` |
| Condición de IVA del receptor | Consumidor Final | `DocTipo 99` / `DocNro 0` / `CondicionIVAReceptorId 5` |
| Tipo | Servicio | `Concepto = 2` |
| Producto / servicio | Asesoría | no viaja: va en el PDF del comprobante |
| Condición de venta | Transferencia bancaria | no viaja: va en el PDF del comprobante |
| Fechas "desde" y "hasta" del servicio | Día de facturación | `FchServDesde = FchServHasta = CbteFch` |

Las dos filas que "no viajan" son campos que WSFEv1 **no tiene**: la
descripción del producto/servicio y la condición de venta existen en
"Comprobantes en Línea" (el formulario web de ARCA), no en el Web Service. La
app los guarda en `historial_facturas.json` y los pone en el comprobante en
PDF (ver más abajo). Para cambiar cualquiera de estos valores por defecto, se
edita `PERFIL`.

Cada movimiento del extracto recibe un ID propio y estable (fecha + importe +
texto del movimiento), así que se puede volver a importar el mismo mes —o un
período que se superponga— sin riesgo de facturar dos veces lo mismo: lo ya
facturado aparece marcado y bloqueado.

Detalles que vale saber:

- El extracto no trae número de operación, y el nombre del titular viene
  recortado por el banco (`GRICELDA NOEMI ZUPEL`): es lo que hay.
- El CUIT se valida con su dígito verificador antes de ofrecerlo como
  receptor; si no es válido, ese movimiento solo se puede facturar a
  consumidor final.
- El DNI se deduce del CUIL de las personas físicas (27-13242063-2 → DNI
  13242063).
- La Factura C emitida por Web Service no lleva descripción de los ítems, así
  que el "detalle" que se escribe en pantalla (por defecto, "Asesoría") no
  viaja a ARCA: queda en el historial y en el PDF del comprobante.

## Comprobante en PDF (las dos variantes)

ARCA autoriza la factura por Web Service y devuelve el CAE, pero **no genera el
documento**, y desde ARCA tampoco se lo puede bajar después: "Mis
Comprobantes" muestra los datos, no una factura. El documento lo tiene que
armar quien factura. La app lo hace: en la pestaña de historial, cada factura
tiene un botón **PDF** que arma el comprobante, lo guarda en la carpeta
`comprobantes/` y lo abre.

La validez no depende de que lo genere ARCA. Viene de que tenga los datos que
exige la RG 1415, el CAE que ARCA ya otorgó y el código QR de la RG 4892, con
el que cualquiera puede verificar el comprobante contra ARCA.

- La primera vez pide los datos del emisor que el comprobante tiene que mostrar
  y que ARCA no devuelve: nombre o razón social, domicilio comercial, Ingresos
  Brutos, fecha de inicio de actividades, qué se factura y condición de venta.
  Se guardan en `datos_emisor.json` y se editan desde "Datos del comprobante".
- Sirve también para facturas viejas: el historial guarda todo lo necesario.
- Las facturas traídas en vivo con "Consultar desde ARCA" no tienen botón: de
  esas no se conoce la descripción ni el receptor.
- El PDF se escribe sin librerías de PDF (todas dependen de Pillow, que trae
  código compilado); el QR sale de `qrcode`, que es Python puro.

## Requisitos

- Windows 10/11 con WebView2 Runtime (viene instalado de fábrica en
  versiones actualizadas de Windows), o macOS (usa el WebKit del sistema, no
  hace falta instalar nada aparte).
- **En macOS anterior a 11.3** (Catalina, y Big Sur hasta la 11.2) hay que
  instalar `pywebview==5.3.2` a mano después de las dependencias. Desde la 5.4,
  pywebview llama a `shouldPerformDownload()` al decidir cada navegación, un
  método que no existe en esas versiones de macOS: la llamada falla, el permiso
  de navegación nunca se responde y **la ventana queda completamente en blanco**,
  sin más pista que un aviso de PyObjC en la consola. La app funciona con las dos
  generaciones de pywebview (ver `DIALOGO_ABRIR` en `gui_galicia.py`).
- Python 3.10+. En macOS, conviene el de python.org o Homebrew antes que el
  que viene de fábrica: el del sistema está compilado contra LibreSSL, que no
  entiende el ajuste de cifrados que necesitan los servidores viejos de ARCA.
- En macOS conviene crear un entorno virtual (`python3 -m venv .venv` y
  `source .venv/bin/activate`) antes de instalar: varias instalaciones de
  Python rechazan `pip install` fuera de uno.
- Clave Fiscal nivel 3 en ARCA, un certificado digital propio y un Punto de
  Venta habilitado como "Web Services".
- Solo para la variante de Mercado Pago: una cuenta en Mercado Pago
  Developers con su Access Token de producción. La de Galicia no necesita
  ninguna credencial del banco — solo el Excel.

## Instalación

```
pip install -r requirements.txt
python gui.py            # variante Mercado Pago
python gui_galicia.py    # variante Banco Galicia
```

Si es la primera vez que se corre en esa compu (no existe `config.py` ni
certificado), se abre un asistente de configuración que:

- Genera localmente la clave privada y la solicitud de certificado (CSR)
  para subir a ARCA, o permite cargar un certificado ya emitido.
- Pide el CUIT y el Punto de Venta (y el Access Token de Mercado Pago, si es
  la variante de MP).
- Arma `config.py` con esos datos.

También se puede armar `config.py` a mano copiando `config.example.py`.

## Abrir la app sin la Terminal (macOS)

Para que la persona que factura no tenga que pasar por la consola, hay un
script que arma un lanzador de doble clic:

```
./crear_lanzador_mac.sh
```

Crea `Facturar.app` en la misma carpeta: se abre con doble clic y se puede
arrastrar al Dock. Es un applet de AppleScript compilado con `osacompile` (que
ya viene en macOS), no un empaquetado de PyInstaller — no hay nada que
compilar ni que firmar, y como se crea en la propia computadora Gatekeeper no
lo bloquea. Toma el ícono de `icono_facturacion.ico`, reempaquetándolo como `.icns`.

Lanza la app en segundo plano y a los pocos segundos verifica que siga viva: si
falló al arrancar, muestra el motivo en un cartel en vez de no hacer nada. Lo
que imprima la app queda en `facturacion_lanzador.log`.

El applet **no lleva la ruta grabada**: la resuelve en cada arranque a partir de
dónde está él mismo (`path to me`). Mientras `Facturar.app` viaje adentro de la
carpeta del proyecto, se la puede mover o renombrar y el lanzador sigue
funcionando. Lo que no hay que hacer es copiar el `.app` solo a otro lado
(a `/Applications`, por ejemplo): ahí va a buscar la app al lado suyo y no la
va a encontrar.

**Dónde conviene que viva la carpeta:** no en `Descargas`. Ahí adentro están el
certificado, la clave privada y el historial de facturación, y esa carpeta es
la que la gente vacía cuando limpia espacio. Mejor `Documentos`, y con una
copia de respaldo cada tanto.

Si algo del applet no funcionara, la alternativa mínima es un archivo
`Facturar.command` con estas cuatro líneas (`chmod +x` y doble clic), que hace
lo mismo pero abre además una ventana de Terminal:

```
#!/bin/bash
cd "$(dirname "$0")"
source .venv/bin/activate
python gui_galicia.py
```

## Empaquetar como .exe

### Windows: lo arma GitHub

Cada vez que se suben cambios a esta rama, GitHub Actions arma en una máquina
Windows suya los dos ejecutables, `FacturacionARCA.exe` (Mercado Pago) y
`FacturacionGalicia.exe`, y verifica que arranquen: abre cada uno, espera 30
segundos y revisa el log (`.github/workflows/build-windows.yml`). Se bajan desde
la pestaña **Actions** del repositorio → la última corrida de "Armar .exe de
Windows" → sección **Artifacts**. Quedan disponibles 90 días; para volver a
generarlos alcanza con "Run workflow" en esa misma pantalla.

Al instalarlo en la compu de alguien:

- **Ponerlo en una carpeta propia**, por ejemplo `C:\Users\<usuario>\Facturacion`,
  nunca en Descargas. El certificado, la clave privada y el historial se
  guardan al lado del `.exe`.
- **Windows lo va a frenar la primera vez** ("Windows protegió su PC"), porque
  no está firmado. Se abre con **Más información → Ejecutar de todas formas**;
  después ya no pregunta.
- Conviene crear un acceso directo en el Escritorio: clic derecho sobre el
  `.exe` → Enviar a → Escritorio.

### A mano

Para armarlo en una computadora propia:

```
pip install pyinstaller

# Windows — el separador de --add-data es ";"
pyinstaller --onefile --noconsole --name "FacturacionARCA" --icon icono_facturacion.ico --add-data "gui.html;." --add-data "icono_facturacion.ico;." gui.py
pyinstaller --onefile --noconsole --name "FacturacionGalicia" --icon icono_facturacion.ico --add-data "gui_galicia.html;." --add-data "icono_facturacion.ico;." gui_galicia.py

# macOS — el separador es ":" y el ícono va en formato .icns (o se omite)
pyinstaller --onefile --windowed --name "FacturacionGalicia" --add-data "gui_galicia.html:." --add-data "icono_facturacion.ico:." gui_galicia.py
```

Genera el ejecutable en `dist/`. Se le puede pasar esa carpeta (o solo el
ejecutable, que arma `config.py` solo la primera vez) a cualquier otra persona
sin que necesite instalar nada más.

En macOS hay dos cosas más a tener en cuenta:

- El paquete `.app` no está firmado ni notarizado, así que Gatekeeper lo va a
  bloquear la primera vez. Se abre con **clic derecho → Abrir → Abrir**, que
  deja la excepción registrada; después arranca con doble clic como cualquier
  otra app.
- Los datos del usuario (`config.py`, certificado, historial) se guardan en la
  carpeta que contiene al `.app`, no adentro suyo — ver `rutas.py`. Así
  sobreviven a reemplazar la app por una versión nueva.

## Estructura

Compartido por las dos variantes:

- `onboarding.py` — asistente de primera configuración.
- `login.py` — autenticación contra WSAA (ARCA), con renovación automática
  del token.
- `facturar.py` — emisión de comprobantes vía WSFEv1 (concepto, receptor y
  fechas de servicio configurables), y consulta directa del historial de
  facturas ya emitidas.
- `historial.py` — registro local de qué movimientos ya se facturaron.
- `rutas.py` — resolución de rutas de archivos, compatible tanto con correr
  desde código fuente como empaquetado en un `.exe`.
- `comprobante.py` — arma el comprobante en PDF de una factura del historial,
  con el código QR de ARCA.
- `.github/workflows/build-windows.yml` — arma y prueba los `.exe` de Windows.
- `icono_facturacion.ico` — ícono de las dos apps (comprobante con tilde, en la
  paleta de la interfaz). `icon.ico` es el logo de Beauty Biller y no se usa en
  esta rama.
- `registro.py` — logging a archivo para poder diagnosticar problemas sin
  acceso directo a la pantalla del usuario.

Variante Mercado Pago:

- `gui.py` / `gui.html` — interfaz de escritorio (pywebview).
- `consultar_transferencias.py` — búsqueda de transferencias recibidas en
  Mercado Pago.
- `remitentes.py` — lista de mails cuyas transferencias no se muestran.
- `main.py` — versión por consola del mismo flujo, útil para debug.

Variante Banco Galicia:

- `gui_galicia.py` / `gui_galicia.html` — interfaz de escritorio.
- `extracto_galicia.py` — lectura del Excel del Home Banking. Se puede correr
  suelto para ver qué entiende de un archivo:
  `python extracto_galicia.py extracto.xlsx`.

## Notas

- Todo corre contra producción real de ARCA y Mercado Pago (no hay entorno
  de homologación/sandbox configurado).
- La firma del TRA y la generación de clave/CSR se hacen con la librería
  `cryptography` — no hace falta tener OpenSSL instalado.
- Las dos variantes comparten `config.py` y `historial_facturas.json`, así que
  pueden convivir en la misma carpeta sin pisarse (los IDs de Mercado Pago y
  los del extracto de Galicia no se solapan).
- El formato del Excel de Galicia no está documentado por el banco. Si en
  algún momento lo cambian, lo primero que hay que mirar es la detección de
  encabezados en `extracto_galicia.py`.
