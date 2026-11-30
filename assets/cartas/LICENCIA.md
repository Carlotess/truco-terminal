# Licencia y fuente de las imágenes de las cartas

`fournier.dat` contiene las 40 cartas y el dorso de la baraja española impresa por
**Heraclio Fournier en Vitoria en 1878**, diseñada por **Ignacio Díaz Olano** y
**Emilio Soubrier**, reducidas y con paleta de 64 colores.

- **Licencia: dominio público.** Obra publicada en 1878. Wikimedia Commons marca cada uno
  de los 41 archivos usados como "Public domain" (`Copyrighted: False`,
  `AttributionRequired: false`; verificado con la API de Commons, campo `extmetadata`,
  el 2026-11-30).
- **Fuente:** Wikimedia Commons, categoría
  [Heraclio Fournier’s 1878 card deck](https://commons.wikimedia.org/wiki/Category:Heraclio_Fournier%E2%80%99s_1878_card_deck),
  digitalizada del ejemplar del Museo Fournier de Naipes de Álava (Bibat), referencia 44470.
  Ejemplo de ficha: [Fournier 1878 - bateko ezpata (ref. 44470).png](https://commons.wikimedia.org/wiki/File:Fournier_1878_-_bateko_ezpata_(ref._44470).png).
- Archivos usados: `Fournier 1878 - <carta> (ref. 44470).png`, con `<carta>` en euskera
  (`bateko`=1, `biko`=2, `hiruko`=3, `lauko`=4, `bosteko`=5, `seiko`=6, `zazpiko`=7,
  `txota`=sota, `zaldi`=caballo, `errege`=rey; `ezpata`=espadas, `bastoia`=bastos,
  `urrea`=oros, `kopa`=copas) y `Atzealdea` (dorso). Se descargaron las miniaturas de
  500 px de ancho que genera Commons.
- **No se usan** los otros archivos de la misma categoría (`31 - mus …`,
  `Fournierren karta sorta …`, `Fournierren lehen karta sorta.mp3`), que están bajo
  CC BY-SA 4.0, ni `jabetza` (una nota manuscrita del dueño de la baraja).

Aunque no es obligatorio, se agradece a Wikimedia Commons y al Museo Fournier de Naipes.

Para regenerar `fournier.dat`: ver `tools/preparar_cartas.py`.
