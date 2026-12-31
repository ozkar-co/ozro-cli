# Decisiones del cliente OzRo

Registro de decisiones y de lo que hay que tener en cuenta al cambiar el cliente. El historial de git se reinició el 2026-12-30; lo anterior que importa está acá y en los otros docs.

## Restricciones de base

- **Jugadores:** la única instrucción que tienen es "descargar `patch.zip` y darle extraer aquí". Cualquier cambio de distribución tiene que respetar eso.
- **Pruebas locales:** se copia el contenido de `patch/` a la carpeta jugable. No hay script de despliegue ni paso de build local, y se prefiere que siga así.
- **Simplicidad:** el proyecto está en desarrollo constante. Se prefiere una solución simple aunque sea menos prolija.
- **Cliente:** Ragexe 2019-06-05. Los 4th jobs están bloqueados en el servidor. El `.exe` se toca solo en casos extremos.

## Assets sueltos en vez de GRF (2026-12-30)

**Decisión:** todo el contenido custom vive suelto en `patch/data/` y `patch/System/`. `data.grf` sigue siendo la base y no se modifica.

**Por qué:** cada cambio reescribía un `ozro.grf` de ~75 MB, el repo pasaba de 600 MB y dos ramas que tocaban archivos distintos igual chocaban en el binario. Además había copias duplicadas y desactualizadas entre GRFs y disco.

**Cómo funciona:** `OzRo.exe` ya traía `DataFolderFirst` activo. Busca primero en `data/` y después en los GRF. Verificado en el juego con el skill tree. Detalle en `ragexe-internals.md`.

**Distribución:** el CI comprime `patch/` tal cual y los jugadores reciben los archivos sueltos. Se descartó empaquetar un GRF en CI por complejidad. Si más adelante hace falta, se empaqueta a mano en un milestone.

**Nombres coreanos:** el cliente abre archivos con `CreateFileA`, que usa la codificación ANSI del sistema. Por eso las rutas se guardan como bytes CP949 leídos en Windows-1252 (`À¯ÀúÀÎÅÍÆäÀÌ½º`). `tools/loose_data.py` hace la traducción.

### Al hacer cambios

- Usar nombres ASCII en minúsculas para archivos nuevos (`ozro_*`) y respetar las carpetas existentes. No crear rutas que solo difieran en mayúsculas.
- Borrar o renombrar en `patch/` no borra nada en los clientes. Si un archivo viejo estorba, sobrescribirlo o pedir que lo borren.
- `tools/grf.py extract-matching` escribe nombres en coreano real. Hay que traducirlos antes de copiarlos a `patch/`.
- Guardar los archivos de texto con su encoding original. `.gitattributes` evita que git altere saltos de línea.
- Las herramientas que leen el cliente deben pasar por `tools/loose_data.py` o `tools/atlas/grf_stack.py`.
- `patch/gefenia.grf` viaja en el zip pero no figura en `data.ini`.
- El cargador de Lua prueba `.lub` antes que `.lua`. Si existen los dos, como con `stylingshopinfo`, se carga el `.lub`.

### Límites conocidos

- Los nombres mojibake dependen de que el sistema use Windows-1252. Con otra codificación (por ejemplo coreano o cirílico) esos archivos no cargan.
- Si se vuelve a un GRF, los archivos sueltos que ya tengan los jugadores le van a ganar. Habría que borrarlos o seguir enviándolos sueltos.
- El workflow comprime con `zip` de Linux. Conviene confirmar una vez que los nombres con acentos sobreviven al extraer en Windows.

## Skill tree (2026-12-30)

**Decisión:** manda el servidor (`rathena/db/re/skill_tree.yml` + `db/import/`). El cliente se adapta en `patch/data/luafiles514/lua files/skillinfoz/`.

- `skilltreeview.lub`: qué skills aparecen y en qué casilla (grilla de 7 columnas).
- `skillinfolist.lub`: nivel máximo, prerrequisitos y `Type` (`Quest` y `Soul` ocultan el botón de subir).
- `skilldescript.lub`: texto. Los requisitos por clase llevan el id del job delante (`4190^CC3399Requirement: ...`).

Cambios aplicados: `CG_SPECIALSINGER` en lugar de `CG_LONGINGFREEDOM`; fuera `CR_CULTIVATION`, `GN_SLINGITEM`, `GN_MAKEBOMB` y `WM_DOMINION_IMPULSE`; árbol completo de Super Novice Expanded; `ALL_BUYING_STORE` en Merchant; `SG_FUSION` aprendible; prerrequisitos sin nivel pasados a 1.

Diferencias intencionales:

- `ALL_BUYING_STORE` es aprendible (Merchant y Super Novice). `MC_CARTDECORATE` no está en el árbol de Super Novice: es de quest y solo la reciben los Merchant.
- Las skills de boda y familia (`WE_*`) no van en el árbol.
- `BA_FROSTJOKE` y `BA_FROSTJOKER` son la misma skill (318). Comparar siempre por id.

Si se toca `skill_tree.yml` en el servidor, actualizar estos archivos en el mismo cambio.
