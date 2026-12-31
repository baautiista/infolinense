# Redacción IA · bandeja móvil (versión 7.14.0)

## Qué hace ya

- **Bandeja** (primera pestaña, se abre al entrar): una tarjeta por noticia ya redactada, con portada, titular, subtítulo, sección, tiempo desde la detección, formato recomendado, urgencia, resumen y estado de verificación. Al tocarla se ven el artículo completo, las fuentes y las versiones anteriores.
- **APROBAR** (o deslizar a la derecha): la noticia queda programada de verdad con la programación de Desk (web y redes conectadas del medio), sin volver a pedir permiso:
  - Última hora: sale en 2 minutos.
  - Actualidad relevante (prioridad «Hoy»): en la primera franja libre.
  - Ordinaria: en la franja con mejor rendimiento real de las próximas 24 horas. Usa Muse si está configurado; si no, las cifras de Meta que ya guarda Desk.
  - Agenda y efemérides: el día planificado.
  - Entre dos publicaciones del mismo medio hay siempre al menos 45 minutos.
  - Si entra algo urgente o relevante, aparta las ordinarias que se programaron solas. Lo que fijaste tú a mano no se toca.
- **ELIMINAR** (o deslizar a la izquierda): pide el motivo con un toque.
  - La noticia no se borra: queda archivada para que el radar no la vuelva a proponer.
  - Con «No es de La Línea» o «No interesa», el radar aprende los lugares que no interesan.
- **REHACER**: titular, subtítulo, texto, enfoque, todo, foto o portada, con instrucciones opcionales.
  - Guarda la versión anterior, que se puede recuperar.
  - Solo usa los datos que ya constan en la noticia y en sus fuentes.
- **DESHACER**: durante 15 minutos se puede deshacer aprobar o eliminar, siempre que la noticia no haya salido.
- **Mantener pulsado**: abre más opciones (editor, fuente original, dejar para luego).
- **Producciones especiales**: carruseles y vídeos recomendados, cada uno con su justificación y su prompt completo para Claude.
  - El prompt incluye los apartados pedidos, la identidad visual y las fuentes.
  - Botones: copiar prompt, descargar recursos (ZIP), en producción, terminado y descartar.
  - Nunca se publican solos.
- **Formato**: la portada es lo normal; carrusel o vídeo solo con motivo claro. Si los especiales se disparan por encima de la referencia (8 % y 2 %), solo pasan los más claros. La portada informativa sale siempre primero.
- **Avisos al móvil**:
  - Uno por cada última hora lista.
  - Uno por cada propuesta especial.
  - Uno agrupado cuando se acumulan noticias (5 por defecto).
  - Uno por cada novedad de una noticia ya publicada.
  - Al pulsarlos se abre la noticia.
- **Calendario** (opcional): lo aprobado por orden de salida, con mover, editar, publicar ya y cancelar (vuelve a la bandeja).

## Límites reales (no hecho todavía)

- **Muse**: no he encontrado su API ni ningún conector suyo.
  - El adaptador (`app/muse.py`) está listo. Se activa con `MUSE_API_URL` y `MUSE_API_KEY` en Railway, con el formato descrito en ese archivo.
  - Mientras tanto, Desk usa sus propias cifras de Meta.
- **Metricool**: Desk no tiene integración con Metricool. Publica directamente con Meta, Buffer y TikTok, que ya verifican la publicación.
- **Portada**:
  - APROBAR exige la imagen terminada (Canva o imagen final subida). La foto limpia de la web nunca vale como portada.
  - Si falta, se crea en Canva al aprobar (si está conectado) o se pide con REHACER → Portada.
  - No hay todavía un motor de portadas propio.
- **Redacción automática**: si «modo lanzador» está activo, la IA no redacta sola y la bandeja solo muestra las noticias ya redactadas.
- **Avisos en iPhone**: solo funcionan con el panel añadido a la pantalla de inicio (iOS 16.4 o posterior) y con el permiso concedido.
- **FeriaLinense**: aún no es un medio propio en Desk. Tampoco están hechas las publicaciones colaborativas entre medios.
- **Pendientes de las especificaciones**:
  - ID de historia permanente con línea de tiempo.
  - Radar ampliado de fuentes primarias.
  - Seguimiento de la competencia.
  - Registro de estilos editable con los HEX extraídos de Canva.
  - Panel de rendimiento.

## Copia de seguridad y cómo volver atrás

- Al arrancar la 7.14.0, Desk guarda una copia de la base de datos en `data/backups/antes-de-7.14.0.db` (si hay espacio; guarda las 3 últimas).
- Los cambios de la base de datos solo **añaden** tablas y columnas: la versión anterior funciona con la base nueva.
- Para volver a la versión anterior:
  1. `git revert -m 1 <commit de fusión de la 7.14.0>` y `git push origin main`. Railway despliega solo.
  2. O, en Railway → Deployments, «Redeploy» del despliegue anterior.
- La etiqueta `respaldo/antes-de-7.14.0` marca el código anterior.
