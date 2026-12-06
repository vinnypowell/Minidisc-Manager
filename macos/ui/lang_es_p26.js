/* Skip the read-back check (0.49.3), Spanish. */
I18N.add([
  ["Skip the read-back check after writing (faster)", "Omitir la comprobación por relectura tras escribir (más rápido)"],
  ["Normally a spatial file, and the tracks of a Clone or of a Split that keeps the original, are read back from the disc and compared with what was sent, which takes about as long as the write itself. Switched on: that read-back is skipped. The disc’s structure and track list are still checked, and a Split that deletes the original, Convert and Replace always read back. Leave it off if you want every write proven.", "Normalmente, un archivo espacial y las pistas de un Clonar o de una División que conserva el original se vuelven a leer del disco y se comparan con lo enviado, lo que tarda casi lo mismo que la escritura. Activado: se omite esa relectura. La estructura del disco y la lista de pistas se siguen comprobando, y una División que borra el original, Convertir y Reemplazar siempre releen. Déjalo desactivado si quieres que cada escritura quede comprobada."],
  ["Skip the read-back check of the spatial files (faster)", "Omitir la relectura de comprobación de los archivos espaciales (más rápido)"],
  ["Reading each spatial file back from the disc takes about as long as writing it. Switched on: that read-back is skipped (the disc itself is still checked). It is the same switch as in Settings.", "Volver a leer cada archivo espacial del disco tarda casi lo mismo que escribirlo. Activado: se omite esa relectura (el propio disco se sigue comprobando). Es el mismo interruptor que en Ajustes."],
  ["CHECK OFF", "COMPROBACIÓN DESACTIVADA"],
  ["CHECK ON", "COMPROBACIÓN ACTIVADA"],
], 'es');
