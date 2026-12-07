# Contribuir

Se aceptan issues y pull requests, en español o en inglés.

- El juego usa solo la biblioteca estándar de Python (3.8 o más nuevo): no agregues
  dependencias. Las herramientas de `tools/` y `docs/` sí pueden usarlas, fuera del juego.
- Antes de mandar cambios: `python3 -m unittest discover -s tests`.
- Un cambio en las reglas va en el motor (`ManoTruco` en `truco_motor.py`) con su test en
  `tests/test_reglas.py`. El motor no importa nada de terminal, audio ni teclado (lo
  controla `tests/test_motor.py`): tiene que poder correr en un servidor sin pantalla.
- Imágenes y audios nuevos solo con licencia que permita redistribuirlos, anotada en el
  `LICENCIA.md` de su carpeta.
- Al reportar un problema de dibujo, indicá la terminal, el tamaño de la ventana y el modo
  de cartas (se ve en la barra de abajo).
