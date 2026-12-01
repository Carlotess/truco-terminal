# Contribuir

Se aceptan issues y pull requests, en español o en inglés.

- El juego usa solo la biblioteca estándar de Python (3.8 o más nuevo): no agregues
  dependencias. Las herramientas de `tools/` y `docs/` sí pueden usarlas, fuera del juego.
- Antes de mandar cambios: `python3 -m unittest discover -s tests`.
- Un cambio en las reglas va en el motor (`ManoTruco` en `truco.py`) con su test en
  `tests/test_reglas.py`.
- Imágenes y audios nuevos solo con licencia que permita redistribuirlos, anotada en el
  `LICENCIA.md` de su carpeta.
- Al reportar un problema de dibujo, indicá la terminal, el tamaño de la ventana y el modo
  de cartas (se ve en la barra de abajo).
