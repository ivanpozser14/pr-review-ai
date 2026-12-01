# pr-review-ai

Herramienta CLI y de automatización en CI/CD que extrae cambios de Git (`git diff`), los analiza mediante un modelo de lenguaje (LLM) y devuelve un informe estructurado y validado con el nivel de riesgo, un resumen ejecutivo y hallazgos accionables sobre posibles bugs, seguridad, rendimiento y mantenibilidad.

---

## Arquitectura del proyecto

El código sigue una **separación estricta de responsabilidades (SoC)** dentro de `src/pr_review/`:

| Módulo | Responsabilidad |
| :--- | :--- |
| `src/pr_review/git_utils.py` | Verificación de repositorio Git, extracción de `git diff` (*staged*, *working tree* o entre ramas/commits) y truncado seguro de diffs extensos. |
| `src/pr_review/schemas.py` | Validación estricta de la salida del LLM con Pydantic (`ReviewResult`, `ReviewFinding`) y carga centralizada de configuración (`Settings`, `load_settings`). |
| `src/pr_review/llm_client.py` | Cliente HTTP limpio hacia la API de Gemini (`generateContent`), *system prompt* enfocado en revisión objetiva, validación JSON y reintentos ante fallos transitorios. |
| `src/pr_review/formatter.py` | Renderizado legible en consola con Rich (paneles y tablas por severidad) y serialización a JSON limpio. |
| `src/pr_review/cli.py` | Interfaz de línea de comandos con Typer (`review`, `check`, `version`) y códigos de salida claros para uso local y en CI/CD. |

---

## Requisitos previos

- **Python 3.11** o superior.
- **Git** instalado y disponible en el `PATH`.
- Una clave de API válida para Gemini (configurada mediante `LLM_API_KEY`).

---

## Instalación y configuración

1. **Clonar el repositorio y crear el entorno virtual:**

   ```bash
   git clone <url-del-repositorio>
   cd pr-review-ai
   python -m venv .venv
   ```

2. **Activar el entorno virtual e instalar el paquete en modo editable con dependencias de desarrollo:**

   - En **Windows (PowerShell)**:
     ```powershell
     .venv\Scripts\Activate.ps1
     pip install -e ".[dev]"
     ```
   - En **Linux / macOS**:
     ```bash
     source .venv/bin/activate
     pip install -e ".[dev]"
     ```

3. **Configurar las variables de entorno:**

   Copia `.env.example` a `.env` y completa tus credenciales (el archivo `.env` está ignorado por Git para evitar fugas de secretos):

   ```env
   LLM_API_KEY=tu_api_key_real
   LLM_MODEL=gemini-2.5-flash
   ```

   Variables opcionales soportadas por `Settings`:
   - `LLM_TIMEOUT_SECONDS` (por defecto: `30.0`): tiempo máximo de espera por petición HTTP.
   - `LLM_MAX_RETRIES` (por defecto: `2`, rango `0..5`): reintentos ante errores de red, códigos HTTP transitorios (`429`, `5xx`) o respuestas JSON malformadas.
   - `MAX_DIFF_CHARS` (por defecto: `12000`): límite máximo de caracteres del diff enviado al LLM.

---

## Cómo usarlo en cualquier otro proyecto

`pr-review` analiza el repositorio Git del **directorio desde el que lo ejecutes**, por lo que puedes usarlo en cualquier proyecto sin copiar código ni archivos `.env`.

### Opción A: Ejecutarlo directamente desde su `.venv` (sin instalar nada global)

1. Abre la terminal en la carpeta de tu otro proyecto:
   ```powershell
   cd C:\ruta\a\tu-otro-proyecto
   ```
2. Define las variables de entorno en esa sesión (en PowerShell):
   ```powershell
   $env:LLM_API_KEY="tu_api_key_real"
   $env:LLM_MODEL="gemini-2.5-flash"
   ```
   *(En Linux/macOS usa `export LLM_API_KEY="..."` y `export LLM_MODEL="gemini-2.5-flash"`).*
3. Ejecuta el binario de `pr-review`:
   ```powershell
   C:\Users\Ivan\Desktop\PROYECTOS\pr-review-ai\.venv\Scripts\pr-review.exe review
   ```

### Opción B: Usarlo como comando global `pr-review` en cualquier carpeta

1. Añade `C:\Users\Ivan\Desktop\PROYECTOS\pr-review-ai\.venv\Scripts` a tu `PATH` de Windows (o instálalo globalmente con `pipx install C:\Users\Ivan\Desktop\PROYECTOS\pr-review-ai`).
2. Guarda `LLM_API_KEY` y `LLM_MODEL` en las **variables de entorno de usuario** del sistema operativo.
3. A partir de ese momento, podrás ejecutar `pr-review review` directamente desde cualquier repositorio.

---

## Guía completa de comandos y casos de uso

### Comandos básicos y ayuda

```bash
# Ver todos los comandos disponibles
pr-review --help

# Ver la ayuda detallada del comando review
pr-review review --help

# Comprobar que la CLI funciona (no consume cuota de API)
pr-review check

# Ver la versión instalada
pr-review version
```

### Casos de uso de `pr-review review`

1. **Revisión antes de hacer commit (cambios en *staged*, por defecto):**
   Ideal para detectar bugs o secretos olvidados justo antes de `git commit`.
   ```bash
   git add .
   pr-review review
   ```

2. **Revisión rápida mientras programas (cambios sin *stage*):**
   Analiza lo que has modificado en tu árbol de trabajo sin necesidad de hacer `git add`.
   ```bash
   pr-review review --unstaged
   ```

3. **Comparar tu rama actual contra otra rama (p. ej. `main`):**
   Útil antes de abrir una Pull Request para revisar todos los cambios acumulados.
   ```bash
   pr-review review --base main --target HEAD
   ```

4. **Comparar un commit o rama específica contra la copia actual:**
   Si omites `--target`, compara `--base` contra el estado actual.
   ```bash
   pr-review review --base HEAD~1
   ```

5. **Limitar el tamaño del diff enviado al modelo:**
   Controla el consumo de tokens o evita enviar diffs gigantes. Si se supera el límite, el programa trunca limpiamente por saltos de línea y muestra un aviso.
   ```bash
   pr-review review --max-chars 8000
   ```

6. **Salida en JSON para scripts o integraciones:**
   Devuelve únicamente JSON válido por `stdout` (los errores van por `stderr`), ideal para procesarlo con `jq` o integrarlo en pipelines.
   ```bash
   pr-review review --json
   ```

7. **Bloqueo automático en CI/CD si el riesgo es alto (`--fail-on-high`):**
   Devuelve el código de salida `2` cuando `risk_level` es `"high"`, permitiendo detener una pipeline automáticamente.
   ```bash
   pr-review review --base origin/main --target HEAD --fail-on-high
   ```

### Códigos de salida

| Código | Significado |
| :--- | :--- |
| `0` | Revisión completada correctamente. |
| `1` | Error controlado: falta configuración en `.env`/entorno, directorio fuera de Git, diff vacío o error del proveedor LLM. |
| `2` | Uso inválido de opciones (p. ej. `--target` sin `--base`) o riesgo global `high` cuando se activa `--fail-on-high`. |

---

## Esquema de salida estructurada

Toda respuesta del modelo se valida contra `ReviewResult` antes de mostrarse:

```json
{
  "risk_level": "low | medium | high",
  "summary": "Resumen conciso de los cambios y conclusiones principales.",
  "findings": [
    {
      "file": "ruta/al/archivo.py",
      "severity": "low | medium | high",
      "category": "bug | security | maintainability | performance",
      "description": "Explicación clara y objetiva del problema detectado.",
      "suggestion": "Recomendación concreta y accionable para resolverlo."
    }
  ]
}
```

---

## Tests, linting y CI/CD

### Ejecutar comprobaciones en local

- **Linter y estilo (`ruff`):**
  ```bash
  ruff check .
  ```

- **Suite de tests unitarios (`pytest`):**
  ```bash
  pytest -v
  ```
  Los tests validan los esquemas Pydantic, la extracción y truncado de `git diff` sobre repositorios temporales, el cliente LLM con transporte HTTP *mockeado* (sin consumir cuota ni requerir red) y todos los flujos y códigos de error de la CLI.

### Flujo de GitHub Actions

El workflow definido en `.github/workflows/ci.yml` se ejecuta automáticamente en cada `push` a `main`/`master` y en cada `pull_request`:
1. Configura Python 3.11 e instala `.[dev]`.
2. Ejecuta `ruff check .` para garantizar calidad de código y orden de imports.
3. Ejecuta `pytest -v` para verificar toda la suite de tests.

---

## Limitaciones actuales y mejoras futuras

- **Limitaciones actuales:**
  - Los diffs muy extensos se truncan a `MAX_DIFF_CHARS` para respetar los límites de contexto y coste; los archivos que queden fuera del recorte no serán evaluados en esa ejecución.
  - El cliente HTTP actual está orientado al endpoint `generateContent` de Gemini.
- **Posibles mejoras futuras:**
  - Revisión por lotes (*chunking* por archivo) para analizar PRs grandes sin perder contexto.
  - Soporte multi-proveedor (OpenAI, Anthropic u otros modelos locales compatibles con OpenAI API) mediante un adaptador común.
  - Publicación automática de comentarios en Pull Requests de GitHub mediante la API de GitHub.
