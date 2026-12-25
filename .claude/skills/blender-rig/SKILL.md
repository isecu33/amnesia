---
name: blender-rig
description: Rigging, pesos y animación de los animales de TÓTEM en Blender 4.2 headless (tools/rig/rig_humanoide.py para oso, zorro y ciervo; tools/rig/aves_serpiente.py para búho, cuervo y serpiente) y su validación automática (tools/rig/rig_qa.py + agente rig-validator). Úsala siempre que toques un rig, pesos, poses o animaciones de assets/<animal>/, cuando una malla se vea rota/estirada al moverse o cuando un movimiento parezca robótico.
---

# Rig y animación de TÓTEM (Blender 4.2)

Prácticas adaptadas de `blender-character-rigging`, `blender-animation` y `blender-asset-qa`
de [EL4CTEO/blender-skills](https://github.com/EL4CTEO/blender-skills) (MIT). Esas skills piden
Blender 5.2 y Rigify; aquí usamos 4.2 (`blender` en el PATH) y un rig propio ligero (D-063).

## Flujo (no se da nada por bueno sin el validador)

Oso, zorro y ciervo (sentados a la mesa, D-074):

```
blender -b --python tools/rig/rig_humanoide.py -- <animal> assets/<animal>/<animal>.fbx <salida>.glb
blender -b --python tools/rig/rig_qa.py -- <salida>.glb <informe>.json <dir_renders> --fbx assets/<animal>/<animal>.fbx
blender -b --python tools/rig/rig_web.py -- assets/<animal>/<animal>-rig.glb assets/<animal>/<animal>-rig.web.glb
```

Búho, cuervo y serpiente (D-075, D-078): igual, con `aves_serpiente.py` en el primer paso y además
`aves_serpiente_qa.py -- <animal> <salida>.glb <informe>.json assets/<animal>/<animal>.fbx`.
`tools/rig/aves_serpiente_todo.ps1 -Out <dir>` hace los cuatro pasos y copia a `assets/` si pasan.
`rig_animal.py` ya no genera ninguno de los seis.
`tools/rig/rig_all.ps1 -Out <dir>` elige el script de cada animal, genera y pasa el QA; no copia a `assets/`.

1. Genera el GLB en una carpeta temporal, **no** encima de `assets/` hasta que pase el QA.
2. `rig_qa.py` sale con código 1 si hay algún FAIL. Los WARN se miran en los renders.
3. Delega la revisión en el agente **`rig-validator`** (contexto propio, no es quien hizo el
   cambio): ejecuta el QA del antes y el después, mira los renders y emite el veredicto.
4. Solo con PASS del agente se copia el GLB a `assets/<animal>/` y se regenera el `.web.glb`.

## Qué mide rig_qa.py y qué significa

Referencia: la pose de reposo del GLB (tras `bake_seated`, la pose sentada).

| Métrica | FAIL | Lectura |
|---|---|---|
| `bad_edge_frac` | > 0,2 % | aristas que se estiran >×1,6 o encogen <×0,45 (con cambio ≥ 4 mm) |
| `max_growth_cm` | > 3 cm | una arista que crece eso se ve como desgarro |
| `fold_frac` | > 0,1 % | aristas cuyo diedro se cierra >110° (pliegues, piel que se dobla) |
| `seam_open` | > 1 cm | costuras de UV (vértices duplicados) que se separan |
| `island_gap` | > 3 cm | piezas sueltas (ojos, hebillas) que se despegan del cuerpo |
| `accel` | > 60 000 °/s² | tirón: un hueso cambia de velocidad de golpe (pop) |
| `frozen_s` | WARN > 0,6 s | pausa totalmente congelada: falta un *moving hold* |
| sin peso / >4 influencias | FAIL / WARN | glTF y three.js esperan ≤ 4, normalizados |

Solo oso, zorro y ciervo (`qa_humanoide.py`, se activa si el GLB tiene `muslo.D` y `mano.D`):

| Métrica | FAIL | Lectura |
|---|---|---|
| `shred_frac` | > 0,02 % | tiras: aristas a más de ×2,5 y > 1 cm respecto al reposo |
| `base.shred_frac` / `arm_shred_frac` | > 0,4 % | el **reposo horneado** ya trae tiras respecto al FBX (necesita `--fbx`) |
| `hand_inside` | > 15 % | parte de la mano dentro del cuerpo |
| `face_pitch` / `face_visible` | > 30° / < 60 % | cara agachada o tapada vista desde enfrente |
| `muzzle_shear` | > 2 cm | el morro no gira rígido con la cabeza (pesa al cuello) |
| `table_dip` | > 2,5 cm | antebrazo o mano dentro del tablero |
| manos en la mesa | fuera de rango | en `reposo` las manos no están sobre la mesa |
| clips / `--fbx` | si faltan | sin los cuatro clips o sin `--fbx` no hay PASS |

El QA antiguo medía contra el reposo del propio GLB: si el horneado ya estaba roto, no lo veía.
Por eso `--fbx` es obligatorio en estos tres. La malla se mide en todos los fotogramas; manos y cara,
cada 6 y siempre en las claves del contrato (`POSE_KEYS`: si cambias claves, cámbialas ahí).

`bad_by_bone` dice qué hueso domina los vértices rotos y `bad_samples` da posición y pesos
de los peores: empieza siempre por ahí. Los renders `*_calor_*` pintan azul→rojo (rojo =
umbral FAIL) en el peor fotograma de cada animación; los `*_tex` son el aspecto real.

Las 1000+ "islas" que aparecen al importar un GLB son cortes de UV del exportador, no
roturas: el QA las suelda por posición. La fuente FBX es una sola pieza cerrada.

## Lecciones (por qué el rig está montado así)

- **La pose sentada es el reposo.** Los animales nunca están en A-pose en el juego. El gran
  giro (brazos colgando → antebrazos sobre la mesa, piernas a 90°) se hornea una vez con
  Corrective Smooth (`bake_seated`) y las animaciones son giros pequeños desde ahí. Medido en
  el oso: aristas malas del 9,6 % al 0,1 %.
- **Lo grande va al horneado, no a la animación.** Si un gesto necesita un giro enorme de
  hombro (alcanzar la carta), acerca el reposo a ese gesto (`REST_FWD`) e implica al tronco
  (`LEAN`): una persona sentada se inclina para alcanzar, no estira solo el brazo.
- **Reparte los giros por la cadena.** `mirar` gira columna→pecho→cuello→cabeza (5/9/14/18°);
  concentrarlo en el cuello retorcía el cuello de pelo.
- **Pesos:** transición de 1–2 anillos en cada articulación (`smooth_weights`), ≤ 4
  influencias, normalizados. Un corte duro 1/0 pliega; uno demasiado ancho hace goma.
  Accesorios rígidos (hebillas, cascos): 100 % a un hueso.
- **El esqueleto se centra en el torso, no en la caja envolvente:** colas y enroscados
  desplazaban todo el esqueleto hasta 13 cm hacia atrás (zorro), con pesos sin sentido y el
  animal hundiéndose 45 cm en el suelo.
- **La raíz no deforma** (`use_deform = False`); las colas largas llevan hueso propio (`cola`)
  que se apoya hacia atrás al sentarse; las suelas bajo el suelo se aplastan al hornear.
- **No quites pesos por radio cerca de la cabeza** sin medirlo: forzar el cuello de pelo al
  pecho creó un corte cabeza/pecho peor que el original.

## Oso, zorro y ciervo (`rig_humanoide.py`)

- **Segmenta por distancia geodésica, no por radio.** Los huesos a ojo más los pesos por
  distancia partían el antebrazo entre dos huesos y pegaban la manga al torso. La malla es una
  pieza cerrada: cada brazo es un tubo limpio desde la punta de los dedos hasta la axila.
- **Peso a lo largo del miembro = función solo de la posición en su eje.** Así cada anillo gira
  entero. El tronco entra por difusión armónica sobre la malla.
- **Hornea la pose sentada con ARAP**, no con Corrective Smooth: el suavizado escondía tiras
  dentro del reposo. ARAP reparte también la torsión, por eso no hay huesos twist.
- **IK analítico de dos huesos con polo de codo constante.** La pronación se reparte entre
  brazo, antebrazo y mano.
- **`muslo` cuelga de `raiz`:** al inclinar el tronco los pies no se mueven.
- **El morro cuelga por debajo del corte del cuello:** se asigna a la cabeza por distancia geodésica
  desde la nariz (`muzzle`); un corte por altura deja la mandíbula atrás al girar.
- **El cliente suma su propia capa** (`lean`, `headPitch`, `headYaw`) sobre el clip. `seatedPitch` la
  limita y `seated-arms.ts` mantiene las manos en la mesa. `rig-preview` no la aplica: comprueba
  siempre en una partida, no solo en la preview.
- `dedos_1` debe seguir siendo el primer hijo de `mano`: el cliente ancla ahí la carta.
- Ajustes por animal en `BODIES` (articulaciones, radios, inclinación, muñecas).

## Búho, cuervo y serpiente (`aves_serpiente*.py`)

- **Todos se sientan tras la mesa, también las aves** (D-078): mismo origen, borde y carta para los seis,
  sin casos especiales en el cliente. `Anatomy.seat_scale`/`seat_rise` agrandan y suben la figura al
  final; las poses se escriben en el marco de la figura (pies en z=0).
- **Pesos por la superficie, no por distancia en el aire:** difusión armónica desde semillas anatómicas,
  con enlaces entre las capas (capa, plumas, brazo) para que no se crucen.
- **La pose base (`bind`) va a medio camino entre `rest` y `reach`**, tronco incluido: reparte el
  estiramiento de las plumas de la espalda. Los giros de tronco de los clips se suman a los de `bind`.
- **`twist` tumba el ala** hacia fuera: con las plumas colgando, el ala no puede apoyarse en la mesa.
- `agarre` debe seguir siendo el primer hijo de `mano`: el cliente ancla ahí la carta.

## Animación natural

- **Nunca congelado:** `reposo` respira (`breathe`, ciclo 2,4 s, primer = último fotograma
  para que el bucle no salte). Las pausas son *moving holds* (`hold`: leve reajuste).
- **Anticipación:** antes de alcanzar, el tronco cede y la mirada se adelanta (`prep`).
- **Solapamiento / seguimiento:** `lag()` retrasa claves intermedias: el brazo va 2
  fotogramas tras la mirada y los dedos 4 tras la mano; al mirar, el cuello sigue a la cabeza
  y el pecho al cuello.
- **Arcos y ease:** claves Bézier auto-clamped (ease in/out sin rebote); el IK con polo
  `abajo y hacia fuera` mantiene el codo natural.
- **30 fps.** `rig-preview.ts` cuenta tiempos en /30 (`CARRY_FROM`/`CARRY_TO`): si cambias
  los fotogramas de agarre/suelta en `coger_carta`, cámbialos allí también.
- Cuaterniones en todos los huesos; no animes escala.
