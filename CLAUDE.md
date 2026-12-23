# Enjoying México

## Trabajar siempre sobre lo más reciente de GitHub

El repo también se modifica desde otras computadoras/sesiones, así que la copia local puede quedarse atrás.

- **Antes de empezar cualquier cambio:** `git fetch` y revisar `git status -sb`. Si `main` va atrás de `origin/main`, hacer `git pull` primero (y avisar si hay conflictos o archivos locales que choquen).
- **Antes de hacer push:** volver a hacer `git fetch`; si llegaron commits nuevos, integrarlos antes de subir.
- **Migraciones:** revisar el último número en `tours/migrations/` (y las demás apps) *después* de traer los cambios, para no repetir numeración.

## Desplegar en el servidor

Después de subir cambios, darle al usuario estos comandos tal cual (sin activar ningún entorno virtual):

```bash
cd ~/enjoying-mexico
git pull
python manage.py migrate   # solo si hay migraciones nuevas
```

Y recordarle reiniciar la app (botón **Reload**).
