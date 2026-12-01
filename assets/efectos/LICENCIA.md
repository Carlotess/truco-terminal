# Efectos de naipes: origen y licencia

## `desliz_real1_*`, `desliz_real2_*`, `desliz_real3_*` y `reparto_real.wav`: CC0

Grabaciones reales de naipes del pack **Casino Audio (1.1)** de **Kenney Vleugels**
([kenney.nl/assets/casino-audio](https://kenney.nl/assets/casino-audio)), bajo
**Creative Commons Zero (CC0 1.0)**,
<http://creativecommons.org/publicdomain/zero/1.0/>.

- Descargado el 2026-12-01 de la copia que el autor publicó en OpenGameArt:
  <https://opengameart.org/content/54-casino-sound-effects-cards-dice-chips>
  (`kenney_casino-audio.zip`, SHA-256
  `f36250766ac5bc378c13708ddf12a23a8e54a3251f8d482c7536e51b5dbafa18`).
- La licencia se verificó en el `License.txt` incluido en el pack. CC0 no exige crédito; se
  agradece igual.

| Archivos del juego | Originales (`Audio/`) |
|---|---|
| `desliz_real1_1…4` | `card-shove-1…4.ogg` |
| `desliz_real2_1…4` | `card-place-1…4.ogg` |
| `desliz_real3_1…4` | `card-slide-1.ogg`, `-2`, `-3`, `-8` |
| `reparto_real` | `card-fan-1.ogg` |

Cambios (con [`tools/procesar_efectos.py`](../../tools/procesar_efectos.py)): mono 48 kHz,
filtros suaves, recorte, fundidos y nivel bajado a 12 dB bajo las voces. Estos archivos
siguen siendo CC0. Los originales no se incluyen en el repo.

## `desliz_B_*` y `reparto_B.wav`: sintéticos, MIT

Los genera [`tools/generar_efectos.py`](../../tools/generar_efectos.py) con ruido filtrado y
semilla fija, sin muestras de terceros. [MIT](../../LICENSE), © 2026 Carlos Juarez.
