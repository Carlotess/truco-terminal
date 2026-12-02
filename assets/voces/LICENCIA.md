# Voces: fuente y licencia

Los WAV de estas carpetas son habla **sintética** generada con
[Piper](https://github.com/OHF-Voice/piper1-gpl) a partir de las frases de `FRASES` en
`truco.py`, recortados y convertidos a 16 kHz mono. Los modelos salen de
[`rhasspy/piper-voices`](https://huggingface.co/rhasspy/piper-voices); los datos de cada
`MODEL_CARD` se verificaron el 2026-11-30. Estos audios **no** están bajo la licencia MIT
del código.

## `vos/`: `es_ES-sharvard-medium` (hablante F) — CC BY 3.0

- [MODEL_CARD](https://huggingface.co/rhasspy/piper-voices/blob/main/es/es_ES/sharvard/medium/MODEL_CARD)
- Datos de entrenamiento: **The Sharvard Corpus**,
  [Creative Commons Attribution 3.0](https://creativecommons.org/licenses/by/3.0/).
  Cita pedida por sus autores:
  > Aubanel, Vincent; García Lecumberri, María Luisa; Cooke, Martin (2014). *Sharvard_IJA*,
  > [sound]. University of the Basque Country / University of Edinburgh.
  > https://doi.org/10.7488/ds/75
- El modelo se ajustó a partir de una voz base en inglés entrenada con el hablante 92 de
  Hi-Fi TTS (Cori Samuel; Hi-Fi TTS es CC BY 4.0).
- Cambios: no son grabaciones del corpus sino habla sintetizada con el modelo, recortada,
  bajada 1,5 dB y remuestreada. Los autores del corpus no avalan este proyecto.

Si redistribuís estos audios, mantené esta atribución.

## `cpu/`: `es_ES-davefx-medium` — CC0

- [MODEL_CARD](https://huggingface.co/rhasspy/piper-voices/blob/main/es/es_ES/davefx/medium/MODEL_CARD)
- Datos de entrenamiento: [OHF-Voice/voice-datasets](https://github.com/OHF-Voice/voice-datasets),
  [CC0](https://creativecommons.org/publicdomain/zero/1.0/) (dominio público), igual que la
  voz base de la que se ajustó.

## Inteligibilidad

Cada audio se transcribió con Whisper (faster-whisper `small`, español) y se contó como
entendido solo si la transcripción coincide con la frase: `vos` 49/52 (la voz que se usaba
antes daba 38/52 con la misma vara) y `cpu` 45/52. En `vos` se eligió, entre varias tomas
del mismo modelo, una que se entienda; quedan flojas "¡Cinco / Seis / Treinta y uno son
mejores!".

Los cantos de retruco, vale cuatro, real envido y falta envido se agregaron el 2026-12-01
con los mismos modelos y la misma vara. Whisper anota "Real en Vido" (`vos`) y "Faltan
Bido" (`cpu`): es la sinalefa natural de "real envido" y "falta envido" dichos de corrido.
"¡Retruco!" en `cpu` sale de pasarle a Piper "¡Rretruco!" (ver `PRONUNCIA` en
`tools/generar_voces.py`); escrito normal, ese modelo dice "de truco".

## Herramientas

Piper (GPL-3.0 en sus versiones actuales; las primeras eran MIT) y Whisper (usado solo para
comprobar que las frases se entienden) se usan únicamente desde `tools/generar_voces.py`.
No se redistribuyen, tampoco los modelos `.onnx`, y no hacen falta para jugar.

Para regenerar los audios: ver `tools/generar_voces.py` o el README.
